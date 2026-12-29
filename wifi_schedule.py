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


def _rows(data):
    if (not isinstance(data, dict) or {"error", "failure", "errorCode"}.intersection(data) or data.get("errors")
            or data.get("success", True) is not True or "list" in data
            or type(data.get("active")) is not bool or not isinstance(data.get("rules"), list)
            or not data["rules"]):
        raise ValueError("既存のWi-Fi停止予定で形式を確認できません。")
    rows = {}
    for row in data["rules"]:
        if (not isinstance(row, dict) or set(row) != {"id", "active", "day", "startTime", "endTime"}
                or type(row["id"]) is not int or row["id"] < 0 or row["id"] in rows):
            raise ValueError("Wi-Fi停止予定の形式または番号が不明です。")
        _validate(row)
        rows[row["id"]] = row
    return rows


def describe(data):
    try:
        return {"schedules": list(_rows(data).values())}
    except ValueError:
        return {}


def preview(request, path, change, capture):
    kind = change["kind"]
    key = change.get("rule_id")
    if kind == EDIT and (type(key) is not int or key < 0):
        raise ValueError("編集する停止予定の番号が必要です。")
    supplied = {wire: change[field] for field, wire in WIRE_FIELDS.items() if field in change}
    if kind == ADD:
        _validate(supplied)
    data = request(path, auth=True)
    rows = _rows(data)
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
    if capture is not None:
        capture.update(endpoint=path if kind == ADD else f"{path}/{key}",
                       method="POST" if kind == ADD else "PUT", body=body, read_path=path,
                       original=snapshot(data), schedule_table=data)
    return dict(kind=kind, status="preview_only", write_attempted=False, changes_applied=False,
                can_apply=False, write_verified_on_device=False,
                before={"schedule_enabled": data["active"], "rule_count": len(rows), "rule": rows.get(key)},
                after_proposed=body,
                changed_fields=[field for field, wire in WIRE_FIELDS.items()
                                if kind == ADD or rows[key][wire] != body[wire]],
                warnings=["予定時刻にWi-Fiが切断される可能性があります。機器の日時と有線復旧手段を確認してください。"
                          "停止予定全体の有効状態は変更しません。実機書込未検証です。"])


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
