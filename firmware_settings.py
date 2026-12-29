"""Firmware information and update preferences. Never start an upgrade."""
from state_snapshot import snapshot

CHECK = "check_firmware_available"
AUTO = "set_firmware_auto_update"
FIELDS = {CHECK: (), AUTO: ("active",)}
CHECK_PATH = "/gateway/firmware/checkNew"
STATUS_PATH = "/gateway/upgrade/status"


def preference(data):
    if not isinstance(data, dict) or type(data.get("autoUpdate")) is not bool or "error" in data:
        raise ValueError("自動更新の設定を確認できません。")
    return {"auto_update": data["autoUpdate"]}


def progress(request):
    reply = request(STATUS_PATH, {}, auth=True, method="POST")
    value = reply.get("status") if isinstance(reply, dict) else None
    if type(value) is not int or "error" in reply:
        raise ValueError("更新状態を確認できません。")
    if value < 0:
        return {"reported_state": "error"}
    if value > 100:
        return {"reported_state": "outside_progress_range"}
    return {"reported_state": "progress_value", "percent": value}


def preview(request, path, change, capture):
    kind = change["kind"]
    if set(change) != {"kind", *FIELDS[kind]} or (kind == AUTO and type(change["active"]) is not bool):
        raise ValueError("更新確認または自動更新の引数を確認してください。")
    data = request(path, auth=True)
    before = preference(data)
    if kind == AUTO:
        body = {"autoUpdate": change["active"]}
        after = preference(body)
        warning = ("今後の自動更新に伴い、再起動や通信断が起こる可能性があります。"
                   if change["active"] else "自動更新を停止するとセキュリティ修正の適用が遅れる可能性があります。")
        expected = snapshot(dict(data, **body))
    else:
        body = {}
        after = {"check_requested": True}
        warning = "ルーターから更新サーバーへの通信が発生する可能性があります。更新開始要求は送りません。"
        expected = {}
    if capture is not None:
        capture.update(body=body, original=snapshot(data), expected=expected)
    return {"kind": kind, "before": before, "after_proposed": after, "upgrade_requested": False,
            "status": "already_configured" if before == after else "preview_only",
            "write_attempted": False, "changes_applied": False, "can_apply": False,
            "write_verified_on_device": False, "warnings": [warning]}


def check(request, plan, result):
    result.update(status="firmware_check_uncertain", check_attempted=True)
    try:
        reply = request(plan.path, plan.body, auth=True, method=plan.method)
        if isinstance(reply, dict) and type(reply.get("isUpgradable")) is bool and "error" not in reply:
            result.update(status="firmware_check_received", update_available=reply["isUpgradable"])
            return result
    except RuntimeError:
        pass
    result["warnings"].append("更新の有無は不明です。再送しません。")
    return result
