"""SimpleInternet submits one empty POST for WAN 0, then refreshes the WAN list."""
from state_snapshot import snapshot

CONNECT = "connect_wan"
DISCONNECT = "disconnect_wan"
ACTIONS = {CONNECT: "/network/wan/0/connect", DISCONNECT: "/network/wan/0/disconnect"}


def state(data):
    rows = data.get("interfaces") if isinstance(data, dict) else None
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        raise ValueError("単一のWANを確認できません。")
    row = rows[0]
    if type(row.get("id")) is not int or row["id"] != 0 or row.get("switchMode") != "router":
        raise ValueError("WAN 0のルーターモードだけが対象です。")
    v4, v6 = row.get("connectivity"), row.get("ipv6Connectivity", "disconnected")
    if any(value not in ("connected", "disconnected") for value in (v4, v6)):
        raise ValueError("WANの接続状態が未確定です。")
    config = {k: v for k, v in row.items() if k not in ("connectivity", "ipv6Connectivity")}
    return {"ipv4": v4, "ipv6": v6 if "ipv6Connectivity" in row else None}, snapshot(
        ["ipv6Connectivity" in row, config, {k: v for k, v in data.items() if k != "interfaces"}])


def connected(status):
    return "connected" in status.values()


def preview(request, path, kind, capture):
    data = request(path, auth=True)
    before, config = state(data)
    target = kind == CONNECT
    if connected(before) == target:
        raise ValueError("WANは既に指定の接続状態です。")
    if capture is not None:
        capture.update(read_path=path, expected=config, original=snapshot(data))
    return dict(kind=kind, status="preview_only", before=before, after_proposed={"connected": target},
                write_attempted=False, changes_applied=False, can_apply=False,
                write_verified_on_device=False, action_verified=False,
                warnings=["WAN 0全体が対象です。回線切断で遠隔管理も途切れ、接続時にIPが変わる可能性があります。"
                          "現地で復旧できる環境でのみ操作してください。"])


def execute(request, plan, result):
    result.update(status="wan_connection_uncertain", write_attempted=True, changes_applied=None,
                  write_response_received=False, other_fields_match=None)
    accepted = False
    try:
        reply = request(plan.path, {}, auth=True, method="POST")
        result["write_response_received"] = True
        accepted = "error" not in reply and not reply.get("errors") and reply.get("success", True) is True
    except RuntimeError:
        pass
    try:
        after, config = state(request(plan.read_path, auth=True))
        result.update(after=after, other_fields_match=config == plan.expected)
        if accepted and result["other_fields_match"] and connected(after) == result["after_proposed"]["connected"]:
            result.update(status="wan_connection_state_observed", changes_applied=True, action_verified=True)
    except (RuntimeError, ValueError, RecursionError):
        pass
    if not result["action_verified"]:
        result["warnings"].append("接続状態または他項目の一致を確認できません。再送せず現地で確認してください。")
    return result
