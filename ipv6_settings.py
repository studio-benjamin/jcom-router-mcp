"""HGJ310V4 combined IPv6 form. Only LAN controls are editable here."""
from copy import deepcopy
from ipaddress import IPv6Address
import re

from state_snapshot import snapshot

MODES = ("dhcpv6", "slaac", "stateless", "off")
FIELDS = {"set_ipv6_lan_mode": ("lan_mode",), "set_dhcpv6_pool": ("start_byte", "end_byte")}
WAN_FIELDS = {"active", "mode", "address", "gateway", "prefixLength", "requestPD", "dnsAuto",
              "dnsServer1", "dnsServer2"}
LAN_FIELDS = {"mode", "prefixLength", "ipAddress", "linkLocalAddress", "prefix", "dhcpv6"}


def read(request, catalog):
    return {side: request(catalog[side + "_get"]["path"], auth=True) for side in ("lan", "wan")}


def _parts(data):
    lan, wan = data["lan"], data["wan"]
    interfaces = wan.get("interfaces") if isinstance(wan, dict) else None
    if (not isinstance(interfaces, list) or not interfaces or not isinstance(interfaces[0], dict)
            or type(interfaces[0].get("id")) is not int or interfaces[0]["id"] != 0
            or not isinstance(interfaces[0].get("ipv6"), dict)
            or not isinstance(lan, dict) or not isinstance(lan.get("ipv6"), dict)):
        raise ValueError("WAN 0とLANのIPv6設定を確認できません。")
    return lan["ipv6"], interfaces[0]["ipv6"]


def _suffix(pool, key):
    value = pool.get(key) if isinstance(pool, dict) else None
    if not isinstance(value, str) or not re.fullmatch("[0-9a-fA-F]{1,4}", value):
        raise ValueError("DHCPv6の範囲形式が不明です。")
    return value.zfill(4)


def describe(data):
    lan, wan = _parts(data)
    if (type(wan.get("active")) is not bool or lan.get("mode") not in (*MODES[:3], "", "pass-through")
            or wan.get("mode") not in ("dhcpv6", "static", "pass-through", "")):
        raise ValueError("IPv6の動作モードが不明です。")
    result = {"wan_active": wan["active"], "wan_mode": wan["mode"], "lan_mode": lan["mode"] or "off"}
    if lan["mode"] == "dhcpv6":
        pool = lan.get("dhcpv6")
        start, end = (_suffix(pool, key) for key in ("startIP", "endIP"))
        if int(start, 16) >= int(end, 16):
            raise ValueError("DHCPv6の開始値は終了値より小さくしてください。")
        result.update(start_byte=start[2:].lower(), end_byte=end[2:].lower(),
                      address_count=int(end, 16) - int(start, 16) + 1)
    return result


def _form(data):
    lan, wan = deepcopy(_parts(data))
    pool = lan.get("dhcpv6")
    if (set(lan) - LAN_FIELDS or set(wan) - WAN_FIELDS or not isinstance(pool, dict)
            or set(pool) != {"startIP", "endIP"} or not wan["active"] or wan["mode"] not in ("dhcpv6", "static")
            or lan["mode"] == "pass-through"):
        raise ValueError("IPv6が無効、パススルー、または未対応の設定形式です。")
    for key in ("requestPD", "dnsAuto"):
        if key in wan and type(wan[key]) is not bool:
            raise ValueError("WAN側の自動設定を確認できません。")
    for side in (lan, wan):
        length = side.get("prefixLength")
        if isinstance(length, str) and re.fullmatch("[0-9]{1,3}", length):
            length = int(length)
        if type(length) is not int or not 0 <= length <= 128:
            raise ValueError("IPv6プレフィックス長が不明です。")
        if side is lan:
            side["prefixLength"] = length
        for key in ("ipAddress", "address", "gateway", "dnsServer1", "dnsServer2", "prefix", "linkLocalAddress"):
            if key not in side:
                continue
            value = side[key]
            if value == "":
                if key == "address":
                    side[key] = IPv6Address(0).exploded
                continue
            try:
                if not isinstance(value, str) or "%" in value:
                    raise ValueError
                address = IPv6Address(value)
            except ValueError:
                raise ValueError("IPv6アドレス形式を確認できません。") from None
            if "::" in value and key not in ("prefix", "linkLocalAddress"):
                side[key] = address.exploded
    if lan["mode"] == "dhcpv6":
        start, end = (int(_suffix(pool, field), 16) for field in ("startIP", "endIP"))
        if not lan.get("ipAddress") or start == 0:
            raise ValueError("ルーターのIPv6アドレスまたは配布開始値が不明です。")
        router_suffix = int(IPv6Address(lan["ipAddress"])) & 0xffff
        if start <= router_suffix <= end:
            raise ValueError("配布範囲がルーターのIPv6アドレス末尾と重なります。")
    return {"active": True, "wan": wan, "lan": lan}


def preview(request, catalog, change, capture):
    kind = change["kind"]
    if set(change) != {"kind", *FIELDS[kind]}:
        raise ValueError("IPv6操作の引数を確認してください。")
    original = read(request, catalog)
    before = describe(original)
    expected = deepcopy(original)
    lan, _ = _parts(expected)
    if kind == "set_ipv6_lan_mode":
        mode = change["lan_mode"]
        if mode not in MODES:
            raise ValueError("未対応のLAN側IPv6モードです。")
        lan["mode"] = "" if mode == "off" else mode
    else:
        if lan["mode"] != "dhcpv6":
            raise ValueError("現在のLAN側モードがDHCPv6ではありません。")
        pool = lan["dhcpv6"]
        for key, field in (("startIP", "start_byte"), ("endIP", "end_byte")):
            byte = change[field]
            if not isinstance(byte, str) or not re.fullmatch("[0-9a-fA-F]{2}", byte):
                raise ValueError("開始・終了は16進数2桁で指定してください。")
            pool[key] = _suffix(pool, key)[:2] + byte.lower()
    if before["lan_mode"] == "pass-through":
        raise ValueError("パススルー中の変更は未対応です。")
    after = describe(expected)
    body = _form(expected)
    if capture is not None:
        capture.update(endpoint="/network/ipv6", body=body, original=snapshot(original), expected=snapshot(expected))
    return {"kind": kind, "before": before, "after_proposed": after,
            "status": "already_configured" if before == after else "preview_only",
            "write_attempted": False, "changes_applied": False, "can_apply": False, "write_verified_on_device": False,
            "warnings": ["WAN・LAN両方のIPv6設定を送信します。再起動や接続断が発生する可能性があります。"]}
