"""OperationMode form for standalone router and access point only."""
from state_snapshot import snapshot

READ = "qmode_get"
ROUTER = "switch_to_router"
AP = "switch_to_access_point"
TARGETS = {ROUTER: "router", AP: "ap"}
QMODES = {"router": "router", "ap": "extender"}


def describe(data):
    operation = data.get("operation") if isinstance(data, dict) else None
    if not isinstance(operation, str) or operation not in QMODES:
        return {"format_unavailable": True}
    supported = (not set(data) - {"operation", "qmode", "connection"}
                 and data.get("qmode", QMODES[operation]) == QMODES[operation]
                 and data.get("connection") is None)
    return {"operation": operation, "standalone_form_supported": supported}


def preview(request, path, kind, capture):
    current = request(path, auth=True)
    before = describe(current)
    if not before.get("standalone_form_supported"):
        raise ValueError("単体のルーターまたはアクセスポイントの設定を確認できません。")
    target = TARGETS[kind]
    if target == before["operation"]:
        raise ValueError("既に指定された動作モードです。")
    body = {"operation": target, "qmode": QMODES[target], "connection": None}
    if capture is not None:
        capture.update(endpoint=path, read_path=path, method="PUT", body=body, original=snapshot(current),
                       expected=snapshot({key: body[key] for key in current}))
    warning = ("アクセスポイントへの切替でルーター機能が停止し、上位ルーターが必要になる可能性があります。"
               if kind == AP else "ルーターへの切替でDHCPの競合や二重NATが起こる可能性があります。")
    return dict(kind=kind, status="preview_only", before=before, after_proposed={"operation": target},
                can_apply=False, write_attempted=False, changes_applied=False, write_verified_on_device=False,
                warnings=[warning + "管理IPの変更・通信断・再起動に備え、現地での復旧手段を確保してください。"])


def execute(request, plan, result):
    result.update(status="operation_mode_uncertain", write_attempted=True, changes_applied=None,
                  write_response_received=False, mode_matches=None, reboot_requested=False)
    accepted = False
    try:
        reply = request(plan.path, plan.body, auth=True, method=plan.method)
        result["write_response_received"] = True
        accepted = "error" not in reply and not reply.get("errors") and reply.get("success", True) is True
    except RuntimeError:
        pass
    try:
        data = request(plan.read_path, auth=True)
        after = describe(data)
        result["after"] = after
        if after.get("standalone_form_supported"):
            result["mode_matches"] = snapshot(data) == plan.expected
    except RuntimeError:
        pass
    if accepted and result["mode_matches"]:
        result.update(status="operation_mode_observed", changes_applied=True)
    result["warnings"].append("実際の動作と通信復旧は未確認です。再送・自動再起動はせず現地で確認してください。")
    return result
