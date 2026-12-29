"""Guest dialog PUT, limited to inactive profiles with no credentials."""
import os
import re
from copy import deepcopy

from guest_delete import _check, _lists, inactive_guest
from state_snapshot import snapshot

INTERNET_ONLY = "set_guest_internet_only"
FLAGS = {"set_guest_hidden": "hiddenSSID", "set_guest_isolation": "APIsolate", INTERNET_ONLY: "internetOnly"}
FIELDS = dict.fromkeys(FLAGS, ("interface_id", "ssid_index", "active"))
RENAME = "rename_guest_wifi"
FIELDS[RENAME] = ("interface_id", "ssid_index")
REQUIRED = {"type", "index", "active", "name", "security", *FLAGS.values()}
OPTIONAL = {"macAddress", "webUIAccess", "accessControl", "enterprise", "web"}


def _matches(summary, detail):
    # FETCH_SSID populates the editor separately from the guest table.
    # Summary-only fields must never enter the PUT.
    if summary.get("securityType", "NONE") != "NONE" or summary.get("password") not in (None, ""):
        return False
    common = {k: v for k, v in summary.items() if k not in ("securityType", "password")}
    return common.keys() <= detail.keys() and snapshot(common) == snapshot({k: detail[k] for k in common})


def _new_name(lists):
    name = os.environ.get("JCOM_GUEST_SSID", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", name):
        raise ValueError("ローカル環境の JCOM_GUEST_SSID に英数字・ハイフン・下線で1〜32文字を指定してください。")
    for rows in lists:
        for entry in rows:
            current = entry.get("name")
            if not isinstance(current, str) or not current.strip() or current.strip().casefold() == name.casefold():
                raise ValueError("ゲスト画面の既存SSIDと重複するか、名前を照合できません。")
    return name


def preview(request, path, change, capture):
    kind = change["kind"]
    bands, lists, summary, endpoint, row, acl, access = inactive_guest(request, path, change)
    interface, index = change["interface_id"], change["ssid_index"]
    if (not _matches(summary, row) or not REQUIRED <= row.keys() <= REQUIRED | OPTIONAL
            or row["security"] != {"type": "NONE", "personal": None, "enterprise": None}
            or any(type(row[k]) is not bool for k in FLAGS.values())
            or any(row.get(k) is not None for k in ("web", "enterprise"))
            or any(k in row and type(row[k]) is not bool for k in ("webUIAccess", "accessControl"))
            or ("macAddress" in row and not isinstance(row["macAddress"], str))
            or row.get("accessControl") or access["active"] or access["rule_count"]):
        raise ValueError("認証情報やアクセス制御のないゲストの設定を照合できません。")
    before = dict(interface_id=interface, band=bands[interface], ssid_index=index, active=False)
    after = {"active": False}
    edits = {}
    if kind == RENAME:
        key, value = "name", _new_name(lists)
        after["name_changed"] = True
        warning = "ゲストは無効のままです。新しい名前は送信前にローカル環境で確認してください。"
    else:
        key, value = FLAGS[kind], change["active"]
        if type(value) is not bool:
            raise ValueError("変更するスイッチの真偽値を指定してください。")
        if row[key] is value or (key == "APIsolate" and row["internetOnly"] and not value):
            raise ValueError("変更がないか、インターネット専用設定と競合します。")
        before[key], after[key] = row[key], value
        if kind == INTERNET_ONLY:
            if row["internetOnly"] and not row["APIsolate"]:
                raise ValueError("インターネット専用と端末間分離の状態が一致しません。")
            # The shared Wi-Fi editor forces isolation on and never clears it on release.
            before["APIsolate"] = row["APIsolate"]
            edits["APIsolate"] = after["APIsolate"] = True
            warning = ("インターネット専用を有効にし、端末間分離も有効にします。" if value else
                       "インターネット専用を解除すると、次回有効化時にLANへ接続できる可能性があります。端末間分離は維持します。")
            warning += "ゲストは無効のままです。共通画面の処理に基づき、実機での効果は未検証です。"
        elif key == "APIsolate":
            warning = "ゲストは無効のままです。分離を解除すると、次回有効化時に端末間で通信できる可能性があります。"
        else:
            warning = "ゲストは無効のままです。SSID非表示は認証の代わりにはなりません。"
    if capture is not None:
        expected = deepcopy(lists)
        edits[key] = value
        body = dict(row, **edits)
        expected_row = expected[interface][lists[interface].index(summary)]
        expected_row.update({field: v for field, v in edits.items() if field in summary})
        capture.update(endpoint=endpoint, method="PUT", read_path=path, guest_payload=body,
                       original=snapshot([bands, lists, row, acl]),
                       expected=snapshot([bands, expected, body, acl]))
    return dict(kind=kind, status="preview_only", can_apply=False, write_attempted=False,
                write_verified_on_device=False, changes_applied=False,
                before=before, after_proposed=after, warnings=[warning])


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
