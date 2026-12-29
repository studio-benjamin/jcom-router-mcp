"""Shared frontend GETs and single-row deletion contracts. Not device-verified."""
from copy import deepcopy
from state_snapshot import snapshot
import wifi_schedule

# These wrappers exist in the shared code. Firmware support and menu visibility vary.
# Never include them in automatic diagnostic or screen reads.
READS = {
    "privacy_policy_get": ("system", "/gateway/privacyPolicy"),
    "wan_connection_type_detect": ("network", "/network/wan/connectionTypeDetect"),
    "xpon_get": ("network", "/network/xpon"),
    "gpon_get": ("network", "/network/xpon/gpon"),
    "gpon_gem_get": ("network", "/network/xpon/gpon/gem"),
    "powersave_mode_get": ("system", "/gateway/powersave"),
    "eco_get": ("system", "/gateway/eco"),
    "deactivation_get": ("wifi", "/wifi/deactivation"),
    "webaccess_get": ("wifi", "/wifi/webaccess"),
    "easymesh_get": ("wifi", "/wifi/easymesh"),
    "staticroute_list": ("rules", "/service/staticRoute"),
    "staticroute_ipv6_list": ("rules", "/service/staticRouteIpv6"),
    "access_control_ipv4_get": ("security", "/security/accessControl?filter=ipv4"),
    "access_control_ipv6_get": ("security", "/security/accessControl?filter=ipv6"),
    "ftp_get": ("media_qos", "/mediashare/ftp2"),
    "samba_get": ("media_qos", "/mediashare/samba2"),
    "dlna_get": ("media_qos", "/mediashare/dlna2"),
    "webdav_get": ("media_qos", "/mediashare/webdav2"),
    "torrent_get": ("media_qos", "/mediashare/torrent2"),
    "timemachine_get": ("media_qos", "/mediashare/timemachine2"),
}
# Shared GET wrappers confirm the paths, not a device response schema.
# Expose only literal allowlisted fields and never infer consent or link health.
PON = {"xpon_get", "gpon_get", "gpon_gem_get"}
# The shared user type enum and list store agree on these two account classes.
# Do not infer the management list path from the separate web login form.
USER_LIST = "user_list"
ACCOUNT_PATHS = {"mediashare": "/gateway/users/mediashare", "vpn": "/gateway/users/vpn"}


def validate_scope(operation, scope):
    if operation == USER_LIST:
        if not isinstance(scope, str) or scope not in ACCOUNT_PATHS:
            raise ValueError("共有用またはVPN用の利用者種別を指定してください。")
    elif scope is not None:
        raise ValueError("利用者種別はuser_list専用です。")


def account_count(request, scope, firmware):
    validate_scope(USER_LIST, scope)
    if firmware != "2.1.5":
        raise ValueError("利用者件数の照会は2.1.5専用です。")
    result = dict(operation=USER_LIST, category="security", account_type=scope,
                  status="experimental_read", device_verified=False, changes_applied=False,
                  settings={}, note="指定した種別の登録件数のみです。機種対応は未確認です。")
    try:
        rows = request(ACCOUNT_PATHS[scope], auth=True, allow_list=True)
        if not isinstance(rows, list):
            raise ValueError
        seen = set()
        for row in rows:
            _check(row)
            key = row.get("id")
            if type(key) is not int or key < 0 or key in seen or row.get("type", scope) != scope:
                raise ValueError
            seen.add(key)
        result["settings"] = {"account_count": len(seen)}
    except (ValueError, RuntimeError):
        result["unavailable"] = [USER_LIST]
    return result


FAMILIES = {"access_control_ipv4_get": "ipv4", "access_control_ipv6_get": "ipv6"}
PARENTAL_RULES = "parentalcontrol_rule_get"
TABLES = {PARENTAL_RULES, "staticroute_list", "staticroute_ipv6_list", "deactivation_get", *FAMILIES}


def _check(data):
    if (not isinstance(data, dict) or {"error", "failure", "errorCode"}.intersection(data) or data.get("errors")
            or data.get("success", True) is not True):
        raise ValueError("照会結果が不明です。")


ROUTES = {"staticroute_list", "staticroute_ipv6_list"}
# Read operation, DELETE prefix, frontend function and impact.
ROUTE_WARNING = "静的経路を削除すると対象ネットワークへの通信が切れる場合があります。"
ACCESS_WARNING = "アクセス制御の削除で通信が遮断されたり、許可範囲が広がったりする場合があります。"
DELETIONS = {
    "delete_parental_rule": (PARENTAL_RULES, "/security/parentalControl/", "parentalcontrol_delete",
                             "保護者設定の共通ルールを削除すると、対象端末の通信制限が解除される可能性があります。"),
    "delete_static_route_ipv4": ("staticroute_list", "/service/staticRoute/", "staticroute_delete_one", ROUTE_WARNING),
    "delete_static_route_ipv6": ("staticroute_ipv6_list", "/service/staticRouteIpv6/", "staticroute_ipv6_delete_one", ROUTE_WARNING),
    "delete_access_control_ipv4": ("access_control_ipv4_get", "/security/accessControl/ipv4/", "access_control_ipv4_delete_one", ACCESS_WARNING),
    "delete_access_control_ipv6": ("access_control_ipv6_get", "/security/accessControl/ipv6/", "access_control_ipv6_delete_one", ACCESS_WARNING),
    "delete_wifi_deactivation": ("deactivation_get", "/wifi/deactivation/", "deactivation_delete_one",
                                 "停止予定を削除すると予定時刻にWi-Fiが停止しない場合があります。"),
}
DELETE_KINDS = {spec[0]: kind for kind, spec in DELETIONS.items()}
DELETE_APIS = {spec[2] for spec in DELETIONS.values()}


def _table(operation, data):
    _check(data)
    if operation in FAMILIES:
        data = data.get(FAMILIES[operation])
        _check(data)
    return data


def _summary(operation, data, *, strict=False):
    # Only the frontend's native table shape can authorize deletion.
    native_table = isinstance(data, dict)
    if not strict and isinstance(data, list) and operation in TABLES - FAMILIES.keys():
        data = {"rules": data}
    if operation == "gpon_gem_get" and isinstance(data, list):
        for row in data:
            _check(row)
        return {"entry_count": len(data)}
    data = _table(operation, data)
    result = {}
    if operation in PON and data.get("status") in ("connected", "disconnected", "up", "down"):
        result["status"] = data["status"]
    if operation == "wan_connection_type_detect" and data.get("connectionType") in ("static", "dynamic"):
        result["connectionType"] = data["connectionType"]
    if operation == PARENTAL_RULES:
        if "list" in data or not isinstance(data.get("rules"), list):
            raise ValueError("保護者設定の共通ルール一覧が不明です。")
    if "active" in data:
        if type(data["active"]) is not bool:
            raise ValueError("一覧の有効状態が不明です。")
        result["active"] = data["active"]
    key = "list" if operation in ROUTES else "rules"
    if operation in ROUTES and "rules" in data:
        if strict or "list" in data:
            raise ValueError("経路一覧の形式が不明です。")
        native_table = False
        key = "rules"
    if operation in TABLES and (key in data or strict or operation in FAMILIES):
        rows = data.get(key)
        if not isinstance(rows, list):
            raise ValueError("ルール一覧の形式が不明です。")
        for row in rows:
            _check(row)
            if "active" in row and type(row["active"]) is not bool:
                raise ValueError("ルールの有効状態が不明です。")
        result["rule_count"] = len(rows)
        ids = [row.get("id") for row in rows]
        if all(type(i) is int and i >= 0 for i in ids) and len(ids) == len(set(ids)):
            result["rule_ids"] = ids
            if native_table:
                result["rule_states"] = [{"rule_id": row["id"], "active": row.get("active")} for row in rows]
        elif strict:
            raise ValueError("ルール番号が不明または重複しています。")
        if rows and all("active" in row for row in rows):
            result["active_rule_count"] = sum(row["active"] for row in rows)
    if not result:
        raise ValueError("対応する設定がありません。")
    return result


def parental_rules(data):
    try:
        return _summary(PARENTAL_RULES, data, strict=True)
    except ValueError:
        return {"format_unavailable": True}


def preview_delete(request, change, capture, catalog):
    kind = change["kind"]
    rule_id = change.get("rule_id")
    if set(change) != {"kind", "rule_id"} or type(rule_id) is not int or rule_id < 0:
        raise ValueError("削除するルール番号を1件だけ指定してください。")
    operation, prefix, _, warning = DELETIONS[kind]
    path = catalog[operation]["path"] if operation == PARENTAL_RULES else READS[operation][1]
    data = request(path, auth=True)
    before = _summary(operation, data, strict=True)
    if rule_id not in before["rule_ids"]:
        raise ValueError("指定したルール番号がありません。")
    expected = deepcopy(data)
    table = _table(operation, expected)
    key = "list" if operation in ROUTES else "rules"
    del table[key][before["rule_ids"].index(rule_id)]
    after = _summary(operation, expected, strict=True)
    impact = {}
    if operation == wifi_schedule.READ:
        before["rule"], impact["weekly_hours"] = wifi_schedule.deletion_impact(data, rule_id)
    if capture is not None:
        capture.update(endpoint=prefix + str(rule_id), read_path=path,
                       original=snapshot(data), expected=snapshot(expected))
    return {**impact, "kind": kind, "rule_id": rule_id, "before": before, "after_proposed": after,
            "status": "preview_only", "changes_applied": False, "write_attempted": False,
            "can_apply": False, "write_verified_on_device": False,
            "warnings": [warning, "実機未検証です。削除前に管理画面で番号と対象を照合してください。"]}


LOOKUP_TABLES = ROUTES | set(FAMILIES) | {wifi_schedule.READ}


def validate_lookup(operation, rule_id):
    if rule_id is not None and (type(rule_id) is not int or rule_id < 0 or operation not in LOOKUP_TABLES):
        raise ValueError("静的経路・アクセス制御・Wi-Fi停止予定の照会には0以上の整数でルール番号を指定してください。")


def read(request, operation, firmware, *, rule_id=None):
    validate_lookup(operation, rule_id)
    if firmware != "2.1.5" or operation not in READS:
        raise ValueError("追加照会は2.1.5の対応操作だけに限定しています。")
    category, path = READS[operation]
    result = {"operation": operation, "category": category, "status": "experimental_read",
              "device_verified": False, "changes_applied": False,
              "note": "共通画面コードの固定GETです。実機対応は未確認です。取得不能は無効や0件を意味しません。"}
    if operation == "wan_connection_type_detect":
        result["note"] += "接続方式の検出に伴い、回線側に通信が発生する可能性があります。"
    elif operation == "privacy_policy_get":
        result["note"] += "activeの値から同意の有無は判断できません。"
    try:
        data = request(path, auth=True, allow_list=operation in TABLES or operation == "gpon_gem_get")
        if operation == wifi_schedule.READ and rule_id is not None:
            result["settings"] = wifi_schedule.lookup(data, rule_id)
            return result
        summary = _summary(operation, data, strict=rule_id is not None)
        if rule_id is None:
            result["settings"] = summary
        else:
            selected = next((row for row in summary["rule_states"] if row["rule_id"] == rule_id), None)
            settings = {"rule_id": rule_id, "found": selected is not None}
            if selected is not None:
                settings["active"] = selected["active"]
            if "active" in summary:
                settings["table_active"] = summary["active"]
            result["settings"] = settings
        if operation == wifi_schedule.READ:
            result["settings"].update(wifi_schedule.describe(data))
    except (RuntimeError, ValueError):
        result.update(settings={}, unavailable=[operation])
    return result
