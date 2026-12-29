"""Firmware information and update preferences. Never start an upgrade."""
from datetime import datetime
import re

from link_diagnostics import WAN
from state_snapshot import snapshot

CHECK = "check_firmware_available"
AUTO = "set_firmware_auto_update"
FIELDS = {CHECK: (), AUTO: ("active",)}
CHECK_PATH = "/gateway/firmware/checkNew"
STATUS_PATH = "/gateway/upgrade/status"


def _valid(data):
    return (isinstance(data, dict) and data.get("success", True) is True
            and not {"error", "errors", "errorCode", "failure"}.intersection(data))


def _version(value):
    # Never return arbitrary release notes, URLs or device-specific build strings.
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,3}(?:[.][0-9]{1,3}){2}", value):
        return value
    return None


def installed(data):
    software = data.get("software") if _valid(data) and data.get("modelName") == "HGJ310V4" else None
    version = _version(software.get("version")) if _valid(software) else None
    if version is None:
        raise ValueError("現在のファームウェア版を確認できません。")
    result = {"version": version}
    if version == "2.1.5":
        # HOMEPAGE uses this cached flag to display the N badge, without checkNew.
        badge = software.get("isUpgradable")
        if type(badge) is bool:
            result["update_badge"] = badge
        hardware = data.get("hardware")
        revision = hardware.get("version") if _valid(hardware) else None
        if isinstance(revision, str) and re.fullmatch(r"[0-9]{1,3}(?:[.][0-9]{1,3}){1,2}", revision):
            result["hardware_version"] = revision
    stamp = software.get("buildTime")
    if isinstance(stamp, str) and re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:[T ][0-9]{2}:[0-9]{2}:[0-9]{2})?", stamp):
        try:
            result["build_date"] = datetime.fromisoformat(stamp).date().isoformat()
        except ValueError:
            pass
    return result


def wan_status(data):
    if (not _valid(data) or type(data.get("id")) is not int or data["id"] != 0
            or data.get("connectivity") not in ("connected", "connecting", "disconnected")):
        raise ValueError("WAN 0の接続状態を確認できません。")
    return {"connectivity": data["connectivity"]}


def _connected_wan(request):
    state = wan_status(request(WAN, auth=True))["connectivity"]
    if state != "connected":
        raise ValueError("WAN 0が接続中または切断中のため、新版の確認を中止しました。")
    return state


def preference(data):
    if not _valid(data) or type(data.get("autoUpdate")) is not bool:
        raise ValueError("自動更新の設定を確認できません。")
    return {"auto_update": data["autoUpdate"]}


def progress(request):
    reply = request(STATUS_PATH, {}, auth=True, method="POST")
    value = reply.get("status") if isinstance(reply, dict) else None
    if type(value) is not int or not _valid(reply):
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
        before["wan_connectivity"] = _connected_wan(request)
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
        # The firmware panel gives loss of WAN connectivity precedence over the candidate.
        result["wan_connectivity_after"] = wan_status(request(WAN, auth=True))["connectivity"]
        if (result["wan_connectivity_after"] == "connected" and _valid(reply)
                and type(reply.get("isUpgradable")) is bool):
            result.update(status="firmware_check_received", update_available=reply["isUpgradable"])
            version = _version(reply.get("version"))
            if reply["isUpgradable"] and version is not None:
                result["available_version"] = version
            return result
    except (RuntimeError, ValueError):
        pass
    result["warnings"].append("更新の有無は不明です。再送しません。")
    return result
