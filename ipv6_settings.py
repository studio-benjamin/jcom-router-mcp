"""HGJ310V4 combined IPv6 form. Separate the active-only request from full LAN edits."""
from copy import deepcopy
from ipaddress import IPv6Address, IPv6Network
import re

from state_snapshot import snapshot

ACTIVE = "set_ipv6_active"
EDIT_POOL = "set_dhcpv6_pool"
ENABLE_POOL = "enable_dhcpv6_with_pool"
MODES = ("dhcpv6", "slaac", "stateless", "off")
FIELDS = {"set_ipv6_lan_mode": ("lan_mode",), EDIT_POOL: ("start_byte", "end_byte"),
          ENABLE_POOL: ("start_byte", "end_byte")}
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


def _pool_base(prefix):
    # The UI appends the final hextet directly after "::", otherwise after ":".
    if not isinstance(prefix, str) or not prefix or "%" in prefix:
        raise ValueError("IPv6プレフィックスが不明です。")
    if re.fullmatch(r"(?:[0-9A-Fa-f]{1,4}:){6}[0-9A-Fa-f]{1,4}", prefix):
        return IPv6Address(prefix + ":0")
    if prefix.endswith("::"):
        return IPv6Address(prefix + "0")
    raise ValueError("DHCPv6の配布先を組み立てられません。")


def address_state(value):
    if value == "":
        return "empty"
    if not isinstance(value, str) or "%" in value:
        return "invalid"
    try:
        address = IPv6Address(value)
    except ValueError:
        return "invalid"
    if address.is_unspecified:
        return "unspecified"
    if address.is_link_local:
        return "link_local"
    if address.is_multicast:
        return "multicast"
    if address.is_loopback:
        return "loopback"
    if address in IPv6Network("fc00::/7"):
        return "unique_local"
    return "other_ipv6"


def describe(data):
    lan, wan = _parts(data)
    if (type(wan.get("active")) is not bool or lan.get("mode") not in (*MODES[:3], "", "pass-through")
            or wan.get("mode") not in ("dhcpv6", "static", "pass-through", "")):
        raise ValueError("IPv6の動作モードが不明です。")
    records = [data["lan"], data["wan"], data["wan"]["interfaces"][0], lan, wan]
    if lan["mode"] == "dhcpv6":
        records.append(lan.get("dhcpv6"))
    for record in records:
        if (not isinstance(record, dict) or record.get("success", True) is not True
                or {"error", "errors", "errorCode", "failure"}.intersection(record)):
            raise ValueError("IPv6設定の応答を確認できません。")
    result = {"wan_active": wan["active"], "wan_mode": wan["mode"], "lan_mode": lan["mode"] or "off"}
    for side, keys, name in (
            (wan, ("address", "gateway", "dnsServer1", "dnsServer2"), "wan_address_states"),
            (lan, ("ipAddress", "linkLocalAddress", "prefix"), "lan_address_states")):
        result[name] = {key: address_state(side[key]) for key in keys if key in side}
    if "prefix" in lan:
        try:
            result["lan_address_states"]["prefix"] = address_state(str(_pool_base(lan["prefix"])))
        except ValueError:
            pass
    for key, name in (("dnsAuto", "automatic_dns"), ("requestPD", "request_pd")):
        if type(wan.get(key)) is bool:
            result[name] = wan[key]
    for settings, name in ((wan, "wan_prefix_length"), (lan, "lan_prefix_length")):
        length = settings.get("prefixLength")
        if isinstance(length, str) and re.fullmatch("[0-9]{1,3}", length):
            length = int(length)
        if type(length) is int and 0 <= length <= 128:
            result[name] = length
    if lan["mode"] == "dhcpv6":
        pool = lan.get("dhcpv6")
        start, end = (_suffix(pool, key) for key in ("startIP", "endIP"))
        if int(start, 16) >= int(end, 16):
            raise ValueError("DHCPv6の開始値は終了値より小さくしてください。")
        result["router_in_pool"] = None
        try:
            base = _check_pool_prefix(dict(lan, prefixLength=result.get("lan_prefix_length")))
            offset = int(IPv6Address(lan["ipAddress"])) - int(base)
            result["router_in_pool"] = int(start, 16) <= offset <= int(end, 16)
        except ValueError:
            pass
        result.update(start_byte=start[2:].lower(), end_byte=end[2:].lower(),
                      address_count=int(end, 16) - int(start, 16) + 1)
    return result


def target_summary(data, summary, device):
    """Compare reported addresses to the configured pool without inferring leases."""
    lan, _ = _parts(data)
    addresses = device.get("ipv6Address")
    if isinstance(addresses, str):
        addresses = [addresses] if addresses else []
    if not isinstance(addresses, list) or any(address_state(a) in ("empty", "invalid") for a in addresses):
        raise ValueError("端末のIPv6アドレスを確認できません。")
    unique = {IPv6Address(a) for a in addresses}
    counts = {}
    for addr in unique:
        state = address_state(str(addr))
        counts[state] = counts.get(state, 0) + 1
    result = {"address_count": len(unique), "address_states": counts,
              "in_pool_count": None, "lease_verified": False}
    if summary["lan_mode"] == "dhcpv6" and summary.get("router_in_pool") is not None:
        base = int(_pool_base(lan["prefix"]))
        start, end = (int(_suffix(lan["dhcpv6"], key), 16) for key in ("startIP", "endIP"))
        result["in_pool_count"] = sum(start <= int(a) - base <= end for a in unique)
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
                if key == "prefix" and value.count(":") == 6 and "::" not in value:
                    _pool_base(value)
                    continue
                address = IPv6Address(value)
            except ValueError:
                raise ValueError("IPv6アドレス形式を確認できません。") from None
            if "::" in value and key not in ("prefix", "linkLocalAddress"):
                side[key] = address.exploded
    if lan["mode"] == "dhcpv6":
        start, end = (int(_suffix(pool, field), 16) for field in ("startIP", "endIP"))
        if not lan.get("ipAddress") or start == 0:
            raise ValueError("ルーターのIPv6アドレスまたは配布開始値が不明です。")
        base = _check_pool_prefix(lan)
        if start <= int(IPv6Address(lan["ipAddress"])) - int(base) <= end:
            raise ValueError("配布範囲がルーターのIPv6アドレスと重なります。")
    return {"active": True, "wan": wan, "lan": lan}


def _read_for_change(request, catalog):
    original = read(request, catalog)
    before = describe(original)
    if (len(original["wan"]["interfaces"]) != 1
            or any("error" in side or side.get("errors") or side.get("success", True) is not True
                   for side in (*original.values(), original["wan"]["interfaces"][0]))):
        raise ValueError("単一WAN 0とLANの設定を確認できません。")
    return original, before


def _check_pool_prefix(lan):
    # The UI keeps the upper byte of each 16-bit suffix. Require room for both bytes.
    try:
        base = _pool_base(lan["prefix"])
        length = lan["prefixLength"]
        if type(length) is not int or not isinstance(lan["ipAddress"], str) or "%" in lan["ipAddress"]:
            raise ValueError
        network = IPv6Network((base, length))
        router = IPv6Address(lan["ipAddress"])
        if (network.prefixlen > 112 or router not in network or router == network.network_address
                or not any(network.subnet_of(block) for block in (IPv6Network("2000::/3"), IPv6Network("fc00::/7")))):
            raise ValueError
        return base
    except (KeyError, TypeError, ValueError):
        raise ValueError("LANのIPv6プレフィックスとルーターのアドレスを照合できません。") from None


def preview(request, catalog, change, capture):
    kind = change["kind"]
    if kind == EDIT_POOL:
        if not {"kind"} < change.keys() <= {"kind", *FIELDS[kind]}:
            raise ValueError("DHCPv6の開始・終了の少なくとも一方を指定してください。")
    elif set(change) != {"kind", *FIELDS[kind]}:
        raise ValueError("IPv6操作の引数を確認してください。")
    original, before = _read_for_change(request, catalog)
    expected = deepcopy(original)
    lan, _ = _parts(expected)
    if kind == "set_ipv6_lan_mode":
        mode = change["lan_mode"]
        if mode not in MODES:
            raise ValueError("未対応のLAN側IPv6モードです。")
        lan["mode"] = "" if mode == "off" else mode
    else:
        if kind == ENABLE_POOL:
            if lan["mode"] not in ("", "slaac", "stateless"):
                raise ValueError("LAN側が無効・SLAAC・ステートレスの場合だけDHCPv6へ切り替えられます。")
            lan["mode"] = "dhcpv6"
        elif lan["mode"] != "dhcpv6":
            raise ValueError("現在のLAN側モードがDHCPv6ではありません。")
        pool = lan.get("dhcpv6")
        for key, field in (("startIP", "start_byte"), ("endIP", "end_byte")):
            if field not in change:
                continue
            byte = change[field]
            if not isinstance(byte, str) or not re.fullmatch("[0-9a-fA-F]{2}", byte):
                raise ValueError("開始・終了は16進数2桁で指定してください。")
            pool[key] = _suffix(pool, key)[:2] + byte.lower()
    if before["lan_mode"] == "pass-through":
        raise ValueError("パススルー中の変更は未対応です。")
    after = describe(expected)
    body = _form(expected)
    warnings = ["WAN・LAN両方のIPv6設定を送信します。再起動や接続断が発生する可能性があります。"]
    if before["lan_mode"] != "dhcpv6" and after["lan_mode"] == "dhcpv6":
        warnings.append("LAN側をDHCPv6に切り替え、プレビューの範囲で配布を開始します。他のDHCPv6サーバーや固定アドレスとの競合は確認できません。")
    if capture is not None:
        capture.update(endpoint="/network/ipv6", body=body, original=snapshot(original), expected=snapshot(expected))
    return {"kind": kind, "before": before, "after_proposed": after,
            "status": "already_configured" if before == after else "preview_only",
            "write_attempted": False, "changes_applied": False, "can_apply": False, "write_verified_on_device": False,
            "warnings": warnings}


def preview_active(request, catalog, change, capture):
    active = change["active"]
    if type(active) is not bool:
        raise ValueError("IPv6の有効状態は真偽値で指定してください。")
    original, before = _read_for_change(request, catalog)
    lan, wan = _parts(original)
    if (before["wan_mode"] not in ("dhcpv6", "static") or before["lan_mode"] == "pass-through"
            or set(lan) - LAN_FIELDS or set(wan) - WAN_FIELDS):
        raise ValueError("単一WAN 0の対応IPv6設定を確認できません。")
    expected = deepcopy(original)
    _parts(expected)[1]["active"] = active
    if capture is not None:
        capture.update(endpoint="/network/ipv6", method="PUT", body={"active": active},
                       original=snapshot(original), expected=snapshot(expected))
    return dict(kind=ACTIVE, before=before, after_proposed=describe(expected),
                status="already_configured" if active == before["wan_active"] else "preview_only",
                write_attempted=False, changes_applied=False, can_apply=False,
                write_verified_on_device=False,
                warnings=["IPv6の有効状態だけを送信します。再起動や通信断の可能性があります。"])


def execute(request, catalog, plan, result):
    result.update(status="write_outcome_uncertain", write_attempted=True, changes_applied=None,
                  write_response_received=False, settings_match=None)
    accepted = False
    try:
        reply = request(plan.path, plan.body, auth=True, method=plan.method)
        result["write_response_received"] = True
        accepted = (isinstance(reply, dict) and "error" not in reply and not reply.get("errors")
                    and reply.get("success", True) is True)
    except RuntimeError:
        pass
    try:
        result["settings_match"] = snapshot(read(request, catalog)) == plan.expected
    except (RuntimeError, ValueError, RecursionError):
        pass
    if accepted and result["settings_match"]:
        result.update(status="applied_readback_verified", changes_applied=True)
    else:
        result["warnings"].append("結果不明です。再送せずLAN側の管理画面で確認してください。")
    return result
