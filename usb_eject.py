"""One USB removal request using a freshly resolved name, never a caller-provided path."""
from state_snapshot import snapshot

READ = "usb_get"
KIND = "eject_usb"
MAX_ID = 65535


def _valid_id(value):
    return type(value) is int and 0 <= value <= MAX_ID


def _check(data):
    if (not isinstance(data, dict) or "error" in data or data.get("errors")
            or data.get("success", True) is not True):
        raise ValueError("USBの応答を確認できません。")


def _rows(data):
    if isinstance(data, dict):
        _check(data)
        data = data.get("usbs")
    if not isinstance(data, list):
        raise ValueError("USB一覧の形式を確認できません。")
    seen = set()
    for row in data:
        _check(row)
        key = row.get("id")
        if (not _valid_id(key) or key in seen or not isinstance(row.get("name"), str)
                or not row["name"].strip()):
            raise ValueError("USB機器の番号または名前を確認できません。")
        seen.add(key)
    return data


def describe(data):
    rows = _rows(data)
    return {"device_count": len(rows), "usb_ids": [row["id"] for row in rows]}


def preview(request, path, change, capture):
    key = change["usb_id"]
    if not _valid_id(key):
        raise ValueError("USB一覧の機器番号を指定してください。")
    data = request(path, auth=True, allow_list=True)
    rows = _rows(data)
    selected = next((row for row in rows if row["id"] == key), None)
    if selected is None:
        raise ValueError("指定したUSB機器が一覧にありません。")
    if any(selected.get(field, False) is not False for field in ("busy", "inUse", "removing")):
        raise ValueError("使用中または処理中のUSB機器は取り外せません。")
    remaining = [row for row in rows if row["id"] != key]
    if capture is not None:
        expected = dict(data, usbs=remaining) if isinstance(data, dict) else remaining
        capture.update(endpoint=path + "/remove", read_path=path, original=snapshot(data),
                       expected=snapshot(expected), usb_payload={"usbs": [{"id": key, "name": selected["name"]}]})
    return dict(kind=KIND, status="preview_only", write_attempted=False, changes_applied=False,
                can_apply=False, write_verified_on_device=False, before={"device_count": len(rows)},
                after_proposed={"eject_usb_id": key, "device_count": len(remaining)},
                warnings=["共有やバックアップが中断し、書き込み中のデータが失われる可能性があります。"
                          "管理画面で番号を照合し、全端末で使用を終了してください。機種対応は未確認です。"])


def execute(request, plan, result, payload):
    result.update(status="write_outcome_uncertain", write_attempted=True, changes_applied=None,
                  write_response_received=False, list_matches=None, safe_to_unplug_verified=False)
    accepted = False
    try:
        reply = request(plan.path, payload, auth=True, method="POST")
        result["write_response_received"] = True
        _check(reply)
        accepted = True
    except (RuntimeError, ValueError):
        pass
    try:
        data = request(plan.read_path, auth=True, allow_list=True)
        _rows(data)
        result["list_matches"] = snapshot(data) == plan.expected
    except (RuntimeError, ValueError, RecursionError):
        pass
    if accepted and result["list_matches"]:
        result.update(status="usb_removal_observed", changes_applied=True)
    result["warnings"].append("一覧からの消失だけでは安全に抜けるか判断できません。再送せず管理画面で確認してください。")
    return result
