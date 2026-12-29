"""One inactive guest SSID, identified locally by the list and detail views."""
from state_snapshot import snapshot
from wireless import access_summary, guests, interfaces, valid_record

KIND = "delete_guest_wifi"


def _check(row):
    if not valid_record(row):
        raise ValueError("無線設定の応答を確認できません。")


def _lists(request, path, *, all_bands=False):
    data = request(path, auth=True)
    _check(data)
    bands = interfaces(data)
    lists = []
    for i in range(len(bands) if all_bands else min(2, len(bands))):
        rows = request(f"/wifi/{i}/ssid", auth=True, allow_list=True)
        guests(rows)
        for row in rows:
            _check(row)
        if not any(row["index"] == 0 and row["type"] != "guest" for row in rows):
            raise ValueError("メインSSIDを確認できません。")
        lists.append(rows)
    return bands, lists


def guest_detail(request, endpoint, selected):
    index, expected_active = selected["index"], selected["active"]
    detail = request(endpoint, auth=True)
    _check(detail)
    if (detail.get("type") != "guest" or type(detail.get("index")) is not int or detail["index"] != index
            or detail.get("active") is not expected_active or detail.get("name") != selected["name"]):
        raise ValueError("ゲストSSIDの一覧と詳細が一致しません。")
    security = detail.get("security")
    if "security" in detail and not valid_record(security):
        raise ValueError("ゲストSSIDの認証情報を確認できません。")
    modes = [row["securityType"] for row in (selected, detail) if "securityType" in row]
    if "security" in detail:
        modes.append(security.get("type"))
    if (("securityType" in selected and len(modes) < 2)
            or any(not isinstance(mode, str) or not mode.strip() or mode != modes[0] for mode in modes)):
        raise ValueError("ゲストSSIDの認証方式が一致しません。")
    return detail


def checked_guest(request, path, change, *, expected_active, all_bands=False):
    interface, index = change["interface_id"], change["ssid_index"]
    if type(interface) is not int or interface not in (0, 1) or type(index) is not int or index <= 0:
        raise ValueError("ゲストの帯域番号と正のSSID番号を指定してください。")
    bands, lists = _lists(request, path, all_bands=all_bands)
    if interface >= len(lists):
        raise ValueError("対象の無線帯域がありません。")
    rows = lists[interface]
    selected = next((r for r in rows if r["index"] == index), None)
    if (not selected or selected["type"] != "guest" or selected["active"] is not expected_active
            or not isinstance(selected.get("name"), str) or not selected["name"].strip()):
        raise ValueError("ゲストSSIDの種類・名前・対象の有効状態を確認できません。")
    endpoint = f"/wifi/{interface}/ssid/{index}"
    detail = guest_detail(request, endpoint, selected)
    acl = request(endpoint + "/accessControl", auth=True)
    _check(acl)
    access = access_summary(acl)
    return bands, lists, selected, endpoint, detail, acl, access


def preview(request, path, change, capture):
    interface, index = change["interface_id"], change["ssid_index"]
    bands, lists, _, endpoint, detail, acl, access = checked_guest(request, path, change, expected_active=False)
    rows = lists[interface]
    if access["active"] or access["rule_count"]:
        raise ValueError("アクセス制御が有効またはルールが残っているSSIDは削除できません。")
    if capture is not None:
        remaining = list(lists)
        remaining[interface] = [r for r in rows if r["index"] != index]
        capture.update(endpoint=endpoint, method="DELETE", read_path=path,
                       original=snapshot([bands, lists, detail, acl]), expected=snapshot([bands, remaining]))
    return dict(kind=KIND, status="preview_only", can_apply=False, write_attempted=False,
                write_verified_on_device=False, changes_applied=False,
                before=dict(interface_id=interface, band=bands[interface], ssid_index=index,
                            active=False, guest_count=len(guests(rows))),
                after_proposed=dict(delete_ssid_index=index, guest_count=len(guests(rows)) - 1),
                warnings=["ゲストSSIDと認証設定が失われます。管理画面で帯域と番号を照合してください。"])


def execute(request, plan, result):
    result.update(status="write_outcome_uncertain", write_attempted=True, changes_applied=None,
                  write_response_received=False, settings_match=None)
    accepted = False
    try:
        reply = request(plan.path, {}, auth=True, method="DELETE")
        result["write_response_received"] = True
        _check(reply)
        accepted = True
    except (RuntimeError, ValueError):
        pass
    try:
        result["settings_match"] = snapshot(_lists(request, plan.read_path)) == plan.expected
    except (RuntimeError, ValueError, RecursionError):
        pass
    if accepted and result["settings_match"]:
        result.update(status="applied_readback_verified", changes_applied=True)
    else:
        result["warnings"].append("結果不明です。再送せず管理画面でSSID一覧を確認してください。")
    return result
