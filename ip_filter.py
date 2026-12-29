"""Individual IP/port filtering rules from the 2.1.5 form."""
from copy import deepcopy
from ipaddress import IPv4Address
import re

from change_contract import _check_lan, response_ok

READ = "port_ipfiltering_list"
SIDES = {"source": "src", "destination": "dest"}
SIDE_FIELDS = {"ipv4": "ipAddress", "start": "startPort", "end": "endPort"}
FIELDS = tuple(p + "_" + f for p in SIDES for f in SIDE_FIELDS)
OPERATIONS = {
    "add_ip_filter": ("rule_name", "protocol", *FIELDS),
    "rename_ip_filter": ("rule_id", "rule_name"),
    "edit_ip_filter": ("rule_id", "protocol", *FIELDS),
    "set_ip_filter": ("rule_id", "active"),
    "delete_ip_filter": ("rule_id",),
}
PROTOCOLS = ("TCP", "UDP", "TCP/UDP")
ANY = "0.0.0.0"


def _side(data):
    if not isinstance(data, dict) or set(data) != {"ipAddress", "startPort", "endPort"}:
        raise ValueError("フィルター条件の形式が不明です。")
    ip, start, end = data["ipAddress"], data["startPort"], data["endPort"]
    try:
        if not isinstance(ip, str) or str(IPv4Address(ip)) != ip:
            raise ValueError
    except ValueError:
        raise ValueError("IPv4を確認してください。") from None
    if (type(start) is not int or type(end) is not int or not 0 <= start <= end <= 65535
            or (start == 0 and end != 0)):
        raise ValueError("ポート範囲は1〜65535または両端0で指定してください。")
    return {"any_address": ip == ANY, "start": start, "end": end}


def _summary(row):
    if (not isinstance(row.get("protocol"), str) or row["protocol"].upper() not in PROTOCOLS
            or type(row.get("active")) is not bool):
        raise ValueError("フィルターの状態またはプロトコルが不明です。")
    return {"active": row["active"], "protocol": row["protocol"].upper(),
            **{p: _side(row.get(k)) for p, k in SIDES.items()}}


def describe(table):
    if not response_ok(table) or not isinstance(table.get("rules"), list):
        raise ValueError("フィルター一覧を確認できません。")
    mode = table.get("filterMode")
    if mode not in (None, "blacklist", "whitelist"):
        raise ValueError("フィルターモードが不明です。")
    entries, seen = [], set()
    for row in table["rules"]:
        if (not isinstance(row, dict) or set(row) != {"id", "active", "name", "src", "dest", "protocol"}
                or type(row["id"]) is not int or row["id"] < 0 or row["id"] in seen
                or not isinstance(row["name"], str) or not row["name"]):
            raise ValueError("フィルターの形式またはIDを確認できません。")
        seen.add(row["id"])
        entries.append(dict(_summary(row), rule_id=row["id"]))
    return {"filter_mode": mode, "entries": entries}


def _overlap(a, b):
    if not set(a["protocol"].upper().split("/")) & set(b["protocol"].upper().split("/")):
        return False
    for key in SIDES.values():
        x, y = a[key], b[key]
        if ANY not in (x["ipAddress"], y["ipAddress"]) and x["ipAddress"] != y["ipAddress"]:
            return False
        if x["startPort"] and y["startPort"] and max(x["startPort"], y["startPort"]) > min(x["endPort"], y["endPort"]):
            return False
    return True


def lan_identity(request, catalog, row=None):
    lan = request(catalog["lan_get"]["path"], auth=True)
    if not response_ok(lan) or not response_ok(lan.get("ipv4")):
        raise ValueError("LANの設定を確認できません。")
    ipv4 = lan["ipv4"]
    if not all(isinstance(ipv4.get(key), str) for key in ("ipAddress", "subnet")):
        raise ValueError("LANのアドレスとサブネットを確認できません。")
    if row is not None:
        ips = [row[k]["ipAddress"] for k in SIDES.values() if row[k]["ipAddress"] != ANY]
        if not ips or not all(_check_lan(lan, ip) for ip in ips):
            raise ValueError("少なくとも片側にLAN内の端末IPv4を指定してください。")
    return [ipv4["ipAddress"], ipv4["subnet"]]


def preview(request, catalog, change, capture):
    kind = change["kind"]
    rid = change.get("rule_id")
    fields = set(change) - {"kind"}
    allowed = set(OPERATIONS[kind])
    valid = ({"rule_id"} < fields <= allowed) if kind == "edit_ip_filter" else fields == allowed
    if (not valid
            or ("rule_id" in change and (type(rid) is not int or rid < 0))
            or ("active" in change and type(change["active"]) is not bool)
            or ("protocol" in change and change["protocol"] not in PROTOCOLS)):
        raise ValueError("IPフィルターの引数を確認してください。")
    path = catalog[READ]["path"]
    table = request(path, auth=True)
    info = describe(table)
    if info["filter_mode"] is None:
        raise ValueError("フィルターモードを確認できません。")
    expected = deepcopy(table)
    rows = expected["rules"]
    before = None
    identity = []
    changed = []
    if kind in ("add_ip_filter", "rename_ip_filter"):
        label = change["rule_name"]
        if (not isinstance(label, str) or not re.fullmatch("[a-zA-Z0-9_-]{1,32}", label)
                or any(r["id"] != rid and r["name"].casefold() == label.casefold() for r in rows)):
            raise ValueError("未使用のルール名を半角英数字・下線・ハイフンの1〜32文字で指定してください。")
    if kind == "add_ip_filter":
        if type(table.get("maxRules")) is not int or len(rows) >= table["maxRules"]:
            raise ValueError("登録可能件数を確認できません。")
        row = {"name": label, "active": True}
        method, endpoint = "POST", path
    else:
        row = next((r for r in rows if r["id"] == rid), None)
        if row is None:
            raise ValueError("フィルターIDが見つかりません。")
        before = deepcopy(row)
        method, endpoint = "PUT", f"{path}/{rid}"
    if kind == "delete_ip_filter":
        # The UI uses the unversioned path only for DELETE.
        method, endpoint, body = "DELETE", f"/service/portIpFiltering/{rid}", {}
        rows.remove(row)
        row = None
    else:
        if kind == "set_ip_filter":
            row["active"] = change["active"]
        elif kind == "rename_ip_filter":
            row["name"] = label
        else:
            if "protocol" in change and row.get("protocol", "").upper() != change["protocol"]:
                row["protocol"] = change["protocol"].lower()
                changed.append("protocol")
            for prefix, key in SIDES.items():
                side = row.setdefault(key, {})
                for suffix, wire in SIDE_FIELDS.items():
                    field = prefix + "_" + suffix
                    if field in change:
                        value = change[field]
                        if value != side.get(wire):
                            changed.append(field)
                        side[wire] = value
                _side(side)
        if row != before and (kind != "set_ip_filter" or row["active"]):
            identity = lan_identity(request, catalog, row)
            if any(r is not row and _overlap(row, r) for r in rows):
                raise ValueError("既存のフィルター条件と重複しています。")
        body = {k: deepcopy(v) for k, v in row.items() if k != "id"}
        if kind == "set_ip_filter":
            body["protocol"] = body["protocol"].upper()
    if capture is not None:
        capture.update(endpoint=endpoint, method=method, body=body, original=table,
                       expected=expected, identity=identity)
    if kind == "rename_ip_filter":
        warnings = ["名前だけを変更します。管理画面で対象IDを照合してください。"]
    else:
        warnings = ["通信制限が変わります。管理画面でモード、ID、非表示のIPと対象条件を照合してください。"]
    return {"kind": kind, "rule_id": rid, "filter_mode": info["filter_mode"],
            **({"changed_fields": changed} if kind == "edit_ip_filter" else {}),
            "name_changed": bool(before and row and before["name"] != row["name"]),
            "changed_address_fields": [p for p, k in SIDES.items() if before and row
                                       and before[k]["ipAddress"] != row[k]["ipAddress"]],
            "before": _summary(before) if before else None, "after_proposed": _summary(row) if row else None,
            "status": "already_configured" if before == row else "preview_only",
            "changes_applied": False, "write_attempted": False, "can_apply": False,
            "write_verified_on_device": False,
            "warnings": warnings}
