"""Network options and the read-only security checklist on HGJ310V4 2.1.5."""
from copy import deepcopy
from urllib.parse import urlencode

from audit import response_ok
import port_trigger
import remote_rules
from state_snapshot import snapshot
import wireless

READ = "networkOption_get"
DISABLE = "disable_remote_management"
PORT_ACTIONS = {"set_remote_management_port": "remoteAccess", "set_secure_management_port": "secureAccess"}
VARIABLE_TIMERS = {"set_nat_tcp_timer": "natTcpTimer", "set_nat_udp_timer": "natUdpTimer"}
FIXED_TIMERS = {kind + "_1500": key for kind, key in VARIABLE_TIMERS.items()}
# HGJ310V4 2.1.5 Network help gives these retention times in seconds.
TIMER_LIMITS = {"set_nat_tcp_timer": (30, 432000), "set_nat_udp_timer": (30, 3600)}
TIMER_ACTIONS = {**FIXED_TIMERS, **VARIABLE_TIMERS}
MIN_PORT, MAX_PORT = 1025, 49151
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
    result = {"vpn_passthrough": {name: _flag(data, key) for name, key in VPN.items()},
              "remote_access": _flag(remote, "active"), "wan_ping_blocked": _flag(data, "wanBlocking"),
              "multicast": _flag(data, "multicast"), "icmpv6_blocked": _flag(data, "icmpv6Blocking")}
    if isinstance(data, dict):
        if "secureAccess" in data:
            result["secure_access"] = _flag(data["secureAccess"], "active")
        for key, field in (("natTcpTimer", "nat_tcp_timer"), ("natUdpTimer", "nat_udp_timer")):
            if type(data.get(key)) is int and data[key] > 0:
                result[field] = data[key]
    return result


def _validate_options(data):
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
    _validate_options(data)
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


# The CHECK component classifies the authentication mode, not the actual key.
CHECK_WIFI_STATUS = {
    "NONE": "weak", "WPA2-PSK": "good", "WPA2/WPA-PSK": "good",
    "WPA2-ENTERPRISE": "good", "WPA2/WPA-ENTERPRISE": "good",
    "WPA3-SAE": "good", "WPA3-SAE/WPA2-PSK": "good",
}


def _review_screens(panels):
    screens = []
    if (panels.get(ACCOUNT_READS[0], {}).get("default_used") is True
            or panels.get(ACCOUNT_READS[1], {}).get("level") == "weak"):
        screens.append("CHANGE_PASSWORD")
    if any(row["ui_security_status"] == "weak" for row in panels.get("ssid_get", [])):
        screens.append("PRIMARYWIRELESS")
    if panels.get(READ, {}).get("remote_access") is True:
        screens.append("REMOTE_ACCESS")
    for operation, screen in (("upnp_get", "UPNP"), ("dmz_get", "DMZ")):
        if panels.get(operation, {}).get("active") is True:
            screens.append(screen)
    for operation, screen in (("porttriggering_list", "PORT_TRIGGERING"), ("portforwarding_list", "PORT_FORWARDING")):
        if panels.get(operation, {}).get("active_rule_count", 0):
            screens.append(screen)
    return screens


def _check_panel(operation, data):
    if not response_ok(data):
        raise ValueError("設定の応答を確認できません。")
    if operation == "interface_get":
        return {"bands": wireless.interfaces(data)}
    if operation == READ:
        if any(key in data and not response_ok(data[key]) for key in ("remoteAccess", "secureAccess")):
            raise ValueError("管理設定の応答を確認できません。")
        info = describe(data)
        return {key: info[key] for key in ("remote_access", "secure_access", "wan_ping_blocked") if key in info}
    if operation in ("dmz_get", "upnp_get"):
        return {"active": _flag(data, "active")}
    if operation in ("porttriggering_list", "portforwarding_list"):
        rules = data.get("rules") if isinstance(data, dict) else None
        if not isinstance(rules, list) or any(not response_ok(row) or _flag(row, "active") is None for row in rules):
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
            row["ui_security_status"] = CHECK_WIFI_STATUS.get(row["security"])
            if row["ui_security_status"] is None:
                unavailable.append(f"ssid_get[{row['interface_id']}]")
    else:
        unavailable.append("ssid_get")
    account = account_status(request, firmware, username)
    panels.update(account["panels"])
    unavailable.extend(account["unavailable"])
    return {"screen": "CHECK", "title": page["title"], "panels": panels,
            "unavailable": unavailable, "changes_applied": False,
            "review_screens": _review_screens(panels),
            "note": "Wi-Fiの判定は管理画面の認証方式別表示です。鍵の強度や外部からの到達性は未確認です。確認先が空でも安全とは限りません。"}


def account_status(request, firmware, username):
    panels, unavailable = {}, []
    if firmware == "2.1.5" and isinstance(username, str) and username:
        # The UI queries only the authenticated account. Never accept another name from tool arguments.
        try:
            reply = request("/gateway/users/web/checkDefault", {"userName": username}, auth=True, method="POST")
            default = _flag(reply, "defaultUsed")
            if not response_ok(reply) or default is None:
                raise ValueError
            panels[ACCOUNT_READS[0]] = {"default_used": default}
        except (RuntimeError, ValueError):
            unavailable.append(ACCOUNT_READS[0])
        try:
            reply = request("/gateway/users/web/securityLevel?" + urlencode({"name": username}), auth=True)
            level = reply.get("level") if isinstance(reply, dict) else None
            if not response_ok(reply) or level not in ("weak", "medium", "strong", "good", "unknown"):
                raise ValueError
            panels[ACCOUNT_READS[1]] = {"level": level}
        except (RuntimeError, ValueError):
            unavailable.append(ACCOUNT_READS[1])
    else:
        unavailable.extend(ACCOUNT_READS)
    return {"panels": panels, "unavailable": unavailable, "changes_applied": False}


def _management_state(request, catalog, kind, port=None):
    data = request(catalog[READ]["path"], auth=True)
    if not isinstance(data, dict):
        raise ValueError("リモート管理の応答形式が不明です。")
    # The remote-access dialog and network options export different full forms.
    # Never synthesize a missing port, timer or flag, or silently drop a field.
    if "secureAccess" in data:
        flags = {*VPN.values(), "multicast", "wanBlocking"}
        if set(data) != flags | {"remoteAccess", "secureAccess"} or any(_flag(data, k) is None for k in flags):
            raise ValueError("リモート管理の全項目を確認できません。")
        for key in ("remoteAccess", "secureAccess"):
            entry = data[key]
            if (_flag(entry, "active") is None or set(entry) != {"active", "port"}
                    or type(entry["port"]) is not int or not 1 <= entry["port"] <= 65535):
                raise ValueError("リモート管理の接続方式とポートを確認できません。")
    else:
        _validate_options(data)
    allowed = request(catalog[remote_rules.READ]["path"], auth=True)
    access = remote_rules.describe(allowed)
    if kind == DISABLE:
        return data, snapshot(allowed)
    key = PORT_ACTIONS[kind]
    if key not in data or not data[key]["active"]:
        raise ValueError("既に有効な管理接続だけポートを変更できます。")
    if access["allow_any"] or not access["rules"]:
        raise ValueError("有効な許可元の制限が必要です。")
    if any(other != key and other in data and data[other]["port"] == port for other in PORT_ACTIONS.values()):
        raise ValueError("もう一方の管理ポートと重複しています。")
    target = {"start": port, "end": port, "protocol": "TCP"}
    static, mappings = port_trigger.check_external(request, catalog, target)
    triggers = request(catalog[port_trigger.READ]["path"], auth=True)
    entries = port_trigger.describe(triggers)["entries"]
    if ("error" in triggers or triggers.get("errors") or triggers.get("success", True) is not True
            or any(port_trigger.overlaps(row["forward"], target) for row in entries)):
        raise ValueError("ポートトリガーの着信範囲との競合を除外できません。")
    return data, snapshot([allowed, static, mappings, triggers])


def preview_management(request, catalog, change, capture):
    kind, port = change["kind"], change.get("management_port")
    if kind in PORT_ACTIONS and (type(port) is not int or not MIN_PORT <= port <= MAX_PORT):
        raise ValueError("管理ポートは1025〜49151の整数で指定してください。")
    data, dependencies = _management_state(request, catalog, kind, port)
    expected = deepcopy(data)
    if kind == DISABLE:
        for key in PORT_ACTIONS.values():
            if key in expected:
                expected[key]["active"] = False
    else:
        expected[PORT_ACTIONS[kind]]["port"] = port
    if capture is not None:
        capture.update(endpoint=catalog[READ]["path"], method="PUT", body=expected,
                       original=snapshot([data, dependencies]), expected=snapshot([expected, dependencies]))

    def status(options):
        info = describe(options)
        return {key: info[key] for key in ("remote_access", "secure_access") if key in info}
    before, after = status(data), status(expected)
    if kind in PORT_ACTIONS:
        before["port_matches_request"] = data == expected
        after["management_port"] = port
    return dict(kind=kind, before=before, after_proposed=after,
                status="already_configured" if expected == data else "preview_only",
                changes_applied=False, write_attempted=False, can_apply=False, write_verified_on_device=False,
                warnings=["WAN側の管理接続が切れます。LAN側から操作してください。管理画面には再起動の確認が出ます。"
                          "この操作から再起動要求は送信しません。"])


def preview_timer(request, catalog, change, capture):
    kind = change["kind"]
    key = TIMER_ACTIONS[kind]
    seconds = 1500
    if kind in TIMER_LIMITS:
        low, high = TIMER_LIMITS[kind]
        seconds = change.get("timer_seconds")
        if type(seconds) is not int or not low <= seconds <= high:
            raise ValueError(f"NATタイマーは{low}〜{high}秒の整数で指定してください。")
    path = catalog[READ]["path"]
    data = request(path, auth=True)
    _validate_options(data)
    expected = dict(data, **{key: seconds})
    if capture is not None:
        capture.update(endpoint=path, method="PUT", body=expected,
                       original=snapshot(data), expected=snapshot(expected))

    def timers(options):
        return {"nat_tcp_timer": options["natTcpTimer"], "nat_udp_timer": options["natUdpTimer"]}

    return dict(kind=kind, before=timers(data), after_proposed=timers(expected),
                status="already_configured" if expected == data else "preview_only",
                changes_applied=False, write_attempted=False, can_apply=False, write_verified_on_device=False,
                warnings=["ネットワーク詳細を一括送信します。NATの接続維持に影響する可能性があります。"
                          "単位は秒でIPv4とIPv6に共通です。実機書き込みは未検証です。"])


def execute_management(request, catalog, plan, result):
    result.update(status="write_outcome_uncertain", write_attempted=True, changes_applied=None,
                  write_response_received=False, settings_match=None, external_reachability_tested=False)
    accepted = False
    try:
        reply = request(plan.path, plan.body, auth=True, method="PUT")
        result["write_response_received"] = True
        accepted = response_ok(reply)
    except RuntimeError:
        pass
    try:
        kind = result["kind"]
        if kind in TIMER_ACTIONS:
            actual = request(plan.path, auth=True)
        else:
            port = plan.body[PORT_ACTIONS[kind]]["port"] if kind in PORT_ACTIONS else None
            actual = _management_state(request, catalog, kind, port)
        result["settings_match"] = snapshot(actual) == plan.expected
    except (RuntimeError, ValueError, RecursionError):
        pass
    if accepted and result["settings_match"]:
        result.update(status="applied_readback_verified", changes_applied=True)
    else:
        result["warnings"].append("結果不明です。再送せずLAN側の管理画面で確認してください。")
    return result
