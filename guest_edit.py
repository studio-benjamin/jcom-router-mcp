"""Guest dialog PUT, limited to inactive profiles with no credentials."""
from copy import deepcopy

from guest_delete import _check, _lists, inactive_guest
from state_snapshot import snapshot

FLAGS = {"set_guest_hidden": "hiddenSSID", "set_guest_isolation": "APIsolate"}
FIELDS = dict.fromkeys(FLAGS, ("interface_id", "ssid_index", "active"))
REQUIRED = {"type", "index", "active", "name", "security", "internetOnly", *FLAGS.values()}
OPTIONAL = {"macAddress", "webUIAccess", "accessControl", "enterprise", "web"}


def preview(request, path, change, capture):
    kind, value = change["kind"], change["active"]
    key = FLAGS[kind]
    if type(value) is not bool:
        raise ValueError("変更するスイッチの真偽値を指定してください。")
    bands, lists, row, endpoint, detail, acl, access = inactive_guest(request, path, change)
    interface, index = change["interface_id"], change["ssid_index"]
    # The dialog copies the list row. Require the independent detail view to agree.
    if (snapshot(row) != snapshot(detail) or not REQUIRED <= row.keys() <= REQUIRED | OPTIONAL
            or row["security"] != {"type": "NONE", "personal": None, "enterprise": None}
            or any(type(row[k]) is not bool for k in (*FLAGS.values(), "internetOnly"))
            or any(row.get(k) is not None for k in ("web", "enterprise"))
            or any(k in row and type(row[k]) is not bool for k in ("webUIAccess", "accessControl"))
            or ("macAddress" in row and not isinstance(row["macAddress"], str))
            or row.get("accessControl") or access["active"] or access["rule_count"]):
        raise ValueError("認証情報やアクセス制御のないゲストの設定を照合できません。")
    if row[key] is value or (key == "APIsolate" and row["internetOnly"] and not value):
        raise ValueError("変更がないか、インターネット専用設定と競合します。")
    if capture is not None:
        expected = deepcopy(lists)
        body = dict(row, **{key: value})
        expected[interface][lists[interface].index(row)] = body
        capture.update(endpoint=endpoint, method="PUT", read_path=path, guest_payload=body,
                       original=snapshot([bands, lists, detail, acl]),
                       expected=snapshot([bands, expected, body, acl]))
    return dict(kind=kind, status="preview_only", can_apply=False, write_attempted=False,
                write_verified_on_device=False, changes_applied=False,
                before=dict(interface_id=interface, band=bands[interface], ssid_index=index,
                            active=False, **{key: row[key]}),
                after_proposed={"active": False, key: value},
                warnings=["ゲストは無効のままです。SSID非表示は認証の代わりにはなりません。"])


def execute(request, plan, result, body):
    result.update(status="write_outcome_uncertain", write_attempted=True, changes_applied=None,
                  write_response_received=False, settings_match=None)
    accepted = False
    try:
        reply = request(plan.path, body, auth=True, method="PUT")
        result["write_response_received"] = True
        _check(reply)
        accepted = True
    except (RuntimeError, ValueError):
        pass
    try:
        bands, lists = _lists(request, plan.read_path)
        detail = request(plan.path, auth=True)
        acl = request(plan.path + "/accessControl", auth=True)
        result["settings_match"] = snapshot([bands, lists, detail, acl]) == plan.expected
    except (RuntimeError, ValueError, RecursionError):
        pass
    if accepted and result["settings_match"]:
        result.update(status="applied_readback_verified", changes_applied=True)
    else:
        result["warnings"].append("結果不明です。再送せず管理画面でゲスト設定を確認してください。")
    return result
