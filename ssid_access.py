"""HGJ310V4 SSID access rules. Approval retains only digests of private state."""
from guest_delete import guest_detail
from state_snapshot import snapshot
import wireless

DELETE = "delete_ssid_access_rule"
CLEAR = "clear_ssid_access_rules"
FIELDS = {DELETE: "rule_id", CLEAR: "clear_rule_count"}


def read(request, catalog, change):
    interface, index = change["interface_id"], change["ssid_index"]
    bands = wireless.interfaces(request(catalog["interface_get"]["path"], auth=True))
    if interface >= len(bands):
        raise ValueError("無線インターフェースがありません。")
    base = f"/wifi/{interface}/ssid"
    if index:
        rows = request(base, auth=True, allow_list=True)
        wireless.guests(rows)  # Reject malformed or duplicate indexes.
        selected = next((row for row in rows if row["index"] == index), None)
    else:
        selected = request(base + "/0", auth=True)
    if (not wireless.valid_record(selected) or type(selected.get("index")) is not int or selected["index"] != index
            or selected.get("type") != ("guest" if index else "primary")
            or type(selected.get("active")) is not bool
            or not isinstance(selected.get("name"), str) or not selected["name"].strip()):
        raise ValueError("対象SSIDの種類と番号を確認できません。")
    detail = guest_detail(request, f"{base}/{index}", selected) if index else selected
    path = f"{base}/{index}/accessControl"
    table = request(path, auth=True)
    summary = wireless.access_summary(table)
    if "rule_ids" not in summary:
        raise ValueError("アクセス制御のルール番号が一意ではありません。")
    return {"bands": bands, "ssid": selected, "detail": snapshot(detail), "table": table}


def preview(request, catalog, change, capture):
    kind = change["kind"]
    field = FIELDS[kind]
    keys = ("interface_id", "ssid_index", field)
    if (set(change) != {"kind", *keys} or any(type(change[k]) is not int or change[k] < 0 for k in keys)
            or change["interface_id"] > (1 if change["ssid_index"] else 2)):
        raise ValueError("無線・SSID番号と対象ルール番号または削除件数を確認してください。")
    interface, index = change["interface_id"], change["ssid_index"]
    state = read(request, catalog, change)
    table = state["table"]
    before = wireless.access_summary(table)
    path = f"/wifi/{interface}/ssid/{index}/accessControl"
    if kind == CLEAR:
        if before["clear_count"] != change[field]:
            raise ValueError("全削除はアクセス制御が無効で、登録件数が指定した正の件数と一致する場合に限ります。")
        method, endpoint, rules = "POST", path + "/deletes", []
    else:
        if change[field] not in before["rule_ids"]:
            raise ValueError("指定したルールがありません。")
        method, endpoint = "DELETE", f"{path}/{change[field]}"
        rules = [row for row in table["rules"] if row["id"] != change[field]]
        if before["last_allow_rule_protected"]:
            raise ValueError("有効な許可リストの最後のルールは削除できません。")
    expected = dict(table, rules=rules)
    if capture is not None:
        capture.update(endpoint=endpoint, method=method, read_path=path,
                       original=snapshot(state), expected=snapshot(dict(state, table=expected)))
    return {**change, "band": state["bands"][interface], "ssid_active": state["ssid"]["active"],
            "before": before,
            "after_proposed": wireless.access_summary(expected), "status": "preview_only",
            "changes_applied": False, "can_apply": False, "write_attempted": False,
            "write_verified_on_device": False,
            "warnings": ["許可リストからの削除は接続を遮断し、拒否リストからの削除は接続を許す可能性があります。",
                         "削除は元に戻せません。管理画面で対象のSSIDとルール番号を確認してください。"]}
