"""HGJ310V4 2.1.5 individual trigger rules. No global enable or arbitrary routes."""
from copy import deepcopy
import re

from audit import ports
from state_snapshot import snapshot

READ = "porttriggering_list"
PROTOCOLS = ("TCP", "UDP", "TCP/UDP")
RANGES = {"trigger": "triggered", "forward": "forwarded"}
FIELDS = tuple(prefix + "_" + suffix for prefix in RANGES for suffix in ("start", "end", "protocol"))
OPERATIONS = {
    "add_port_trigger": ("rule_name", *FIELDS),
    "rename_port_trigger": ("rule_id", "rule_name"),
    "edit_port_trigger": ("rule_id", *FIELDS),
    "set_port_trigger": ("rule_id", "active"),
    "delete_port_trigger": ("rule_id",),
}


def _port(value):
    if isinstance(value, str) and re.fullmatch("[1-9][0-9]{0,4}", value):
        value = int(value)
    if type(value) is not int or not 1 <= value <= 65535:
        raise ValueError("ポートは1〜65535の整数で指定してください。")
    return value


def _range(raw):
    if not isinstance(raw, dict) or set(raw) != {"startRange", "endRange", "protocol"}:
        raise ValueError("ポートトリガーの範囲形式が不明です。")
    start, end = _port(raw["startRange"]), _port(raw["endRange"])
    protocol = raw["protocol"]
    if start > end or not isinstance(protocol, str) or protocol.upper() not in PROTOCOLS:
        raise ValueError("ポート範囲またはプロトコルが不正です。")
    return {"start": start, "end": end, "protocol": protocol.upper()}


def _public(row):
    return {"active": row["active"], **{p: _range(row[k]) for p, k in RANGES.items()}}


def _valid(data):
    return (isinstance(data, dict) and data.get("success", True) is True
            and not {"error", "errors", "errorCode", "failure"}.intersection(data))


def describe(data):
    if not _valid(data) or not isinstance(data.get("rules"), list):
        raise ValueError("ポートトリガー一覧を取得できません。")
    if "active" in data and type(data["active"]) is not bool:
        raise ValueError("ポートトリガー全体の状態が不明です。")
    seen, entries = set(), []
    for row in data["rules"]:
        if (not _valid(row) or type(row.get("id")) is not int or row["id"] < 0
                or row["id"] in seen or type(row.get("active")) is not bool
                or not isinstance(row.get("description"), str)):
            raise ValueError("ルールの識別情報や形式を確認できません。")
        seen.add(row["id"])
        entries.append(dict(_public(row), rule_id=row["id"]))
    return {"active": data.get("active"), "entries": entries}


def overlaps(a, b):
    return (a["start"] <= b["end"] and b["start"] <= a["end"]
            and bool(set(a["protocol"].split("/")) & set(b["protocol"].split("/"))))


def port_matches(data, port, protocol):
    """Match both directions in the validated table, including disabled entries."""
    table = describe(data)
    query = {"start": port, "end": port, "protocol": protocol}
    matches = []
    for row in table["entries"]:
        directions = [key for key in RANGES if overlaps(row[key], query)]
        if directions:
            matches.append(dict(row, matched_ranges=directions))
    return {"active": table["active"], "matches": matches}


def check_external(request, catalog, forwarded):
    static = request(catalog["portforwarding_list"]["path"], auth=True)
    mappings = request(catalog["upnp_portmapping_get"]["path"], auth=True, allow_list=True)
    if not _valid(static):
        raise ValueError("常設転送を確認できません。")
    for rows in (static.get("rules"), mappings):
        if not isinstance(rows, list):
            raise ValueError("既存転送の一覧を確認できません。")
        for row in rows:
            ext = ports(row.get("externalPort")) if _valid(row) else None
            if ext is None:
                raise ValueError("未対応の転送形式があり競合を除外できません。")
            proto = str(row.get("protocol")).upper()
            other = {"start": ext[0], "end": ext[1], "protocol": proto if proto in PROTOCOLS else "TCP/UDP"}
            if overlaps(forwarded, other):
                raise ValueError("開放範囲が常設またはUPnP転送と重複しています。")
    return static, mappings


def external_state(request, catalog, forwarded):
    return [snapshot(check_external(request, catalog, forwarded))]


def _apply_ranges(row, change):
    """Keep the original wire representation of every omitted field."""
    for prefix, key in RANGES.items():
        values = row.setdefault(key, {})
        for suffix, wire in (("start", "startRange"), ("end", "endRange"), ("protocol", "protocol")):
            field = prefix + "_" + suffix
            if field not in change:
                continue
            value = change[field]
            if suffix == "protocol":
                if value not in PROTOCOLS:
                    raise ValueError("プロトコルを確認してください。")
                values[wire] = value.lower()
            else:
                if type(value) is not int:
                    raise ValueError("ポート番号は整数で指定してください。")
                values[wire] = _port(value)
        _range(values)


def preview_trigger(request, catalog, change, capture):
    kind = change["kind"]
    fields = set(change) - {"kind"}
    if kind == "edit_port_trigger":
        valid = {"rule_id"} < fields <= set(OPERATIONS[kind])
    else:
        valid = fields == set(OPERATIONS[kind])
    if (not valid or ("rule_id" in change and (type(change["rule_id"]) is not int or change["rule_id"] < 0))
            or ("active" in change and type(change["active"]) is not bool)):
        raise ValueError("操作に必要な引数を指定してください。")
    identity = []
    path = catalog[READ]["path"]
    table = request(path, auth=True)
    info = describe(table)
    expected = deepcopy(table)
    rows = expected["rules"]
    before = None
    if kind in ("add_port_trigger", "rename_port_trigger"):
        label = change["rule_name"]
        if not isinstance(label, str) or not re.fullmatch("[A-Za-z0-9_-]{1,16}", label):
            raise ValueError("ルール名は半角英数字・下線・ハイフンの1〜16文字です。")
        if any(r["description"].casefold() == label.casefold() and r["id"] != change.get("rule_id")
               for r in rows):
            raise ValueError("同一のルール名があります。")
    if kind == "add_port_trigger":
        if type(table.get("maxRules")) is not int or len(rows) >= table["maxRules"]:
            raise ValueError("上限不明または登録枠がありません。")
        method, endpoint = "POST", path
        body = dict(active=True, description=label)
        _apply_ranges(body, change)
    else:
        row = next((r for r in rows if r["id"] == change["rule_id"]), None)
        if row is None:
            raise ValueError("指定したルールがありません。")
        before = _public(row)
        endpoint = f"{path}/{row['id']}"
        if kind == "delete_port_trigger":
            method, body = "DELETE", {}
            rows.remove(row)
        else:
            if set(row) != {"id", "description", "active", "triggered", "forwarded"}:
                raise ValueError("未対応のルール項目があるため編集できません。")
            if kind == "rename_port_trigger":
                before["name_matches"] = row["description"] == label
                row["description"] = label
            if kind == "edit_port_trigger":
                _apply_ranges(row, change)
            if kind == "set_port_trigger":
                row["active"] = change["active"]
            method, body = "PUT", deepcopy(row)
            if kind == "set_port_trigger":
                # The UI reconstructs toggle requests from displayed port strings.
                for key in RANGES.values():
                    body[key]["protocol"] = body[key]["protocol"].lower()
                    for field in ("startRange", "endRange"):
                        body[key][field] = str(body[key][field])
    after = _public(body) if body else None
    if kind == "rename_port_trigger":
        after["name_matches"] = True
    elif after and before != after and (kind != "set_port_trigger" or after["active"]):
        if after["active"] and info["active"] is not True:
            raise ValueError("ポートトリガー全体が有効と確認できません。")
        for item in info["entries"]:
            if item["rule_id"] != change.get("rule_id") and any(overlaps(item[p], after[p]) for p in RANGES):
                raise ValueError("既存のトリガーまたは開放範囲と重複しています。")
        identity = external_state(request, catalog, after["forward"])
    if capture is not None:
        capture.update(endpoint=endpoint, method=method, body=body, original=table, expected=expected, identity=identity)
    details = {}
    if kind == "edit_port_trigger":
        details["changed_fields"] = [p + "_" + k for p in RANGES for k in before[p]
                                     if before[p][k] != after[p][k]]
    return {"kind": kind, **details, "rule_id": change.get("rule_id"), "before": before, "after_proposed": after,
            "status": "already_configured" if before == after else "preview_only",
            "table_active": info["active"], "changes_applied": False, "write_attempted": False,
            "can_apply": False, "write_verified_on_device": False,
            "warnings": ["トリガー通信により指定範囲の着信を許可する可能性があります。対象範囲を確認してください。"]}
