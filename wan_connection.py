"""WAN 0 connection and switch-mode requests, separate from gateway operation mode."""
import operation_mode
from audit import response_ok
from state_snapshot import snapshot

CONNECT = "connect_wan"
DISCONNECT = "disconnect_wan"
BRIDGE = "switch_wan_to_bridge"
ROUTER = "switch_wan_to_router"
MODES = {BRIDGE: "bridge", ROUTER: "router"}
ACTIONS = {CONNECT: "/network/wan/0/connect", DISCONNECT: "/network/wan/0/disconnect",
           BRIDGE: "/network/wan/0/bridge", ROUTER: "/network/wan/0/router"}


def _single(data):
    rows = data.get("interfaces") if isinstance(data, dict) else None
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        raise ValueError("単一のWANを確認できません。")
    row = rows[0]
    if (type(row.get("id")) is not int or row["id"] != 0
            or not response_ok(data) or not response_ok(row)):
        raise ValueError("WAN 0の応答を確認できません。")
    return row


def switch_mode(data):
    mode = _single(data).get("switchMode")
    if mode not in MODES.values():
        raise ValueError("WAN 0の切替モードを確認できません。")
    return mode


def state(data):
    row = _single(data)
    if row.get("switchMode") != "router":
        raise ValueError("WAN 0のルーターモードだけが対象です。")
    v4, v6 = row.get("connectivity"), row.get("ipv6Connectivity", "disconnected")
    if any(value not in ("connected", "disconnected") for value in (v4, v6)):
        raise ValueError("WANの接続状態が未確定です。")
    config = {k: v for k, v in row.items() if k not in ("connectivity", "ipv6Connectivity")}
    return {"ipv4": v4, "ipv6": v6 if "ipv6Connectivity" in row else None}, snapshot(
        ["ipv6Connectivity" in row, config, {k: v for k, v in data.items() if k != "interfaces"}])


def connected(status):
    return "connected" in status.values()


def _switch_state(request, catalog):
    gateway = request(catalog[operation_mode.READ]["path"], auth=True)
    if not operation_mode.standalone_router(gateway):
        raise ValueError("本体が単体ルーターモードの場合だけWANを切り替えられます。")
    data = request(catalog["wan_get"]["path"], auth=True)
    current = switch_mode(data)
    other = {key: value for key, value in data["interfaces"][0].items() if key != "switchMode"}
    return {"interface_id": 0, "switch_mode": current}, snapshot([gateway, dict(data, interfaces=[other])])


def preview(request, catalog, kind, capture):
    path = catalog["wan_get"]["path"]
    if kind in MODES:
        before, config = _switch_state(request, catalog)
        if before["switch_mode"] == MODES[kind]:
            raise ValueError("WAN 0は既に指定されたモードです。")
        if capture is not None:
            capture.update(read_path=path, original=snapshot([before, config]), expected=config)
        warning = ("ブリッジ化でNATやファイアウォールの保護が外れ、端末が外部に直接接続される可能性があります。"
                   if kind == BRIDGE else "ルーター化で二重NATやDHCPの競合が起きる可能性があります。")
        return dict(kind=kind, status="preview_only", before=before,
                    after_proposed={"interface_id": 0, "switch_mode": MODES[kind]},
                    write_attempted=False, changes_applied=False, can_apply=False,
                    write_verified_on_device=False, action_verified=False,
                    warnings=[warning + "通信断や管理IP変更に備え、現地で復旧できる環境でのみ操作してください。"])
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


def execute(request, catalog, plan, result, same_device):
    result.update(status="wan_connection_uncertain", write_attempted=True, changes_applied=None,
                  write_response_received=False, same_device=None, other_fields_match=None)
    accepted = False
    try:
        reply = request(plan.path, {}, auth=True, method="POST")
        result["write_response_received"] = True
        accepted = response_ok(reply)
    except RuntimeError:
        pass
    try:
        result["same_device"] = same_device(request(catalog["about"]["path"], auth=True))
    except (RuntimeError, ValueError, RecursionError):
        pass
    if not result["same_device"]:
        result["warnings"].append("同一機器と確認できないためWANの読み戻しを中止しました。再送せず現地で確認してください。")
        return result
    try:
        if result["kind"] in MODES:
            after, config = _switch_state(request, catalog)
            matches = after == result["after_proposed"]
        else:
            after, config = state(request(plan.read_path, auth=True))
            matches = connected(after) == result["after_proposed"]["connected"]
        result.update(after=after, other_fields_match=config == plan.expected)
        if accepted and result["other_fields_match"] and matches:
            result.update(status="wan_connection_state_observed", changes_applied=True, action_verified=True)
    except (RuntimeError, ValueError, RecursionError):
        pass
    if not result["action_verified"]:
        result["warnings"].append("接続状態または他項目の一致を確認できません。再送せず現地で確認してください。")
    return result
