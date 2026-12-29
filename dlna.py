"""Shared DLNA form and explicit library scan. No directory or name input."""
from state_snapshot import snapshot
from supplemental_reads import READS

READ = "dlna_get"
PATH = READS[READ][1]
ENABLE = "enable_dlna"
DISABLE = "disable_dlna"
SCAN = "scan_dlna"
ACTIONS = (ENABLE, DISABLE, SCAN)


def _form(data):
    if (not isinstance(data, dict) or set(data) != {"active", "name", "scanInterval", "networkFolder"}
            or type(data["active"]) is not bool or not isinstance(data["name"], str)
            or not data["name"].strip() or type(data["scanInterval"]) is not int or data["scanInterval"] < 0
            or not isinstance(data["networkFolder"], list) or not data["networkFolder"]
            or not all(isinstance(row, dict) and row or isinstance(row, str) and row.strip()
                       for row in data["networkFolder"])):
        raise ValueError("DLNA設定の形式または既存の共有先を確認できません。")
    return data


def preview(request, kind, capture):
    form = _form(request(PATH, auth=True))
    scan = kind == SCAN
    if scan and not form["active"]:
        raise ValueError("DLNA共有が無効です。自動で有効化は行いません。")
    if not scan and form["active"] == (kind == ENABLE):
        raise ValueError("DLNAは既に指定された状態です。")
    target = dict(form, active=kind != DISABLE)
    if capture is not None:
        # The private form is used only on the fresh evaluation, never in Plan.body.
        capture.update(endpoint=PATH + "/scan" if scan else PATH, method="POST" if scan else "PUT",
                       read_path=PATH, original=snapshot(form), expected=snapshot(target),
                       dlna_payload={} if scan else target)
    warning = {ENABLE: "既存の共有先にあるメディアがLAN上の端末から閲覧可能になる場合があります。",
               DISABLE: "LAN上のメディア配信が停止する可能性があります。",
               SCAN: "既存の共有先を再走査します。負荷が増え、新しいメディアが公開される可能性があります。"}
    return dict(kind=kind, status="preview_only", write_attempted=False, changes_applied=False,
                can_apply=False, write_verified_on_device=False,
                before={"active": form["active"], "folder_count": len(form["networkFolder"])},
                after_proposed={"active": target["active"], "scan_requested": scan},
                warnings=[warning[kind] + "管理画面で共有範囲を確認してください。機種対応は未確認です。"])


def execute(request, plan, result, payload):
    """Send one media share form or DLNA scan and compare the full settings digest."""
    scan = result["kind"] == SCAN
    result.update(status="write_outcome_uncertain", write_attempted=True, changes_applied=None,
                  write_response_received=False, settings_match=None)
    if scan:
        result["scan_verified"] = False
    accepted = False
    try:
        reply = request(plan.path, payload, auth=True, method=plan.method)
        result["write_response_received"] = True
        accepted = "error" not in reply and not reply.get("errors") and reply.get("success", True) is True
    except RuntimeError:
        pass
    try:
        result["settings_match"] = snapshot(request(plan.read_path, auth=True)) == plan.expected
    except (RuntimeError, ValueError, RecursionError):
        pass
    if accepted and result["settings_match"]:
        if scan:
            result.update(status="dlna_scan_response_received", changes_applied=False)
            result["warnings"].append("設定の一致だけでは再スキャンの開始や完了を確認できません。")
        else:
            result.update(status="applied_readback_verified", changes_applied=True)
    else:
        result["warnings"].append("結果不明です。再送せず管理画面で状態を確認してください。")
    return result
