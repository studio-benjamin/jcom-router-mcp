"""Network options and the read-only security checklist on HGJ310V4 2.1.5."""
from copy import deepcopy
from urllib.parse import urlencode

import wireless

READ = "networkOption_get"
VPN = {"ipsec": "ipsecPassthrough", "pptp": "pptpPassthrough", "l2tp": "l2tpPassthrough"}
SWITCHES = {
    "set_wan_ping_blocking": ("wanBlocking", "WAN側からのPing応答と死活監視に影響します。"),
    "set_icmpv6_blocking": ("icmpv6Blocking", "IPv6の通信や障害診断に影響する可能性があります。"),
    "set_multicast": ("multicast", "マルチキャスト配信の受信に影響する可能性があります。"),
}
ACCOUNT_READS = ("user_check_default", "security_level_passoword_get")


def _flag(data, key):
    value = data.get(key) if isinstance(data, dict) else None
    return value if type(value) is bool else None


def describe(data):
    remote = data.get("remoteAccess") if isinstance(data, dict) else None
    return {"vpn_passthrough": {name: _flag(data, key) for name, key in VPN.items()},
            "remote_access": _flag(remote, "active"), "wan_ping_blocked": _flag(data, "wanBlocking"),
            "multicast": _flag(data, "multicast"), "icmpv6_blocked": _flag(data, "icmpv6Blocking")}


def preview(request, path, change, capture):
    kind = change["kind"]
    vpn = change.get("vpn")
    if type(change.get("active")) is not bool:
        raise ValueError("有効状態を指定してください。")
    if kind == "set_vpn_passthrough":
        if set(change) != {"kind", "vpn", "active"} or not isinstance(vpn, str) or vpn not in VPN:
            raise ValueError("VPN方式を指定してください。")
        key, warning = VPN[vpn], "VPN接続が切れる可能性があります。"
    elif kind in SWITCHES and set(change) == {"kind", "active"}:
        key, warning = SWITCHES[kind]
    else:
        raise ValueError("ネットワーク詳細の引数が不正です。")
    data = request(path, auth=True)
    flags = {*VPN.values(), "multicast", "wanBlocking", "icmpv6Blocking"}
    timers = {"natTcpTimer", "natUdpTimer"}
    remote = data.get("remoteAccess") if isinstance(data, dict) else None
    # Unlike the browser, never fill missing fields with defaults on a whole-form PUT.
    if (not isinstance(remote, dict) or set(remote) != {"active", "port"}
            or _flag(remote, "active") is None or type(remote["port"]) is not int
            or not 1 <= remote["port"] <= 65535 or set(data) != flags | timers | {"remoteAccess"}
            or any(_flag(data, k) is None for k in flags)
            or any(type(data[k]) is not int or data[k] <= 0 for k in timers)):
        raise ValueError("ネットワーク詳細の全項目を確認できないため変更できません。")
    expected = deepcopy(data)
    expected[key] = change["active"]
    if capture is not None:
        capture.update(original=data, expected=expected)
    return {"kind": change["kind"], **({"vpn": vpn} if vpn else {}), "before": {"active": data[key]},
            "after_proposed": {"active": change["active"]},
            "status": "already_configured" if expected == data else "preview_only",
            "changes_applied": False, "write_attempted": False, "can_apply": False,
            "write_verified_on_device": False,
            "warnings": [warning + "リモート管理などの設定値を維持して全項目を送信します。"]}


def _check_panel(operation, data):
    if operation == "interface_get":
        return {"bands": wireless.interfaces(data)}
    if operation == READ:
        info = describe(data)
        return {key: info[key] for key in ("remote_access", "wan_ping_blocked")}
    if operation in ("dmz_get", "upnp_get"):
        return {"active": _flag(data, "active")}
    if operation in ("porttriggering_list", "portforwarding_list"):
        rules = data.get("rules") if isinstance(data, dict) else None
        if not isinstance(rules, list) or any(_flag(row, "active") is None for row in rules):
            raise ValueError("ルールの状態が不明です。")
        return {"active_rule_count": sum(row["active"] for row in rules)}
    raise ValueError("対象外です。")


def checklist(request, catalog, page, firmware, username):
    panels, unavailable = {}, []
    for operation in page["related_reads"]:
        try:
            panel = _check_panel(operation, request(catalog[operation]["path"], auth=True))
            panels[operation] = panel
            if None in panel.values():
                unavailable.append(operation)
        except (RuntimeError, ValueError):
            unavailable.append(operation)
    bands = panels.get("interface_get", {}).get("bands")
    if firmware == "2.1.5" and bands:
        panels["ssid_get"] = wireless.read_details(request, "PRIMARYWIRELESS", bands[:2], unavailable)
        for row in panels["ssid_get"]:
            if row["security"] is None:
                unavailable.append(f"ssid_get[{row['interface_id']}]")
    else:
        unavailable.append("ssid_get")
    account = account_status(request, firmware, username)
    panels.update(account["panels"])
    unavailable.extend(account["unavailable"])
    return {"screen": "CHECK", "title": page["title"], "panels": panels,
            "unavailable": unavailable, "changes_applied": False,
            "note": "管理画面の設定状態です。ルール件数は有効な行の数です。外部からの到達性は未確認です。"}


def account_status(request, firmware, username):
    panels, unavailable = {}, []
    if firmware == "2.1.5" and isinstance(username, str) and username:
        # The UI queries only the authenticated account. Never accept another name from tool arguments.
        try:
            reply = request("/gateway/users/web/checkDefault", {"userName": username}, auth=True, method="POST")
            default = _flag(reply, "defaultUsed")
            if default is None:
                raise ValueError
            panels[ACCOUNT_READS[0]] = {"default_used": default}
        except (RuntimeError, ValueError):
            unavailable.append(ACCOUNT_READS[0])
        try:
            reply = request("/gateway/users/web/securityLevel?" + urlencode({"name": username}), auth=True)
            level = reply.get("level") if isinstance(reply, dict) else None
            if level not in ("weak", "medium", "strong", "good", "unknown"):
                raise ValueError
            panels[ACCOUNT_READS[1]] = {"level": level}
        except (RuntimeError, ValueError):
            unavailable.append(ACCOUNT_READS[1])
    else:
        unavailable.extend(ACCOUNT_READS)
    return {"panels": panels, "unavailable": unavailable, "changes_applied": False}
