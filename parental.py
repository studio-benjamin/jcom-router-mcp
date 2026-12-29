"""HGJ310V4 managed-rule projections and single-row change contracts."""
from copy import deepcopy
import re

from audit import ip_address
from change_contract import _mac

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
TABLES = {"managed_sites_get": "rules", "managed_services_get": "rules",
          "managed_devices_get": "devices"}
ACTIONS = {action + "_managed_" + category: "managed_" + category + "s_get"
           for category in ("site", "service", "device") for action in ("schedule", "delete")}
SCHEDULES = [key for key in ACTIONS if key.startswith("schedule_")]
DELETIONS = [key for key in ACTIONS if key.startswith("delete_")]


def _schedule(days, start, end):
    if (not isinstance(days, list) or not 1 <= len(days) <= 7
            or any(day not in DAYS for day in days) or len(set(days)) != len(days)
            or not isinstance(start, str) or not isinstance(end, str)
            or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):00", start)
            or not re.fullmatch(r"(?:[01][0-9]|2[0-4]):00", end) or start >= end):
        raise ValueError("曜日を重複なく指定し、同日内の毎正時で開始・終了を指定してください。")
    return {"always": False, "day": sorted(days, key=DAYS.index), "time": {"start": start, "end": end}}


def _summary(operation, row):
    if (not isinstance(row, dict) or type(row.get("id")) is not int or row["id"] < 0
            or type(row.get("active")) is not bool or not isinstance(row.get("schedule"), dict)):
        raise ValueError("制限ルールの形式が不明です。")
    schedule = row["schedule"]
    if schedule.get("always") is True:
        public = {"always": True}
    elif schedule.get("always") is False and isinstance(schedule.get("time"), dict):
        public = _schedule(schedule.get("day"), schedule["time"].get("start"), schedule["time"].get("end"))
    else:
        raise ValueError("スケジュールの形式が不明です。")
    result = {"rule_id": row["id"], "active": row["active"], "schedule": public}
    if operation == "managed_services_get":
        start, end = row.get("startPort"), row.get("endPort")
        proto = row.get("protocol")
        if (type(start) is not int or type(end) is not int or not 1 <= start <= end <= 65535
                or not isinstance(proto, str) or proto.upper() not in ("TCP", "UDP", "TCP/UDP")):
            raise ValueError("サービスのプロトコルまたはポート範囲が不明です。")
        result.update(protocol=proto.upper(), start_port=start, end_port=end)
    else:
        allowed = ("allow", "block") if operation == "managed_devices_get" else ("site", "keyword")
        if row.get("type") not in allowed:
            raise ValueError("制限ルールの種別が不明です。")
        result["type"] = row["type"]
    return result


def summarize_table(operation, data):
    """No router-provided names, destinations, MAC addresses or free-form strings."""
    key = TABLES[operation]
    if not isinstance(data, dict) or not isinstance(data.get(key), list) or type(data.get("active")) is not bool:
        raise ValueError("制限一覧の形式が不明です。")
    summaries = [_summary(operation, r) for r in data[key]]
    if len({r["rule_id"] for r in summaries}) != len(summaries):
        raise ValueError("制限ルールIDが重複しています。")
    result = {"active": data["active"], "entries": summaries}
    if key == "devices":
        if data.get("type") not in ("allow", "block"):
            raise ValueError("端末制限のモードを判定できません。")
        result["default_type"] = data["type"]
    return result


def preview_managed(request, path, change, capture):
    kind = change["kind"]
    operation = ACTIONS[kind]
    delete = kind in DELETIONS
    fields = {"kind", "rule_id"} if delete else {"kind", "rule_id", "days", "start_time", "end_time"}
    if set(change) != fields or type(change.get("rule_id")) is not int or change["rule_id"] < 0:
        raise ValueError("制限ルールIDと操作に必要な項目だけ指定してください。")
    proposed = None if delete else _schedule(change["days"], change["start_time"], change["end_time"])
    data = request(path, auth=True)
    summary = summarize_table(operation, data)
    before = next((r for r in summary["entries"] if r["rule_id"] == change["rule_id"]), None)
    if before is None:
        raise ValueError("指定した制限ルールが見つかりません。")
    if capture is not None:
        capture.update(data)
    after = None if delete else dict(before, schedule=proposed)
    return {"kind": kind, "before": before, "after_proposed": after,
            "table_active": summary["active"], "default_type": summary.get("default_type"),
            "status": "already_configured" if before == after else "preview_only",
            "changes_applied": False, "write_attempted": False, "can_apply": False,
            "write_verified_on_device": False,
            "warnings": ["許可・拒否の範囲が変わる可能性があります。管理画面でルールIDと対象を照合してください。"]}


def managed_payload(change, data):
    kind = change["kind"]
    operation = ACTIONS[kind]
    expected = deepcopy(data)
    rows = expected[TABLES[operation]]
    row = next(r for r in rows if r["id"] == change["rule_id"])
    if kind in DELETIONS:
        rows.remove(row)
        return "DELETE", {}, expected
    if not isinstance(row.get("name"), str) or not row["name"]:
        raise ValueError("ルール名が不明です。")
    if operation == "managed_devices_get":
        if (row["type"] == data["type"] or not isinstance(row.get("services"), list)
                or not isinstance(row.get("macAddress"), str)
                or not re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", row["macAddress"])):
            raise ValueError("端末制限の対象またはモードを確認できません。")
    if operation == "managed_sites_get":
        inferred = "site" if "http://" in row["name"] or "https://" in row["name"] else "keyword"
        if row["type"] != inferred:
            raise ValueError("サイト制限の種別が管理画面と一致しません。")
    fields = {"active", "name", "schedule"} | {
        "managed_devices_get": {"type", "macAddress", "services"},
        "managed_sites_get": {"type"},
        "managed_services_get": {"protocol", "startPort", "endPort"},
    }[operation]
    if (set(row) != fields | {"id"} or set(row["schedule"]) - {"always", "day", "time"}
            or ("time" in row["schedule"] and (not isinstance(row["schedule"]["time"], dict)
                or set(row["schedule"]["time"]) != {"start", "end"}))):
        raise ValueError("未対応のルール項目があるため変更できません。")
    row["schedule"] = _schedule(change["days"], change["start_time"], change["end_time"])
    return "PUT", {field: row[field] for field in fields}, expected


TRUST_ACTIONS = {"trust_managed_site": "managed_sites_get",
                 "trust_managed_service": "managed_services_get"}


def preview_trust(request, path, devices_path, change, capture):
    """Resolve a connected device locally. Never accept a caller-supplied device ID."""
    if (set(change) != {"kind", "lan_ipv4", "active"} or type(change["active"]) is not bool
            or not ip_address({"ipAddress": change["lan_ipv4"]})):
        raise ValueError("接続中の端末のLAN内IPv4と除外の有効状態を指定してください。")
    devices = request(devices_path, auth=True, allow_list=True)
    if not isinstance(devices, list) or any(not isinstance(d, dict) for d in devices):
        raise RuntimeError("接続端末一覧の形式が不明です。")
    matches = [d for d in devices if d.get("connected") is True and d.get("ipAddress") == change["lan_ipv4"]]
    if len(matches) != 1:
        raise ValueError("接続中の端末を1台に特定できません。")
    device_id = matches[0].get("id")
    mac = _mac(matches[0].get("macAddress"))
    if (type(device_id) is not int or device_id < 0 or not mac
            or sum(d.get("id") == device_id for d in devices) != 1
            or sum(_mac(d.get("macAddress")) == mac for d in devices) != 1):
        raise ValueError("端末の識別情報を一意に確認できません。")
    data = request(path, auth=True)
    summarize_table(TRUST_ACTIONS[change["kind"]], data)
    trust = data.get("trust")
    if not isinstance(trust, list) or any(
            not isinstance(t, dict) or type(t.get("deviceId")) is not int
            or type(t.get("active")) is not bool for t in trust):
        raise ValueError("除外端末一覧を確認できません。")
    selected = [t for t in trust if t["deviceId"] == device_id]
    if (len(selected) != 1 or len({t["deviceId"] for t in trust}) != len(trust)
            or ("macAddress" in selected[0] and _mac(selected[0]["macAddress"]) != mac)):
        raise ValueError("除外端末を1件に特定できません。")
    if capture is not None:
        capture.update(table=data, device_id=device_id, mac=mac)
    old = {"lan_ipv4": change["lan_ipv4"], "active": selected[0]["active"]}
    new = dict(old, active=change["active"])
    return {"kind": change["kind"], "before": old, "after_proposed": new, "table_active": data["active"],
            "status": "already_configured" if old == new else "preview_only",
            "changes_applied": False, "write_attempted": False, "can_apply": False,
            "write_verified_on_device": False,
            "warnings": ["除外を有効にすると対象端末はこの分類の制限を受けなくなる可能性があります。"]}
