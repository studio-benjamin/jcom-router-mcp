"""Internet form for router mode. Submit only the form being changed."""
from copy import deepcopy
from ipaddress import IPv4Address, IPv4Network

from change_contract import _check_lan, _mac
from parental import _connected_device
from ipv6_settings import WAN_FIELDS
from link_diagnostics import WAN
from state_snapshot import snapshot

CLONE = WAN + "/macClone"
DNS = ("primary_dns", "secondary_dns")
PARAMS = ("wan_address", "wan_subnet", "wan_gateway", *DNS)
FIELDS = {"set_wan_dns": DNS, "use_automatic_dns": (), "set_wan_static": PARAMS, "set_wan_dynamic": ()}
CLONE_FIELDS = {"set_wan_mac_clone": ("lan_ipv4",), "disable_wan_mac_clone": ()}
FIELDS.update(CLONE_FIELDS)
PARTIAL = ("set_wan_dns", "set_wan_static")
V4 = {"active", "address", "subnet", "gateway", "dnsAuto", "dnsServer1", "dnsServer2"}


def read(request, catalog):
    return {"wan": request(WAN, auth=True), "clone": request(CLONE, auth=True),
            "lan": request(catalog["lan_get"]["path"], auth=True)}


def _valid_response(data):
    return (isinstance(data, dict) and data.get("success", True) is True
            and not {"error", "errors", "errorCode", "failure"}.intersection(data))


def ipv4_summary(wan):
    v4 = wan.get("ipv4") if isinstance(wan, dict) else None
    if (not _valid_response(wan) or not _valid_response(v4)
            or type(wan.get("id")) is not int or wan["id"] != 0
            or wan.get("switchMode") != "router" or wan.get("connectionType") not in ("static", "dynamic")
            or type(v4.get("active")) is not bool or type(v4.get("dnsAuto")) is not bool):
        raise ValueError("WAN 0のルーターモードまたは設定形式を確認できません。")
    summary = {"connection_type": wan["connectionType"], "ipv4_active": v4["active"],
               "automatic_dns": v4["dnsAuto"]}
    # Dynamic mode may retain stale static values. Never interpret these as a lease.
    if wan["connectionType"] == "static":
        summary.update(static_prefix_length=None, gateway_in_subnet=None)
        try:
            address = _address(v4.get("address"))
            network = _network(address, v4.get("subnet"))
            summary["static_prefix_length"] = network.prefixlen
            gateway = _address(v4.get("gateway"))
            summary["gateway_in_subnet"] = gateway in network
        except ValueError:
            pass
    if not v4["dnsAuto"]:
        try:
            servers = {_address(v4.get("dnsServer1"))}
            if v4.get("dnsServer2") not in ("", "0.0.0.0"):
                servers.add(_address(v4.get("dnsServer2")))
            summary["manual_dns_count"] = len(servers)
        except ValueError:
            summary["manual_dns_count"] = None
    return summary


def clone_summary(clone):
    if not _valid_response(clone) or type(clone.get("active")) is not bool:
        raise ValueError("MACクローンの状態を確認できません。")
    return {"mac_clone_active": clone["active"]}


def describe(wan, clone):
    return {**ipv4_summary(wan), **clone_summary(clone)}


def _address(value):
    try:
        if isinstance(value, str):
            ip = IPv4Address(value)
            if 0 < ip.packed[0] < 224 and not ip.is_loopback and not ip.is_link_local:
                return ip
    except ValueError:
        pass
    raise ValueError("使用できるIPv4アドレスを指定してください。")


def _network(address, mask):
    try:
        network = IPv4Network((str(address), mask), strict=False)
        if mask == str(network.netmask) and 1 <= network.prefixlen <= 30:
            return network
    except (TypeError, ValueError, AttributeError):
        pass
    raise ValueError("サブネットマスクを確認してください。")


def _validate_static(v4, lan):
    address, gateway = _address(v4["address"]), _address(v4["gateway"])
    network = _network(address, v4["subnet"])
    local = lan.get("ipv4") if isinstance(lan, dict) else None
    if (address == gateway or gateway not in network or not isinstance(local, dict)
            or {address, gateway} & {network.network_address, network.broadcast_address}
            or network.overlaps(_network(_address(local.get("ipAddress")), local.get("subnet")))):
        raise ValueError("WAN側の固定IP、ゲートウェイ、LANとの重複を確認してください。")


def _clone_preview(request, catalog, change, capture, original, before):
    kind = change["kind"]
    expected = deepcopy(original)
    clone = expected["clone"]
    if set(clone) != {"active", "mac"} or (clone["mac"] not in ("", None) and not _mac(clone["mac"])):
        raise ValueError("MACクローンの設定形式を確認できません。")
    identity = []
    changed = []
    enable = kind == "set_wan_mac_clone"
    if enable:
        target = change["lan_ipv4"]
        if not isinstance(target, str) or not _check_lan(original["lan"], target):
            raise ValueError("LAN内の接続端末を指定してください。")
        device = _connected_device(request, catalog["devices_list"]["path"], target)
        mac = device["macAddress"]
        if int(mac[:2], 16) & 1 or mac == "00:00:00:00:00:00":
            raise ValueError("対象端末のMACアドレスを確認できません。")
        identity = [device["id"]]
        if _mac(clone["mac"]) != _mac(mac):
            clone["mac"] = mac
            changed.append("mac")
    if clone["active"] != enable:
        clone["active"] = enable
        changed.append("active")
    clone["mac"] = clone["mac"] or ""
    if capture is not None:
        capture.update(endpoint=CLONE, body=clone, original=snapshot(original),
                       expected=snapshot(expected), identity=identity)
    return {"kind": kind, "before": before, "after_proposed": describe(expected["wan"], clone),
            "changed_fields": changed, "status": "preview_only" if changed else "already_configured",
            "write_attempted": False, "changes_applied": False, "can_apply": False,
            "write_verified_on_device": False,
            "warnings": ["WAN側のMACアドレス変更により回線の接続が切れる可能性があります。"]}


def preview(request, catalog, change, capture):
    kind = change["kind"]
    supplied = set(change) - {"kind"}
    fields = set(FIELDS[kind])
    if supplied != fields and (kind not in PARTIAL or not supplied or not supplied <= fields):
        raise ValueError("WAN設定の引数を確認してください。")
    original = read(request, catalog)
    before = describe(original["wan"], original["clone"])
    if kind in CLONE_FIELDS:
        return _clone_preview(request, catalog, change, capture, original, before)
    expected = deepcopy(original)
    wan, clone = expected["wan"], expected["clone"]
    v4, v6 = wan["ipv4"], wan.get("ipv6", {})
    if not _valid_response(original["lan"]) or not _valid_response(original["lan"].get("ipv4")):
        raise ValueError("LAN側の設定を確認できません。")
    if (not v4["active"] or set(v4) != V4 or not isinstance(v6, dict) or set(v6) - WAN_FIELDS
            or set(wan) - {"id", "switchMode", "connectionType", "ipv4", "ipv6", "macAddress", "dynamicIp"}
            or any(not isinstance(v4[k], str) for k in V4 - {"active", "dnsAuto"})
            or any(type(v) not in (str, bool, int) for v in v6.values())
            or not isinstance(wan.get("macAddress", ""), str)):
        raise ValueError("IPv4が無効または未対応のWAN設定形式です。")
    if supplied != fields and (v4["dnsAuto"] or (
            kind == "set_wan_static" and wan["connectionType"] != "static")):
        raise ValueError("手動DNSまたは固定IPへの切り替えには全項目を指定してください。")
    if kind == "set_wan_static":
        wan["connectionType"] = "static"
        for key in ("address", "subnet", "gateway"):
            if "wan_" + key in change:
                v4[key] = change["wan_" + key]
    elif kind == "set_wan_dynamic":
        wan["connectionType"] = "dynamic"
    elif kind == "use_automatic_dns":
        if wan["connectionType"] != "dynamic":
            raise ValueError("固定IPではDNSの自動取得はできません。")
        v4["dnsAuto"] = True
    if kind in PARTIAL:
        v4["dnsAuto"] = False
        for index, field in enumerate(DNS, 1):
            if field in change:
                v4[f"dnsServer{index}"] = change[field]
    if wan["connectionType"] == "static":
        _validate_static(v4, original["lan"])
    if not v4["dnsAuto"]:
        primary = _address(v4["dnsServer1"])
        absent = v4["dnsServer2"] == "" and "secondary_dns" not in change
        if not absent and v4["dnsServer2"] != "0.0.0.0" and primary == _address(v4["dnsServer2"]):
            raise ValueError("DNSサーバーが重複しています。")
    body = deepcopy(wan)
    body.pop("dynamicIp", None)
    if capture is not None:
        capture.update(endpoint=WAN, body=body, original=snapshot(original), expected=snapshot(expected))
    changed = sorted(k for k in V4 if original["wan"]["ipv4"][k] != v4[k])
    if before["connection_type"] != wan["connectionType"]:
        changed.append("connectionType")
    return {"kind": kind, "before": before, "after_proposed": describe(wan, clone), "changed_fields": changed,
            "status": "preview_only" if changed else "already_configured",
            "write_attempted": False, "changes_applied": False, "can_apply": False, "write_verified_on_device": False,
            "warnings": ["WAN設定全体を送信します。通信断や名前解決の停止が起こる可能性があります。"]}
