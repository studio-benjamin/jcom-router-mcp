"""Wi-Fi deactivation forms observed in the shared UI. No global toggle."""
import re

from state_snapshot import snapshot

READ = "deactivation_get"
ADD = "add_wifi_deactivation"
EDIT = "edit_wifi_deactivation"
WIRE_FIELDS = {"active": "active", "days": "day", "start_time": "startTime", "end_time": "endTime"}
COMMON = tuple(WIRE_FIELDS)
FIELDS = {ADD: COMMON, EDIT: ("rule_id", *COMMON)}
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _validate(row):
    days, start, end = row["day"], row["startTime"], row["endTime"]
    if (type(row["active"]) is not bool or not isinstance(days, list) or not 1 <= len(days) <= 7
            or any(day not in DAYS for day in days) or len(set(days)) != len(days)
            or not all(isinstance(t, str) and re.fullmatch(r"(?:[01][0-9]|2[0-3]):00", t)
                       for t in (start, end)) or start >= end):
        raise ValueError("曜日は重複なく、開始・終了は同日内の毎正時で指定してください。")


def _rows(data, *, allow_empty=False):
    if (not isinstance(data, dict) or {"error", "failure", "errorCode"}.intersection(data) or data.get("errors")
            or data.get("success", True) is not True or "list" in data
            or type(data.get("active")) is not bool or not isinstance(data.get("rules"), list)
            or (not allow_empty and not data["rules"])):
        raise ValueError("既存のWi-Fi停止予定で形式を確認できません。")
    rows = {}
    for row in data["rules"]:
        if (not isinstance(row, dict) or set(row) != {"id", "active", "day", "startTime", "endTime"}
                or type(row["id"]) is not int or row["id"] < 0 or row["id"] in rows):
            raise ValueError("Wi-Fi停止予定の形式または番号が不明です。")
        _validate(row)
        rows[row["id"]] = row
    return rows


def _slots(rows):
    """Count distinct configured hours, independent of router clock and timezone."""
    slots = {day: set() for day in DAYS}
    for row in rows:
        if row["active"]:
            for day in row["day"]:
                slots[day].update(range(int(row["startTime"][:2]), int(row["endTime"][:2])))
    return slots


def _weekly_hours(slots, enabled):
    daily = {day: len(hours) for day, hours in slots.items()}
    total = sum(daily.values())
    return {"configured_by_day": daily, "configured_total": total,
            "scheduled_total": total if enabled else 0}


def _windows(slots, excluded):
    """Coalesce consecutive hours within each day, keeping end times exclusive."""
    windows = []
    for day in DAYS:
        hours = slots[day] - excluded[day]
        for start in sorted(hours):
            if start - 1 in hours:
                continue
            end = start + 1
            while end in hours:
                end += 1
            windows.append(dict(day=day, start_time=f"{start:02d}:00", end_time=f"{end:02d}:00"))
    return windows


def _impact(before, after, enabled):
    old, new = _slots(before), _slots(after)
    return {"before": _weekly_hours(old, enabled), "after": _weekly_hours(new, enabled),
            "scheduled_added": _windows(new, old) if enabled else [],
            "scheduled_removed": _windows(old, new) if enabled else []}


def describe(data):
    try:
        rows = list(_rows(data, allow_empty=True).values())
        return {"schedules": rows, "weekly_hours": _weekly_hours(_slots(rows), data["active"])}
    except ValueError:
        return {}


def lookup(data, rule_id):
    rows = _rows(data, allow_empty=True)
    selected = rows.pop(rule_id, None)
    result = dict(rule_id=rule_id, found=selected is not None, table_active=data["active"])
    if selected is not None:
        unique = _windows(_slots([selected]), _slots(rows.values())) if data["active"] else []
        result.update(active=selected["active"], schedule=selected, exclusive_windows=unique)
    return result


def deletion_impact(data, rule_id):
    """Require the same identifiable schedule shape for deletion and editing."""
    rows = _rows(data)
    if rule_id not in rows:
        raise ValueError("指定された停止予定がありません。")
    before = list(rows.values())
    selected = rows.pop(rule_id)
    return selected, _impact(before, rows.values(), data["active"])


def preview(request, path, change, capture):
    kind = change["kind"]
    key = change.get("rule_id")
    if kind == EDIT and (type(key) is not int or key < 0):
        raise ValueError("編集する停止予定の番号が必要です。")
    supplied = {wire: change[field] for field, wire in WIRE_FIELDS.items() if field in change}
    if kind == ADD:
        _validate(supplied)
    data = request(path, auth=True)
    rows = _rows(data, allow_empty=kind == ADD)
    if kind == EDIT and key not in rows:
        raise ValueError("指定された停止予定がありません。")
    # The endpoint accepts a complete PUT. Never fill missing fields with defaults.
    body = supplied
    if kind == EDIT:
        body = {wire: rows[key][wire] for wire in WIRE_FIELDS.values()}
        body.update(supplied)
        _validate(body)
    if kind == ADD and "maxRules" in data:
        if type(data["maxRules"]) is not int or len(rows) >= data["maxRules"]:
            raise ValueError("停止予定の空き枠を確認できません。")
    for i, row in rows.items():
        if (i != key and set(body["day"]).intersection(row["day"])
                and body["startTime"] < row["endTime"] and row["startTime"] < body["endTime"]):
            raise ValueError("ほかの停止予定と曜日・時間帯が重複しています。")
    if kind == EDIT and rows[key] == dict(body, id=key):
        raise ValueError("停止予定に変更がありません。")
    first = kind == ADD and not rows
    if capture is not None and not first:
        capture.update(endpoint=path if kind == ADD else f"{path}/{key}",
                       method="POST" if kind == ADD else "PUT", body=body, read_path=path,
                       original=snapshot(data), schedule_table=data)
    proposed = [row for i, row in rows.items() if i != key] + [body]
    result = dict(kind=kind, status="preview_only", write_attempted=False, changes_applied=False,
                  weekly_hours=_impact(rows.values(), proposed, data["active"]),
                  can_apply=False, write_verified_on_device=False,
                  before={"schedule_enabled": data["active"], "rule_count": len(rows), "rule": rows.get(key)},
                  after_proposed=body,
                  changed_fields=[field for field, wire in WIRE_FIELDS.items()
                                  if kind == ADD or rows[key][wire] != body[wire]],
                  warnings=["予定時刻にWi-Fiが切断される可能性があります。機器の日時と有線復旧手段を確認してください。"
                            "停止予定全体の有効状態は変更しません。実機書込未検証です。"])
    if first:
        result.update(status="review", blocked_by="no_existing_schedule_to_compare")
        result["warnings"].append("初回の予定は比較専用です。既存の行と形式を照合できないため送信しません。")
    return result


def execute(request, plan, result, original):
    result.update(status="write_outcome_uncertain", changes_applied=None, write_attempted=True,
                  write_response_received=False, settings_match=None)
    accepted = False
    try:
        reply = request(plan.path, plan.body, auth=True, method=plan.method)
        result["write_response_received"] = True
        accepted = (isinstance(reply, dict) and not {"error", "errorCode", "failure"}.intersection(reply)
                    and not reply.get("errors") and reply.get("success", True) is True)
    except RuntimeError:
        pass
    try:
        current = request(plan.read_path, auth=True)
        rows = _rows(current)
        old = _rows(original)
        if result["kind"] == ADD:
            new = rows.keys() - old.keys()
            if len(new) != 1:
                raise ValueError
            key = next(iter(new))
            expected = dict(current, rules=[row for row in current["rules"] if row["id"] != key])
            match = snapshot(expected) == plan.original and rows[key] == dict(plan.body, id=key)
        else:
            key = result["before"]["rule"]["id"]
            expected = dict(original, rules=[dict(plan.body, id=i) if i == key else row for i, row in old.items()])
            match = snapshot(expected) == snapshot(current)
        result["settings_match"] = match
        if match and accepted:
            result.update(status="applied_readback_verified", changes_applied=True, rule_id=key)
    except (RuntimeError, ValueError, RecursionError):
        pass
    if result["changes_applied"] is None:
        result["warnings"].append("結果不明です。再送せず管理画面で停止予定を確認してください。")
    return result
