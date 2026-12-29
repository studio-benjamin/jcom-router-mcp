"""HGJ310V4 managed-rule projections and single-row change contracts."""
from copy import deepcopy
import re

from state_snapshot import snapshot
from audit import ip_address, _valid_object
from connected_devices import resolve
from change_contract import _mac, _same, response_ok

ALL_DAYS = ("sun", "tue", "wed", "thu", "fri", "sat", "mon")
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
    if (not _valid_object(row) or type(row.get("id")) is not int or row["id"] < 0
            or type(row.get("active")) is not bool or not _valid_object(row.get("schedule"))):
        raise ValueError("制限ルールの形式が不明です。")
    schedule = row["schedule"]
    if schedule.get("always") is True:
        public = {"always": True}
    elif schedule.get("always") is False and _valid_object(schedule.get("time")):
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
    if not _valid_object(data) or not isinstance(data.get(key), list) or type(data.get("active")) is not bool:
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


def _individual_mac(row):
    mac = _mac(row.get("macAddress"))
    if not mac or mac == "00:00:00:00:00:00" or int(mac[:2], 16) & 1:
        raise ValueError("端末のMACアドレスを確認できません。")
    return mac


def target_summary(operation, data, devices, ip):
    """Show configured exceptions only. No clock, enforcement or reachability inference."""
    if not _valid_object(data) or operation not in TABLES:
        raise ValueError("制限一覧を照合できません。")
    device = _resolve_device(devices, ip)
    mac = _individual_mac(device)
    result = {"feature_active": data.get("active")}
    if type(result["feature_active"]) is not bool:
        raise ValueError("制限の有効状態が不明です。")
    if operation == "managed_devices_get":
        summary = summarize_table(operation, data)
        matches = []
        for row, entry in zip(data["devices"], summary["entries"]):
            matched = _individual_mac(row) == mac
            if "deviceId" in row and (type(row["deviceId"]) is not int
                                      or (row["deviceId"] == device["id"]) != matched):
                raise ValueError("例外の識別情報が一致しません。")
            if matched:
                matches.append(entry)
        if len(matches) > 1:
            raise ValueError("対象の例外が重複しています。")
        return dict(result, default_type=summary["default_type"], matching_rows=len(matches),
                    exceptions=matches)

    active = _trust_state(data, device["id"], mac)
    return dict(result, matching_rows=int(active is not None), trust_active=active)


def _trust_rows(trust):
    if not isinstance(trust, list):
        raise ValueError("除外端末一覧がありません。")
    ids, macs = set(), set()
    for row in trust:
        if (not response_ok(row) or type(row.get("deviceId")) is not int or row["deviceId"] < 0
                or row["deviceId"] in ids or type(row.get("active")) is not bool):
            raise ValueError("除外端末一覧を確認できません。")
        ids.add(row["deviceId"])
        if "macAddress" in row:
            mac = _individual_mac(row)
            if mac in macs:
                raise ValueError("除外端末の識別情報が重複しています。")
            macs.add(mac)
    return trust


def trust_summary(data):
    """Count configured exclusions without leaking device IDs or implying enforcement."""
    try:
        rows = _trust_rows(data.get("trust")) if response_ok(data) else None
    except ValueError:
        return None
    if rows is None:
        return None
    enabled = sum(row["active"] for row in rows)
    return {"total": len(rows), "enabled": enabled, "disabled": len(rows) - enabled}


def _trust_state(data, device_id, mac):
    if not response_ok(data):
        raise ValueError("除外端末一覧を確認できません。")
    active = None
    for row in _trust_rows(data.get("trust")):
        matched = row["deviceId"] == device_id
        if "macAddress" in row and (_individual_mac(row) == mac) != matched:
            raise ValueError("除外端末の識別情報が一致しません。")
        if matched:
            active = row["active"]
    return active


def _merged_schedule(change, current):
    if change.get("always") is True:
        return {"always": True}
    if current["always"] and not {"days", "start_time", "end_time"} <= change.keys():
        raise ValueError("常時適用からの変更には曜日と開始・終了時刻が必要です。")
    times = current.get("time", {}) if not current["always"] else {}
    return _schedule(change.get("days", current.get("day")),
                     change.get("start_time", times.get("start")),
                     change.get("end_time", times.get("end")))


def preview_managed(request, path, change, capture):
    kind = change["kind"]
    operation = ACTIONS[kind]
    delete = kind in DELETIONS
    edits = change.keys() - {"kind", "rule_id"}
    timed = not delete and change.get("always") is not True
    if (type(change.get("rule_id")) is not int or change["rule_id"] < 0
            or (delete and edits)
            or (not delete and not timed and edits != {"always"})
            or (timed and not (edits and edits <= {"days", "start_time", "end_time"}))):
        raise ValueError("制限ルールIDと操作に必要な項目だけ指定してください。")
    if timed:
        # Validate supplied fields before reading. Check the actual pair again after merging.
        _schedule(change.get("days", ["mon"]), change.get("start_time", "00:00"),
                  change.get("end_time", "24:00"))
    data = request(path, auth=True)
    summary = summarize_table(operation, data)
    before = next((r for r in summary["entries"] if r["rule_id"] == change["rule_id"]), None)
    if before is None:
        raise ValueError("指定した制限ルールが見つかりません。")
    if capture is not None:
        capture.update(data)
    after = None if delete else dict(before, schedule=_merged_schedule(change, before["schedule"]))
    return {"kind": kind, "before": before, "after_proposed": after,
            "table_active": summary["active"], "default_type": summary.get("default_type"),
            "status": "already_configured" if before == after else "preview_only",
            "changes_applied": False, "write_attempted": False, "can_apply": False,
            "write_verified_on_device": False,
            "warnings": ["許可・拒否の範囲が変わる可能性があります。管理画面でルールIDと対象を照合してください。"]}


def _checked_fields(operation, row, data):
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
    return fields


def managed_payload(change, data):
    kind = change["kind"]
    operation = ACTIONS[kind]
    expected = deepcopy(data)
    rows = expected[TABLES[operation]]
    row = next(r for r in rows if r["id"] == change["rule_id"])
    if kind in DELETIONS:
        rows.remove(row)
        return "DELETE", {}, expected
    fields = _checked_fields(operation, row, data)
    if change.get("always") is True:
        row["schedule"].update(always=True, day=list(ALL_DAYS))
    else:
        proposed = _merged_schedule(change, row["schedule"])
        if "days" not in change:
            proposed["day"] = row["schedule"]["day"]
        row["schedule"] = proposed
    return "PUT", {field: row[field] for field in fields}, expected


TRUST_ACTIONS = {"trust_managed_site": "managed_sites_get",
                 "trust_managed_service": "managed_services_get"}


def preview_trust(request, path, devices_path, change, capture):
    """Resolve a connected device locally. Never accept a caller-supplied device ID."""
    if (set(change) != {"kind", "lan_ipv4", "active"} or type(change["active"]) is not bool
            or not ip_address({"ipAddress": change["lan_ipv4"]})):
        raise ValueError("接続中の端末のLAN内IPv4と除外の有効状態を指定してください。")
    device_id, mac = trust_identity(request, devices_path, change["lan_ipv4"])
    data = request(path, auth=True)
    summarize_table(TRUST_ACTIONS[change["kind"]], data)
    active = _trust_state(data, device_id, mac)
    if active is None:
        raise ValueError("除外端末を1件に特定できません。")
    if capture is not None:
        capture.update(table=data, device_id=device_id, mac=mac)
    old = {"lan_ipv4": change["lan_ipv4"], "active": active}
    new = dict(old, active=change["active"])
    return {"kind": change["kind"], "before": old, "after_proposed": new, "table_active": data["active"],
            "status": "already_configured" if old == new else "preview_only",
            "changes_applied": False, "write_attempted": False, "can_apply": False,
            "write_verified_on_device": False,
            "warnings": ["除外を有効にすると対象端末はこの分類の制限を受けなくなる可能性があります。"]}


def trust_identity(request, devices_path, ip):
    device = _connected_device(request, devices_path, ip)
    return [device["id"], _individual_mac(device)]


def _connected_device(request, devices_path, ip):
    return _resolve_device(request(devices_path, auth=True, allow_list=True), ip)


def _resolve_device(devices, ip):
    if (not isinstance(devices, list) or not all(response_ok(d) for d in devices)
            or sum(d.get("ipAddress") == ip for d in devices) != 1):
        raise ValueError("接続中の端末を一意に照合できません。")
    return resolve(devices, ip)


CREATIONS = {"add_managed_site": "managed_sites_get",
             "add_managed_service": "managed_services_get",
             "add_managed_device": "managed_devices_get"}
ADD_FIELDS = {"add_managed_site": ("site_type", "rule_name"),
              "add_managed_service": ("rule_name", "protocol", "start_port", "end_port"),
              "add_managed_device": ("lan_ipv4", "effect")}


def _new_rule(change):
    kind = change["kind"]
    always = change.get("always") is True
    fields = {"kind", *ADD_FIELDS[kind]} | ({"always"} if always else {"days", "start_time", "end_time"})
    if set(change) != fields:
        raise ValueError("新規ルールに必要な項目だけ指定してください。")
    # Preserve the disabled time fields populated by the UI for a new always-on rule.
    schedule = ({"always": True, "day": list(ALL_DAYS),
                 "time": {"start": "00:00", "end": "23:00"}}
                if always else _schedule(change["days"], change["start_time"], change["end_time"]))
    return {"active": True, "schedule": schedule, **_target(change, kind)}


def _target(change, kind):
    if kind == "add_managed_device":
        if change["effect"] not in ("allow", "block") or not ip_address({"ipAddress": change["lan_ipv4"]}):
            raise ValueError("端末のLAN内IPv4と許可・拒否を明示してください。")
        return dict(type=change["effect"], services=[])
    name = change["rule_name"]
    if not isinstance(name, str):
        raise ValueError("ルール名を指定してください。")
    if kind == "add_managed_site":
        if change["site_type"] == "site":
            if not re.fullmatch(r"https?://(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,63}/?", name) or len(name) > 253:
                raise ValueError("サイトはhttpまたはhttpsのホスト名だけを指定してください。")
        elif change["site_type"] != "keyword" or not re.fullmatch(r"[\w.-]{1,64}", name):
            raise ValueError("キーワードは文字・数字・下線・ドット・ハイフンの1〜64文字です。")
        return dict(name=name, type=change["site_type"])
    protocol = change["protocol"]
    start, end = change["start_port"], change["end_port"]
    if (not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", name) or protocol not in ("TCP", "UDP", "TCP/UDP")
            or type(start) is not int or type(end) is not int or not 1 <= start <= end <= 65535):
        raise ValueError("サービス名・プロトコル・ポート範囲を確認してください。")
    return dict(name=name, protocol=protocol.lower(), startPort=start, endPort=end)


def validate_lookup(screen, options):
    if screen == "MANAGED_SITES" and set(options) == {"site_type", "rule_name"}:
        _target(options, "add_managed_site")
        return
    if screen == "MANAGED_SERVICES":
        if set(options) == {"rule_name"} and isinstance(options["rule_name"], str) and re.fullmatch(
                r"[A-Za-z0-9_-]{1,32}", options["rule_name"]):
            return
        if (set(options) == {"port", "protocol"} and type(options["port"]) is int
                and 1 <= options["port"] <= 65535 and options["protocol"] in ("TCP", "UDP")):
            return
    raise ValueError("サイトの種別と名前、サービス名、またはポートと通信方式を指定してください。")


def lookup(operation, data, options):
    """Return only matching redacted rules, including disabled and overlapping entries."""
    summary = summarize_table(operation, data)
    if not response_ok(data) or not all(response_ok(row) for row in data["rules"]):
        raise ValueError("制限一覧の応答が不明です。")
    matches = []
    for row, entry in zip(data["rules"], summary["entries"]):
        if "rule_name" in options:
            name = row.get("name")
            if not isinstance(name, str) or not name.strip():
                raise ValueError("ルール名を照合できません。")
            if entry.get("type") != options.get("site_type"):
                continue
            saved, query = name.casefold(), options["rule_name"].casefold()
            if entry.get("type") == "site":
                saved, query = saved.removesuffix("/"), query.removesuffix("/")
            if saved != query:
                continue
        elif (options["protocol"] not in entry["protocol"].split("/")
              or not entry["start_port"] <= options["port"] <= entry["end_port"]):
            continue
        matches.append(entry)
    return {"feature_active": summary["active"], "matching_rows": len(matches), "entries": matches}


def _conflicts(operation, row, body):
    if operation == "managed_devices_get":
        return not _mac(row.get("macAddress")) or _mac(row["macAddress"]) == _mac(body["macAddress"])
    name = row.get("name")
    if not isinstance(name, str) or not name or name.casefold().rstrip("/") == body["name"].casefold().rstrip("/"):
        return True
    if operation == "managed_services_get":
        protocols = set(row["protocol"].lower().split("/")) & set(body["protocol"].split("/"))
        return bool(protocols) and row["startPort"] <= body["endPort"] and body["startPort"] <= row["endPort"]
    return False


def preview_add(request, path, devices_path, change, capture):
    kind = change["kind"]
    operation = CREATIONS[kind]
    body = _new_rule(change)
    table = request(path, auth=True)
    summary = summarize_table(operation, table)
    rows = table[TABLES[operation]]
    limit = table.get("maxRules")
    if not summary["active"] or type(limit) is not int or len(rows) >= limit:
        raise ValueError("制限が無効、登録上限が不明、または空きがありません。")
    identity = []
    if kind == "add_managed_device":
        if summary["default_type"] == body["type"]:
            raise ValueError("指定した許可・拒否は全体モードの例外になりません。モードは変更しません。")
        device = _connected_device(request, devices_path, change["lan_ipv4"])
        if not isinstance(device.get("name"), str) or not device["name"]:
            raise ValueError("接続端末名を確認できません。")
        body.update(name=device["name"], macAddress=device["macAddress"])
        identity = [device["id"], device["macAddress"]]
    if any(_conflicts(operation, row, body) for row in rows):
        raise ValueError("既存ルールに重複・競合があるか、重複を判定できません。")
    if capture is not None:
        capture.update(table=table, body=body, identity=identity)
    after = {k: v for k, v in change.items() if k in ADD_FIELDS[kind] and k != "rule_name"}
    after.update(active=True, schedule={"always": True} if body["schedule"]["always"] else deepcopy(body["schedule"]))
    return {"kind": kind, "before": {"count": len(rows), "default_type": summary.get("default_type")},
            "after_proposed": after, "status": "preview_only", "changes_applied": False,
            "write_attempted": False, "can_apply": False, "write_verified_on_device": False,
            "warnings": ["指定時間帯の通信許可・制限が変わります。入力した対象と適用範囲を確認してください。"]}


def verify_add(original, actual, key, body):
    """Allow a server-assigned ID only. Preserve all prior rows and table metadata."""
    if not isinstance(actual, dict) or not isinstance(actual.get(key), list):
        return False
    previous = {row["id"]: row for row in original[key]}
    if len(actual[key]) != len(previous) + 1 or not _same(dict(original, **{key: []}), dict(actual, **{key: []})):
        return False
    added = []
    seen = set()
    for row in actual[key]:
        if not isinstance(row, dict) or type(row.get("id")) is not int or row["id"] < 0 or row["id"] in seen:
            return False
        seen.add(row["id"])
        if row["id"] in previous:
            if not _same(previous[row["id"]], row):
                return False
        else:
            added.append({k: v for k, v in row.items() if k != "id"})
    return len(added) == 1 and _same(added[0], body)


ACTIVE_MODES = {"allow_all_managed_devices": "allow", "block_all_managed_devices": "block"}
DEVICE_READ = "managed_devices_get"


def mode_change_impact(table, summary):
    """Describe the opposite default without scheduling any exception cleanup."""
    target = "block" if summary["default_type"] == "allow" else "allow"
    rows = summary["entries"]
    impact = {
        "target_default": target,
        "affected_rule_ids": {effect: [r["rule_id"] for r in rows if r["type"] == effect]
                              for effect in ("allow", "block")},
        "enabled_exception_count": sum(r["active"] for r in rows),
        "scheduled_exception_count": sum(not r["schedule"]["always"] for r in rows),
        "default_block_if_switched": target == "block",
        "preview_change": None,
    }
    if rows:
        return dict(impact, blocked_by="existing_exceptions")
    if (set(table) - {"active", "type", "devices", "maxRules"}
            or type(table.get("maxRules", 0)) is not int or table.get("maxRules", 0) < 0):
        return dict(impact, blocked_by="unknown_table_format")
    if summary["active"]:
        kind = next(name for name, effect in ACTIVE_MODES.items() if effect == target)
        impact["preview_change"] = {"kind": kind}
    else:
        impact["preview_change"] = {"kind": "change_managed_device_mode", "effect": target}
    return impact


def preview_active_mode(request, path, kind, capture):
    current = request(path, auth=True)
    before = summarize_table(DEVICE_READ, current)
    if (not current["active"] or current["devices"]
            or set(current) - {"active", "type", "devices", "maxRules"}
            or ("maxRules" in current and (type(current["maxRules"]) is not int or current["maxRules"] < 0))):
        raise ValueError("端末制限が有効で例外が0件の場合だけ変更できます。")
    target = ACTIVE_MODES[kind]
    expected = dict(current, type=target)
    # The UI follows its PUT with one DELETE per remaining exception. Never
    # perform that cleanup, including when a new exception appears after PUT.
    if capture is not None:
        capture.update(endpoint=path, method="PUT", read_path=path,
                       body=dict(active=True, devices=[], type=target),
                       original=snapshot(current), expected=snapshot(expected))
    warning = ("操作端末を含む全端末の通信が遮断される可能性があります。現地で復旧できる場合に限ります。"
               if target == "block" else "端末制限による全端末の既定の拒否を解除します。")
    return dict(kind=kind, before=before, after_proposed=summarize_table(DEVICE_READ, expected),
                status="already_configured" if current == expected else "preview_only",
                write_attempted=False, changes_applied=False, can_apply=False, write_verified_on_device=False,
                warnings=[warning, "端末制限は有効のままです。例外の削除要求は送りません。"])


def execute_active_mode(request, plan, result):
    result.update(status="write_outcome_uncertain", write_attempted=True, changes_applied=None,
                  write_response_received=False, settings_match=None)
    accepted = False
    try:
        reply = request(plan.path, plan.body, auth=True, method="PUT")
        result["write_response_received"] = True
        accepted = (isinstance(reply, dict) and "error" not in reply and not reply.get("errors")
                    and reply.get("success", True) is True)
    except RuntimeError:
        pass
    try:
        result["settings_match"] = snapshot(request(plan.read_path, auth=True)) == plan.expected
    except (RuntimeError, ValueError, RecursionError):
        pass
    if accepted and result["settings_match"]:
        result.update(status="applied_readback_verified", changes_applied=True)
    else:
        result["warnings"].append("結果不明です。再送せず管理画面で端末制限を確認してください。")
    return result


TABLE_READS = {"set_managed_sites_active": "managed_sites_get",
               "set_managed_services_active": "managed_services_get",
               "set_managed_devices_active": "managed_devices_get",
               "change_managed_device_mode": "managed_devices_get"}
TABLE_FIELDS = {kind: ("active",) for kind in TABLE_READS}
TABLE_FIELDS["set_managed_devices_active"] = ("active", "effect")
TABLE_FIELDS["change_managed_device_mode"] = ("effect",)


def preview_table(request, path, change, capture):
    kind = change["kind"]
    operation = TABLE_READS[kind]
    if (set(change) != {"kind", *TABLE_FIELDS[kind]}
            or ("active" in change and type(change["active"]) is not bool)
            or ("effect" in change and change["effect"] not in ("allow", "block"))):
        raise ValueError("制限全体の有効状態と端末モードを確認してください。")
    table = request(path, auth=True)
    before = summarize_table(operation, table)
    key = TABLES[operation]
    allowed = {"active", "maxRules", key, "type" if key == "devices" else "trust"}
    if (set(table) - allowed or ("maxRules" in table and
            (type(table["maxRules"]) is not int or len(table[key]) > table["maxRules"]))):
        raise ValueError("未対応の制限一覧です。")
    for row in table[key]:
        _checked_fields(operation, row, table)
    trust = _trust_rows(table.get("trust", []))
    expected = deepcopy(table)
    warnings = ["制限全体の変更で通信が遮断されたり、制限が解除されたりする可能性があります。"]
    if kind == "change_managed_device_mode":
        # The UI follows a mode PUT with individual DELETEs. Never batch destructive requests.
        if table["devices"] or table["active"]:
            raise ValueError("端末制限が無効で例外リストが空の場合だけモードを変更できます。")
        expected["type"] = change["effect"]
        body = {"active": False, "devices": [], "type": change["effect"]}
        warnings.append("モード変更後も端末制限は無効のままです。")
    else:
        if key == "devices" and change["effect"] != table["type"]:
            raise ValueError("指定したモードと現在の端末制限モードが異なります。")
        expected["active"] = change["active"]
        body = deepcopy(expected)
        if key == "devices" and change["active"] and table["type"] == "block":
            warnings.append("拒否が既定です。操作中の端末を含め、許可されていない端末は通信できなくなる可能性があります。")
    after = summarize_table(operation, expected)
    if capture is not None:
        capture.update(table=table, body=body, expected=expected)
    return {"kind": kind, "before": before, "after_proposed": after,
            "trusted_device_count": sum(t["active"] for t in trust),
            "status": "already_configured" if before == after else "preview_only",
            "write_attempted": False, "changes_applied": False, "can_apply": False,
            "write_verified_on_device": False, "warnings": warnings}


EDIT_FIELDS = {key.replace("add_", "edit_"): ("rule_id", *fields) for key, fields in ADD_FIELDS.items()}
EDIT_READS = {key.replace("add_", "edit_"): operation for key, operation in CREATIONS.items()}


def preview_edit(request, path, devices_path, change, capture):
    kind = change["kind"]
    service = kind == "edit_managed_service"
    allowed = {"kind", *EDIT_FIELDS[kind]}
    if (type(change.get("rule_id")) is not int or change["rule_id"] < 0
            or (service and not ({"kind", "rule_id"} < change.keys() <= allowed))
            or (not service and set(change) != allowed)):
        raise ValueError("変更するルールIDと新しい対象を確認してください。")
    operation = EDIT_READS[kind]
    if not service:
        target = _target(change, kind.replace("edit_", "add_"))
    table = request(path, auth=True)
    summarize_table(operation, table)
    expected = deepcopy(table)
    rows = expected[TABLES[operation]]
    row = next((r for r in rows if r["id"] == change["rule_id"]), None)
    if row is None:
        raise ValueError("指定した制限ルールが見つかりません。")
    fields = _checked_fields(operation, row, table)
    before = _summary(operation, row)
    if service:
        merged = dict(rule_name=row["name"], protocol=before["protocol"],
                      start_port=before["start_port"], end_port=before["end_port"])
        merged.update(change)
        target = _target(merged, "add_managed_service")
    identity = []
    if kind == "edit_managed_device":
        if target["type"] != row["type"]:
            raise ValueError("現在の例外ルールの許可・拒否と一致しません。")
        device = _connected_device(request, devices_path, change["lan_ipv4"])
        mac, name = device["macAddress"], device.get("name")
        if (not isinstance(name, str) or not name.strip() or int(mac[:2], 16) & 1
                or mac == "00:00:00:00:00:00"):
            raise ValueError("接続端末の識別情報を確認できません。")
        identity = [device["id"], mac]
        target.update(name=name, macAddress=mac, services=row["services"])
    if any(_conflicts(operation, other, target) for other in rows if other is not row):
        raise ValueError("変更先が他のルールと重複するか、重複を判定できません。")
    if kind == "edit_managed_service" and row["protocol"].lower() == target["protocol"]:
        target["protocol"] = row["protocol"]
    if kind == "edit_managed_device" and _mac(row["macAddress"]) == _mac(target["macAddress"]):
        target["macAddress"] = row["macAddress"]
    changed = sorted(k for k, value in target.items() if not _same(row[k], value))
    row.update(target)
    if capture is not None:
        capture.update(body={k: row[k] for k in fields}, table=table, expected=expected, identity=identity)
    return {"kind": kind, "before": before, "after_proposed": _summary(operation, row),
            "changed_fields": changed, "table_active": table["active"],
            "status": "preview_only" if changed else "already_configured",
            "write_attempted": False, "changes_applied": False, "can_apply": False,
            "write_verified_on_device": False,
            "warnings": ["元の対象から新しい対象に制限を移します。通信遮断や制限解除の影響を確認してください。"]}
