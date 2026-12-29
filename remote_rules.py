"""HGJ310V4 remote management allowlist. Never enable WAN administration."""
from ipaddress import ip_address
from audit import response_ok
from state_snapshot import snapshot
from change_contract import _same
from parental import verify_add

READ = "remote_access_allow_list_get"
ADD = "add_remote_allow_rule"
EDIT = "edit_remote_allow_rule"
DELETE = "delete_remote_allow_rule"
RESTRICT = "restrict_remote_access"
FIELDS = {ADD: {"remote_start"}, EDIT: {"rule_id", "remote_start"}, DELETE: {"rule_id"}, RESTRICT: set()}


def source_address(value):
    try:
        if isinstance(value, str) and "%" not in value:
            addr = ip_address(value)
            if not (addr.is_unspecified or addr.is_loopback or addr.is_multicast or addr.is_link_local
                    or addr.is_reserved or getattr(addr, "ipv4_mapped", None)):
                return addr
    except ValueError:
        pass
    raise ValueError("許可する単一IPまたは範囲を確認してください。")


def _interval(row):
    first = source_address(row.get("startIP"))
    last = first if row.get("endIP") == "" else source_address(row.get("endIP"))
    if (type(row.get("ipType")) is not int or row["ipType"] != int(first.version == 6)
            or type(row.get("option")) is not int or row["option"] != int(row["endIP"] != "")
            or first.version != last.version or last < first):
        raise ValueError("許可ルールのIP形式が不明です。")
    return first, last


def _overlap_ids(intervals):
    """Track the farthest inclusive end in each address family without expanding ranges."""
    overlapping = set()
    family = farthest = owner = None
    for version, start, end, key in sorted(intervals):
        if family != version or start > farthest:
            family, farthest, owner = version, end, key
            continue
        overlapping.update((owner, key))
        if end > farthest:
            family, farthest, owner = version, end, key
    return sorted(overlapping)


def describe(table, *, remote_source=None):
    if (not isinstance(table, dict) or set(table) != {"active", "maxRules", "rules"}
            or type(table["active"]) is not bool or type(table["maxRules"]) is not int
            or not isinstance(table["rules"], list) or len(table["rules"]) > table["maxRules"]):
        raise ValueError("リモート管理の許可一覧を確認できません。")
    source = source_address(remote_source) if remote_source is not None else None
    matches = []
    rules, ids, intervals = [], set(), []
    for row in table["rules"]:
        if (not isinstance(row, dict) or set(row) != {"id", "ipType", "option", "startIP", "endIP"}
                or type(row["id"]) is not int or row["id"] < 0 or row["id"] in ids):
            raise ValueError("リモート管理の許可ルールを一意に確認できません。")
        ids.add(row["id"])
        first, last = _interval(row)
        intervals.append((first.version, int(first), int(last), row["id"]))
        if source is not None and source.version == first.version and first <= source <= last:
            matches.append(row["id"])
        rules.append({"rule_id": row["id"], "ip_version": first.version, "range": bool(row["option"])})
    result = {"allow_any": table["active"], "max_rules": table["maxRules"], "rules": rules}
    result.update(remaining_rules=table["maxRules"] - len(rules), overlapping_rule_ids=_overlap_ids(intervals))
    if source is not None:
        result["source_check"] = {"ip_version": source.version, "matching_rule_ids": matches,
                                  "allowed_by_list": table["active"] or bool(matches),
                                  "external_reachability_tested": False}
    return result


def read(request, catalog):
    options = request(catalog["networkOption_get"]["path"], auth=True)
    if not response_ok(options):
        raise ValueError("リモート管理の状態が不明です。")
    for key in ("remoteAccess", "secureAccess"):
        if key == "secureAccess" and key not in options:
            continue
        setting = options.get(key)
        if not response_ok(setting) or setting.get("active") is not False:
            raise ValueError("リモート管理が無効な場合に限り許可一覧を変更できます。")
    table = request(catalog[READ]["path"], auth=True)
    describe(table)
    return table, snapshot(options)


def _body(change, others):
    first = source_address(change["remote_start"])
    last = source_address(change["remote_end"]) if "remote_end" in change else first
    if (first.version != last.version or last < first or not first.is_global or not last.is_global
            or int(last) - int(first) >= 256):
        raise ValueError("同じIPバージョンのグローバルアドレスを昇順で最大256個まで指定してください。")
    for row in others:
        low, high = _interval(row)
        if first.version == low.version and first <= high and low <= last:
            raise ValueError("既存の許可範囲と重複します。")
    return {"option": int(first != last), "ipType": int(first.version == 6),
            "startIP": str(first), "endIP": str(last) if first != last else ""}


def preview(request, catalog, change, capture):
    kind = change["kind"]
    required = FIELDS[kind] | {"kind"}
    valid_fields = set(change) == required or (kind in (ADD, EDIT) and set(change) == required | {"remote_end"})
    if not valid_fields or ("rule_id" in change and (type(change["rule_id"]) is not int or change["rule_id"] < 0)):
        raise ValueError("操作に対応する許可ルールの引数を指定してください。")
    table, identity = read(request, catalog)
    if table["active"] != (kind == RESTRICT):
        raise ValueError("全端末許可中は制限への切替だけが可能です。")
    path = catalog[READ]["path"]
    rows = table["rules"]
    others = [row for row in rows if row["id"] != change.get("rule_id")]
    if kind in (EDIT, DELETE) and len(others) == len(rows):
        raise ValueError("指定した許可ルールがありません。")
    if kind == ADD and len(rows) >= table["maxRules"]:
        raise ValueError("許可ルールの上限に達しています。")
    before = describe(table)
    if kind == RESTRICT:
        if not rows:
            raise ValueError("許可ルールが空のため制限後の動作を確認できません。")
        expected = dict(table, active=False)
        method, endpoint, body = "PUT", path, expected
    elif kind == DELETE:
        method, endpoint, body = "POST", f"/service/restrictedRemoteAccess/{change['rule_id']}", {}
        expected = dict(table, rules=others)
    else:
        body = _body(change, others)
        if kind == ADD:
            method, endpoint = "POST", path
            expected = None
        else:
            method, endpoint = "PUT", f"{path}/{change['rule_id']}"
            expected = dict(table, rules=[dict(body, id=r["id"]) if r["id"] == change["rule_id"] else r for r in rows])
    if capture is not None:
        capture.update(endpoint=endpoint, method=method, body=body, original=table,
                       expected=expected or {}, identity=[identity])
    after = describe(expected) if expected else dict(before, rules=before["rules"] + [
        {"rule_id": None, "ip_version": 6 if body["ipType"] else 4, "range": bool(body["option"])}])
    if kind == ADD:
        after["remaining_rules"] -= 1
    if kind in (ADD, EDIT):
        first, last = _interval(body)
        after["proposed_address_count"] = int(last) - int(first) + 1
    if kind == EDIT:
        after["address_changed"] = not _same(expected, table)
    return {"kind": kind, "before": before, "after_proposed": after,
            **({"rule_id": change["rule_id"]} if "rule_id" in change else {}),
            "status": "already_configured" if _same(expected, table) else "preview_only",
            "changes_applied": False, "can_apply": False, "write_attempted": False, "write_verified_on_device": False,
            "warnings": ["リモート管理は有効化しません。将来接続できる端末が変わります。"
                         "IPは非表示です。入力した範囲と管理画面のルール番号を承認前に照合してください。"]}


def verify(actual, kind, plan):
    table, identity = actual
    if not _same([identity], plan.identity):
        return False
    if kind == ADD:
        return verify_add(plan.original, table, "rules", plan.body)
    return _same(plan.expected, table)
