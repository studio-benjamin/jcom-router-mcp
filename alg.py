"""Application gateways exposed by the 2.1.5 network settings form."""
from copy import deepcopy

SERVICES = ("ftp", "tftp", "sip", "ipsec")


def describe(rows):
    if not isinstance(rows, list) or len(rows) > len(SERVICES):
        raise ValueError("ALG一覧を確認できません。")
    states, ids = {}, set()
    for row in rows:
        if (not isinstance(row, dict) or set(row) != {"id", "displayName", "active", "serviceCode"}
                or type(row["id"]) is not int or row["id"] < 0 or row["id"] in ids
                or not isinstance(row["displayName"], str) or type(row["active"]) is not bool
                or row["serviceCode"] not in SERVICES or row["serviceCode"] in states):
            raise ValueError("ALGに未対応の項目または重複があります。")
        ids.add(row["id"])
        states[row["serviceCode"]] = row["active"]
    return states


def preview(request, path, change, capture):
    service = change.get("service")
    if (set(change) != {"kind", "service", "active"} or service not in SERVICES
            or type(change["active"]) is not bool):
        raise ValueError("ALGのサービスと有効状態を指定してください。")
    original = request(path, auth=True, allow_list=True)
    states = describe(original)
    if service not in states:
        raise ValueError("指定したALGが一覧にありません。")
    active = change["active"]
    expected = deepcopy(original)
    for row in expected:
        if row["serviceCode"] == service:
            row["active"] = active
    if capture is not None:
        capture.update(original=original, expected=expected)
    return {"kind": "set_alg", "service": service, "before": {"active": states[service]},
            "after_proposed": {"active": active}, "changes_applied": False,
            "status": "already_configured" if active == states[service] else "preview_only",
            "can_apply": False, "write_attempted": False, "write_verified_on_device": False,
            "warnings": ["ALG一覧を一括送信します。対象サービスの通信に影響する場合があります。"]}
