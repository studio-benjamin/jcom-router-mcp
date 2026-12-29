"""Read known OperationMode values. Only standalone router and AP forms are writable."""
from state_snapshot import snapshot

READ = "qmode_get"
ROUTER = "switch_to_router"
AP = "switch_to_access_point"
TARGETS = {ROUTER: "router", AP: "ap"}
QMODES = {"router": "router", "ap": "extender"}


# The shared firmware enum includes these roles, but the visible selector
# offers only router and AP. Never use this map to construct a PUT.
READ_ONLY_MODES = {"repeater": "extender", "mesh master": "router", "mesh slave": "extender",
                   "mesh ap": "extender", "mesh router": "router"}


def _radio_summary(rows):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 3:
        return None
    radios = {}
    for row in rows:
        radio = row.get("radio") if isinstance(row, dict) else None
        if not isinstance(radio, dict):
            return None
        index = radio.get("index")
        if (type(index) is not int or index not in range(3) or index in radios
                or type(radio.get("active")) is not bool):
            return None
        radios[index] = radio["active"]
    return [{"interface_id": index, "configured_active": radios[index]} for index in sorted(radios)]


def standalone_router(data):
    mode = describe(data)
    return mode.get("standalone_form_supported") is True and mode["operation"] == "router"


def describe(data):
    operation = data.get("operation") if isinstance(data, dict) else None
    if (not isinstance(operation, str) or "error" in data or data.get("errors")
            or data.get("success", True) is not True):
        return {"format_unavailable": True}
    if operation in READ_ONLY_MODES:
        return {"operation": operation, "standalone_form_supported": False,
                "qmode_matches": data["qmode"] == READ_ONLY_MODES[operation] if "qmode" in data else None,
                "configured_radios": _radio_summary(data.get("mine"))}
    if operation not in QMODES:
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
