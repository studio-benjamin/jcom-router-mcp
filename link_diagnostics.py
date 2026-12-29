"""One approved connectivity check to a single operator-configured address."""
import ipaddress

WAN = "/network/wan/0"
HOPS = "/service/diagnostics/routehops"
ACTIONS = {"diagnostics_ping": "/service/diagnostics/ping",
           "diagnostics_traceroute": "/service/diagnostics/traceroute"}


def target(value):
    try:
        if not isinstance(value, str) or "%" in value:
            raise ValueError
        ip = ipaddress.ip_address(value)
        if (not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback
                or ip.is_link_local or getattr(ip, "ipv4_mapped", None) is not None):
            raise ValueError
        return str(ip)
    except ValueError:
        raise ValueError("管理者が診断を許可した単一のグローバルIPを --diagnostic-target に指定してください。") from None


def _wan(request):
    data = request(WAN, auth=True)
    if not isinstance(data, dict) or type(data.get("id")) is not int or data["id"] != 0:
        raise ValueError("WANインターフェースを確認できません。")
    result = {}
    for key in ("ipv4", "ipv6"):
        config = data.get(key)
        if not isinstance(config, dict) or type(config.get("active")) is not bool:
            raise ValueError("WANのIP設定が不明です。")
        result[key] = config["active"]
    mode = data["ipv6"].get("mode")
    result["ipv6_passthrough"] = mode == "pass-through" if isinstance(mode, str) else None
    return result


def _result(data):
    if not isinstance(data, dict) or data.get("status") not in ("Complete", "Requested"):
        raise ValueError("診断の応答を確認できません。")
    messages = data.get("msg")
    return {"status": data["status"], "message_count": len(messages) if isinstance(messages, (list, dict)) else None}


def screen(request, title, firmware, lan_path):
    panels, unavailable = {}, []
    try:
        data = request(lan_path, auth=True)
        lan = data.get("ipv6") if isinstance(data, dict) else None
        address = lan.get("ipAddress") if isinstance(lan, dict) else None
        panels["lan_get"] = {"ipv6_address_present": bool(address) if isinstance(address, str) else None}
        if not isinstance(address, str):
            unavailable.append("lan_get")
    except RuntimeError:
        unavailable.append("lan_get")
    for name, fetch in (("wan_get_one", lambda: _wan(request)),
                        ("diagnostics_routehops", lambda: _result(request(HOPS, {}, auth=True, method="POST")))):
        if firmware != "2.1.5":
            unavailable.append(name)
            continue
        try:
            panels[name] = fetch()
        except (RuntimeError, ValueError):
            unavailable.append(name)
    return {"screen": "DIAGNOSTICS", "title": title, "panels": panels, "unavailable": unavailable,
            "changes_applied": False,
            "note": "経路結果はルーターで共有され、宛先との対応は未確認です。新規の診断や停止は行いません。"}


def preview(request, change, address, capture):
    if set(change) != {"kind"}:
        raise ValueError("診断先は起動時のみ設定できます。")
    address = target(address)
    family = "ipv6" if ":" in address else "ipv4"
    state = _wan(request)
    if not state[family] and not (family == "ipv6" and state["ipv6_passthrough"]):
        raise ValueError("診断先に対応するWANのIP設定が無効です。")
    kind = change["kind"]
    options = ({"count": 4, "size": 64, "interval": 1000, "ipv6SrcAddress": "global"}
               if kind == "diagnostics_ping" else {"maxTTL": 20})
    if capture is not None:
        capture.update(endpoint=ACTIONS[kind], original=state, body=dict(options, target=address, ipVersion=family))
    return {"kind": kind, "status": "preview_only", "before": state,
            "after_proposed": dict(options, ipVersion=family, target="configured_target"),
            "changes_applied": False, "write_attempted": False, "can_apply": False,
            "write_verified_on_device": False, "warnings": ["起動時に指定した宛先にルーターから診断通信が発生します。"]}


def execute(request, plan, result):
    result.update(status="diagnostic_outcome_uncertain", diagnostic_attempted=True, changes_applied=False)
    try:
        data = request(plan.path, plan.body, auth=True, method="POST")
        result["diagnostic"] = _result(data)
        result["status"] = "diagnostic_response_received"
    except (RuntimeError, ValueError):
        result["warnings"].append("診断結果は不明です。自動再送しません。")
    return result
