"""Guest dialog PUT, credential-free profiles only, with separate active guest restrictions."""
import os
import re
from copy import deepcopy

from guest_delete import _check, _lists, checked_guest
from state_snapshot import snapshot
from wireless import guest_radio_identity, protected_review, profile_switch, review_only

INTERNET_ONLY = "set_guest_internet_only"
FLAGS = {"set_guest_hidden": "hiddenSSID", "set_guest_isolation": "APIsolate", INTERNET_ONLY: "internetOnly"}
FIELDS = dict.fromkeys(FLAGS, ("interface_id", "ssid_index", "active"))
RENAME = "rename_guest_wifi"
FIELDS[RENAME] = ("interface_id", "ssid_index")
RESTRICT = {"isolate_active_guest": "APIsolate", "restrict_active_guest_to_internet": "internetOnly"}
RELEASE = {"disable_active_guest_isolation": "APIsolate", "disable_active_guest_internet_only": "internetOnly"}
LIVE_RENAME = "rename_active_guest_wifi"
LIVE_HIDDEN = "set_active_guest_hidden"
FIELDS.update(dict.fromkeys((*RESTRICT, *RELEASE, LIVE_RENAME), FIELDS[RENAME]))
FIELDS[LIVE_HIDDEN] = FIELDS["set_guest_hidden"]
ALL_BANDS = (RENAME, LIVE_RENAME, LIVE_HIDDEN, *RELEASE)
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
    live = kind in (*RESTRICT, *RELEASE, LIVE_RENAME, LIVE_HIDDEN)
    bands, lists, summary, endpoint, row, acl, access = checked_guest(
        request, path, change, expected_active=live, all_bands=kind in ALL_BANDS)
    interface, index = change["interface_id"], change["ssid_index"]
    protected = protected_review(summary, row)
    if (not REQUIRED <= row.keys() <= REQUIRED | OPTIONAL
            or not (protected or (_matches(summary, row)
                    and row["security"] == {"type": "NONE", "personal": None, "enterprise": None}))
            or any(type(row[k]) is not bool for k in FLAGS.values())
            or any(row.get(k) is not None for k in ("web", "enterprise"))
            or any(k in row and type(row[k]) is not bool for k in ("webUIAccess", "accessControl"))
            or ("macAddress" in row and not isinstance(row["macAddress"], str))
            or row.get("accessControl") or access["active"] or access["rule_count"]):
        raise ValueError("ゲストの認証方式またはアクセス制御の状態を照合できません。")
    before = dict(interface_id=interface, band=bands[interface], ssid_index=index, active=live)
    after = {"active": live}
    if kind in (RENAME, LIVE_RENAME):
        edits = {"name": _new_name(lists)}
        after["name_changed"] = True
        warning = "新しい名前は送信前にローカル環境で確認してください。"
        if live:
            warning += "接続中の端末は新しい名前での再接続が必要になる場合があります。"
    else:
        if kind in RESTRICT:
            if row["internetOnly"]:
                raise ValueError("インターネット専用設定が有効なゲストは対象外です。")
            edits, warning = profile_switch(row, RESTRICT[kind], True)
        elif kind in RELEASE:
            if row.get("webUIAccess") is not False:
                raise ValueError("管理画面へのアクセスが無効と確認できるゲストだけが対象です。")
            key = RELEASE[kind]
            edits, _ = profile_switch(row, key, False)
            warning = ("端末間分離は維持します。認証なしのゲストに接続した第三者がLAN内の機器にアクセスできる可能性があります。"
                       if key == "internetOnly" else
                       "端末間分離を解除します。認証なしのゲストに接続した第三者が他の端末と通信できる可能性があります。")
        elif kind == LIVE_HIDDEN:
            edits, warning = profile_switch(row, "hiddenSSID", change["active"])
            if not change["active"] and not protected:
                warning += "認証なしのゲスト名が周囲の端末に表示されます。"
        else:
            edits, warning = profile_switch(row, FLAGS[kind], change["active"])
        before.update({field: row[field] for field in edits})
        after.update(edits)
    if protected:
        if kind in RELEASE:
            warning = "ゲスト端末からLAN内の機器や他の端末への通信範囲が広がる可能性があります。"
        return review_only(kind, before, after, row["security"]["type"], warning)
    radio = guest_radio_identity(request, bands, interface) if live else None
    if live:
        warning += "接続中の端末や管理画面との通信が途切れる可能性があります。別の管理経路を確保してください。認証なしの状態は変わりません。"
    else:
        warning += "ゲストは無効のままです。実機での効果は未検証です。"
    if capture is not None:
        expected = deepcopy(lists)
        body = dict(row, **edits)
        expected_row = expected[interface][lists[interface].index(summary)]
        expected_row.update({field: v for field, v in edits.items() if field in summary})
        capture.update(endpoint=endpoint, method="PUT", read_path=path, guest_payload=body,
                       original=snapshot([bands, lists, row, acl, radio]),
                       expected=snapshot([bands, expected, body, acl, radio]))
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
        bands, lists = _lists(request, plan.read_path, all_bands=result["kind"] in ALL_BANDS)
        detail = request(plan.path, auth=True)
        acl = request(plan.path + "/accessControl", auth=True)
        before = result["before"]
        radio = guest_radio_identity(request, bands, before["interface_id"]) if before["active"] else None
        result["settings_match"] = snapshot([bands, lists, detail, acl, radio]) == plan.expected
    except (RuntimeError, ValueError, RecursionError):
        pass
    if accepted and result["settings_match"]:
        result.update(status="applied_readback_verified", changes_applied=True)
    else:
        result["warnings"].append("結果不明です。再送せず管理画面でゲスト設定を確認してください。")
    return result
