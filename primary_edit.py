"""Single-band primary profile edits without credentials or automatic restart."""
import os
import re
from copy import deepcopy

from guest_delete import _check
from guest_edit import _matches, REQUIRED, OPTIONAL
from state_snapshot import snapshot
from wireless import access_summary, guests, interfaces
import wps

RENAME = "rename_primary_wifi"
FLAGS = {"set_primary_hidden": "hiddenSSID", "set_primary_isolation": "APIsolate"}
FIELDS = {RENAME: ("interface_id",), **dict.fromkeys(FLAGS, ("interface_id", "active"))}


def _read(request, catalog, index):
    def get(path):
        data = request(path, auth=True)
        _check(data)
        return data

    bands = interfaces(get(catalog["interface_get"]["path"]))
    if type(index) is not int or not 0 <= index < len(bands):
        raise ValueError("メインWi-Fiの帯域番号を確認してください。")
    mode = get(catalog["qmode_get"]["path"])
    pairing = get(catalog["wps_get"]["path"])
    steering = get(catalog["ssid_bandsteering_get"]["path"])
    if (mode.get("operation") != "router" or wps.describe(pairing)["status"] == "in_progress"
            or steering.get("active") is not False):
        raise ValueError("ルーターモードでWPS受付とバンドステアリングが停止中の場合だけ変更できます。")
    lists = []
    for i in range(len(bands)):
        rows = request(f"/wifi/{i}/ssid", auth=True, allow_list=True)
        guests(rows)
        for row in rows:
            _check(row)
        if not any(row["index"] == 0 and row["type"] == "primary" for row in rows):
            raise ValueError("メインSSIDを特定できません。")
        lists.append(rows)
    path = f"/wifi/{index}/ssid/0"
    detail = get(path)
    acl = get(path + "/accessControl")
    access = access_summary(acl)
    summary = next(row for row in lists[index] if row["index"] == 0)
    if (not REQUIRED <= detail.keys() <= REQUIRED | OPTIONAL or detail["type"] != "primary"
            or type(detail["index"]) is not int or detail["index"] != 0
            or summary.get("active") is not False or detail["active"] is not False
            or not isinstance(detail["name"], str) or not detail["name"].strip()
            or summary.get("name") != detail["name"] or not _matches(summary, detail)
            or detail["security"] != {"type": "NONE", "personal": None, "enterprise": None}
            or any(type(detail[k]) is not bool for k in ("hiddenSSID", "APIsolate", "internetOnly"))
            or any(detail.get(k) is not None for k in ("enterprise", "web"))
            or any(k in detail and type(detail[k]) is not bool for k in ("webUIAccess", "accessControl"))
            or ("macAddress" in detail and not isinstance(detail["macAddress"], str))
            or detail.get("accessControl") or access["active"] or access["rule_count"]):
        raise ValueError("停止中で認証情報・アクセス制御のないメインSSIDを確認できません。")
    return dict(bands=bands, mode=mode, pairing=pairing, steering=steering, lists=lists, detail=detail, acl=acl)


def preview(request, catalog, change, capture):
    index, kind = change["interface_id"], change["kind"]
    state = _read(request, catalog, index)
    before = dict(interface_id=index, band=state["bands"][index], ssid_index=0, active=False)
    after = dict(active=False)
    if kind == RENAME:
        key, value = "name", os.environ.get("JCOM_PRIMARY_SSID", "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", value):
            raise ValueError("JCOM_PRIMARY_SSID に英数字・ハイフン・下線で1〜32文字を指定してください。")
        for rows in state["lists"]:
            for row in rows:
                name = row.get("name")
                if not isinstance(name, str) or not name.strip() or name.strip().casefold() == value.casefold():
                    raise ValueError("既存SSIDと重複するか、名前を照合できません。")
        after["name_changed"] = True
    else:
        key, value = FLAGS[kind], change["active"]
        if (type(value) is not bool or state["detail"][key] is value
                or (key == "APIsolate" and not value and state["detail"]["internetOnly"])):
            raise ValueError("変更内容が不正、変更なし、またはインターネット専用設定と競合します。")
        before[key], after[key] = state["detail"][key], value
    if capture is not None:
        expected = deepcopy(state)
        expected["detail"][key] = value
        summary = next(row for row in expected["lists"][index] if row["index"] == 0)
        if key in summary:
            summary[key] = value
        capture.update(endpoint=f"/wifi/{index}/ssid/0", method="PUT", primary_payload=expected["detail"],
                       original=snapshot(state), expected=snapshot(expected))
    return dict(kind=kind, status="preview_only", before=before, after_proposed=after,
                changes_applied=False, write_attempted=False, can_apply=False, write_verified_on_device=False,
                warnings=["メインSSIDは無効のままです。非表示や端末間分離は認証の代わりにはなりません。",
                          "Wi-Fi再起動要求は送りません。読み戻しが一致しても運用時の反映は未確認です。"])


def execute(request, catalog, plan, result, body):
    result.update(status="write_outcome_uncertain", write_attempted=True, changes_applied=None,
                  write_response_received=False, settings_match=None, restart_requested=False)
    accepted = False
    try:
        reply = request(plan.path, body, auth=True, method="PUT")
        result["write_response_received"] = True
        _check(reply)
        accepted = True
    except (ValueError, RuntimeError):
        pass
    try:
        actual = _read(request, catalog, result["before"]["interface_id"])
        result["settings_match"] = snapshot(actual) == plan.expected
    except (ValueError, RuntimeError, RecursionError):
        pass
    if accepted and result["settings_match"]:
        result.update(status="applied_readback_verified", changes_applied=True)
    else:
        result["warnings"].append("結果不明です。再送せず管理画面で確認してください。")
    return result
