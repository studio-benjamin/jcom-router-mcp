"""Primary and shared profile edits without credentials or automatic restart."""
import os
import re
from copy import deepcopy

from guest_delete import _check
from guest_edit import _matches, REQUIRED, OPTIONAL
import operation_mode
from state_snapshot import snapshot
from wireless import PERSONAL, access_summary, guests, interfaces, profile_switch
import wps
import wifi_restart

RENAME = "rename_primary_wifi"
FLAGS = {"set_primary_hidden": "hiddenSSID", "set_primary_isolation": "APIsolate",
         "set_primary_internet_only": "internetOnly"}
FIELDS = {RENAME: ("interface_id",), **dict.fromkeys(FLAGS, ("interface_id", "active"))}


LIVE_RENAME = "rename_active_primary_wifi"
LIVE_HIDDEN = "set_active_primary_hidden"
RESTRICT = {"isolate_active_primary": "APIsolate", "restrict_active_primary_to_internet": "internetOnly"}
RELEASE = {"disable_active_primary_isolation": "APIsolate", "disable_active_primary_internet_only": "internetOnly"}
LIVE = (LIVE_RENAME, LIVE_HIDDEN, *RESTRICT, *RELEASE)
FIELDS.update(dict.fromkeys(LIVE, ("interface_id",)))
FIELDS[LIVE_HIDDEN] = ("interface_id", "active")

SHARED_RENAME = "rename_shared_wifi"
SHARED_RELEASE = {"disable_shared_wifi_isolation": "APIsolate", "disable_shared_wifi_internet_only": "internetOnly"}
SHARED_SWITCHES = {**{kind: (key, False) for kind, key in SHARED_RELEASE.items()},
                   "isolate_shared_wifi": ("APIsolate", True),
                   "restrict_shared_wifi_to_internet": ("internetOnly", True),
                   "hide_shared_wifi": ("hiddenSSID", True), "show_shared_wifi": ("hiddenSSID", False)}
ENABLE_STEERING = "enable_band_steering"
SHARED = (*SHARED_SWITCHES, SHARED_RENAME, ENABLE_STEERING)
SHARED_READ = "ssid_bandsteering_get"


def _open_profile(row):
    security = row.get("security")
    return (isinstance(security, dict) and security.get("type") == "NONE"
            and set(security) <= {"type", "personal", "enterprise"}
            and security.get("personal") is None and security.get("enterprise") is None)


def _payload(profile):
    # The primary editor initializes both credential sections, then removes
    # them in prepareData for NONE. Keep the GET shape for readback only.
    if not _open_profile(profile):
        raise ValueError("認証情報を含む設定は送信できません。")
    return dict(profile, security={"type": "NONE"})


def _shared_state(request, catalog, kind, *, readback=False):
    profile = request(catalog[SHARED_READ]["path"], auth=True)
    _check(profile)
    required = {"active", "name", "security", "hiddenSSID", "APIsolate", "internetOnly"}
    enabling = kind == ENABLE_STEERING
    expected_active = not enabling or readback
    if (set(profile) != required or profile["active"] is not expected_active or not _open_profile(profile)
            or not isinstance(profile["name"], str) or not profile["name"].strip()
            or any(type(profile[k]) is not bool for k in ("hiddenSSID", "APIsolate", "internetOnly"))
            or (profile["internetOnly"] and not profile["APIsolate"])):
        raise ValueError("共通設定の有効状態または認証なしの形式を確認できません。認証を解除しないでください。")
    lists = []
    radios, state = wifi_restart.radio_state(request, catalog, ssid_lists=lists)
    if len(radios) != 2 or {r["band"] for r in radios} != {"2.4g", "5g"} or not all(r["active"] for r in radios):
        raise ValueError("有効な2.4GHzと5GHzの2帯域だけに対応しています。")
    details, controls = [], []
    for radio, rows in zip(radios, lists):
        for row in rows:
            _check(row)
        summary = next(row for row in rows if row["index"] == 0)
        detail = request(f'/wifi/{radio["interface_id"]}/ssid/0', auth=True)
        _check(detail)
        if (detail.get("type") != "primary" or type(detail.get("index")) is not int or detail["index"] != 0
                or not _matches(summary, detail) or not _open_profile(detail) or detail.get("active") is not True
                or detail.get("securityType", "NONE") != "NONE" or detail.get("password") not in (None, "")
                or detail.get("name") != profile["name"]):
            raise ValueError("共通設定と各帯域の有効なメインSSIDを照合できません。")
        if enabling:
            allowed = required | {"index", "type", "webUIAccess", "accessControl", "securityType", "password"}
            if (set(detail) - allowed or any(detail.get(k) is not profile[k]
                                             for k in ("hiddenSSID", "APIsolate", "internetOnly"))):
                raise ValueError("共通設定と両帯域の表示・分離・インターネット専用設定を照合できません。")
        if enabling or kind in SHARED_RELEASE:
            acl = request(f'/wifi/{radio["interface_id"]}/ssid/0/accessControl', auth=True)
            _check(acl)
            access = access_summary(acl)
            if (detail.get("webUIAccess") is not False or detail.get("accessControl", False) is not False
                    or access["active"] or access["rule_count"]):
                raise ValueError("両帯域で管理画面アクセス・アクセス制御が無効でルールがないことを確認してください。")
            controls.append(snapshot(acl))
        details.append(detail)
    # Keep lists only in the transient state. Only digests enter the approval plan.
    return dict(profile=profile, context=state["context"], radios=[r["radio"] for r in state["records"]],
                details=details, lists=lists, controls=controls)


def _new_name(lists, variable):
    value = os.environ.get(variable, "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", value):
        raise ValueError(f"{variable} に英数字・ハイフン・下線で1〜32文字を指定してください。")
    for rows in lists:
        for row in rows:
            name = row.get("name")
            if not isinstance(name, str) or not name.strip() or name.strip().casefold() == value.casefold():
                raise ValueError("既存SSIDと重複するか、名前を照合できません。")
    return value


def preview_shared(request, catalog, kind, capture):
    state = _shared_state(request, catalog, kind)
    profile = state["profile"]
    expected = deepcopy(state)
    if kind == ENABLE_STEERING:
        expected["profile"]["active"] = True
        before, after = {"band_steering": False}, {"band_steering": True}
        warning = "2.4GHzと5GHzの設定が共通になり、端末の接続帯域が変わる可能性があります。"
    elif kind == SHARED_RENAME:
        value = _new_name(state["lists"], "JCOM_SHARED_SSID")
        expected["profile"]["name"] = value
        for i, rows in enumerate(expected["lists"]):
            next(row for row in rows if row["index"] == 0)["name"] = value
            expected["details"][i]["name"] = value
        before, after = {"name_changed": False}, {"name_changed": True}
        warning = "両帯域のSSID名が変わります。新しい名前をローカルで確認し、端末を再接続してください。"
    else:
        key, value = SHARED_SWITCHES[kind]
        edits, warning = profile_switch(profile, key, value)
        expected["profile"].update(edits)
        before, after = {field: profile[field] for field in edits}, edits
        if kind in SHARED_RELEASE:
            if any(detail.get(field) is not profile[field] for detail in state["details"]
                   for field in ("APIsolate", "internetOnly")):
                raise ValueError("両帯域の端末間分離とインターネット専用設定が共通設定と一致しません。")
            warning = ("端末間分離は維持します。両帯域で第三者がLAN内の機器にアクセスできる可能性があります。"
                       if key == "internetOnly" else
                       "両帯域で端末間分離を解除します。第三者が他の端末と通信できる可能性があります。")
        elif key == "hiddenSSID":
            warning = ("非表示にしても認証の代わりにはなりません。端末の再設定が必要になる場合があります。"
                       if value else "認証なしのSSID名が周囲の端末に表示され、第三者が接続する可能性があります。")
    if capture is not None:
        capture.update(endpoint=catalog[SHARED_READ]["path"], method="PUT",
                       primary_payload=_payload(expected["profile"]),
                       original=snapshot(state), expected=snapshot(expected))
    return dict(kind=kind, status="preview_only", before=before,
                after_proposed=after, changes_applied=False, write_attempted=False, can_apply=False,
                write_verified_on_device=False, warnings=[warning,
                "両帯域の共通設定です。管理画面への接続が切れる可能性があります。有線接続で確認してください。",
                "認証なしの状態は変わりません。再起動は要求せず、実際の通信制限は確認しません。"])


def _personal_review(summary, detail):
    """Compare public fields only. Session-bound keys must never enter a PUT."""
    security = detail.get("security")
    if not isinstance(security, dict) or security.get("type") not in PERSONAL:
        return False
    personal = security.get("personal")
    if (not isinstance(personal, dict) or personal.get("encryption") not in ("AES", "AES/TKIP", "TKIP")
            or security.get("enterprise") is not None or set(security) - {"type", "personal", "enterprise"}
            or set(personal) - {"encryption", "password"}):
        return False
    mode = security["type"]
    if summary.get("securityType", mode) != mode:
        return False
    if "security" in summary:
        listed = summary["security"]
        if not isinstance(listed, dict) or listed.get("type") != mode:
            return False
        if "personal" in listed:
            branch = listed["personal"]
            if not isinstance(branch, dict) or branch.get("encryption") != personal["encryption"]:
                return False
    elif "securityType" not in summary:
        return False
    common = {k: v for k, v in summary.items() if k not in ("security", "securityType", "password")}
    return common.keys() <= detail.keys() and snapshot(common) == snapshot({k: detail[k] for k in common})


def _read(request, catalog, index, *, live, allow_review=False):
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
    if (not operation_mode.standalone_router(mode) or wps.describe(pairing)["status"] == "in_progress"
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
    personal_review = allow_review and _personal_review(summary, detail)
    if (not REQUIRED <= detail.keys() <= REQUIRED | OPTIONAL or detail["type"] != "primary"
            or type(detail["index"]) is not int or detail["index"] != 0
            or summary.get("active") is not live or detail["active"] is not live
            or not isinstance(detail["name"], str) or not detail["name"].strip()
            or summary.get("name") != detail["name"]
            or not (personal_review or (_matches(summary, detail)
                    and detail["security"] == {"type": "NONE", "personal": None, "enterprise": None}))
            or any(type(detail[k]) is not bool for k in ("hiddenSSID", "APIsolate", "internetOnly"))
            or any(detail.get(k) is not None for k in ("enterprise", "web"))
            or any(k in detail and type(detail[k]) is not bool for k in ("webUIAccess", "accessControl"))
            or ("macAddress" in detail and not isinstance(detail["macAddress"], str))
            or detail.get("accessControl") or access["active"] or access["rule_count"]):
        raise ValueError("メインSSIDの有効状態、認証情報とアクセス制御の有無を照合できません。")
    radio = None
    if live:
        radio = get(f"/wifi/{index}/radio")
        if radio.get("active") is not True or (detail["internetOnly"] and not detail["APIsolate"]):
            raise ValueError("対象の無線帯域が停止中か、端末間分離の状態が不整合です。")
    return dict(bands=bands, mode=mode, pairing=pairing, steering=steering, lists=lists, detail=detail, acl=acl, radio=radio)


def preview(request, catalog, change, capture):
    index, kind = change["interface_id"], change["kind"]
    live = kind in LIVE
    state = _read(request, catalog, index, live=live, allow_review=True)
    mode = state["detail"]["security"]["type"]
    before = dict(interface_id=index, band=state["bands"][index], ssid_index=0, active=live)
    after = dict(active=live)
    if kind in (RENAME, LIVE_RENAME):
        value = _new_name(state["lists"], "JCOM_PRIMARY_SSID")
        edits = {"name": value}
        after["name_changed"] = True
        warning = "新しいSSID名はローカル環境で確認してください。"
    else:
        if kind in RESTRICT:
            edits, warning = profile_switch(state["detail"], RESTRICT[kind], True)
        elif kind in RELEASE:
            detail = state["detail"]
            if detail.get("webUIAccess") is not False:
                raise ValueError("管理画面へのアクセスが無効と確認できるメインSSIDだけが対象です。")
            key = RELEASE[kind]
            edits, _ = profile_switch(detail, key, False)
            warning = ("端末間分離は維持します。認証なしで接続した第三者がLAN内の機器にアクセスできる可能性があります。"
                       if key == "internetOnly" else
                       "端末間分離を解除します。認証なしで接続した第三者が他の端末と通信できる可能性があります。")
        else:
            key = "hiddenSSID" if kind == LIVE_HIDDEN else FLAGS[kind]
            edits, warning = profile_switch(state["detail"], key, change["active"])
            if live and not change["active"] and mode == "NONE":
                warning += "認証なしのSSID名が周囲に表示され、第三者が接続する可能性があります。"
        before.update({field: state["detail"][field] for field in edits})
        after.update(edits)
    if mode in PERSONAL:
        if kind in RELEASE:
            warning = "接続端末からLAN内の機器や他の端末への通信範囲が広がる可能性があります。"
        before.update(security=mode)
        after.update(security=mode)
        return dict(kind=kind, status="review", before=before, after_proposed=after,
                    changes_applied=False, write_attempted=False, can_apply=False,
                    write_verified_on_device=False, blocked_by="wifi_credential_preservation_unverified",
                    warnings=[warning, "認証付きメインSSIDは比較専用です。パスワードの維持を確認できないため送信しません。"])
    impact = ("認証なしのメインSSIDは有効なままです。通信断や再接続に備えて、有線の管理経路を確保してください。"
              if live else "メインSSIDは無効のままです。非表示や端末間分離は認証の代わりにはなりません。")
    if capture is not None:
        expected = deepcopy(state)
        expected["detail"].update(edits)
        summary = next(row for row in expected["lists"][index] if row["index"] == 0)
        summary.update({field: value for field, value in edits.items() if field in summary})
        capture.update(endpoint=f"/wifi/{index}/ssid/0", method="PUT", primary_payload=_payload(expected["detail"]),
                       original=snapshot(state), expected=snapshot(expected))
    return dict(kind=kind, status="preview_only", before=before, after_proposed=after,
                changes_applied=False, write_attempted=False, can_apply=False, write_verified_on_device=False,
                warnings=[warning, impact,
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
        if result["kind"] in SHARED:
            actual = _shared_state(request, catalog, result["kind"], readback=True)
        else:
            actual = _read(request, catalog, result["before"]["interface_id"], live=result["kind"] in LIVE)
        result["settings_match"] = snapshot(actual) == plan.expected
    except (ValueError, RuntimeError, RecursionError):
        pass
    if accepted and result["settings_match"]:
        result.update(status="applied_readback_verified", changes_applied=True)
    else:
        result["warnings"].append("結果不明です。再送せず管理画面で確認してください。")
    return result
