"""Device and table operations confirmed in the HGJ310V4 2.1.5 management UI."""
from copy import deepcopy

from audit import ip_address, _binding_key, _valid_object, _target_rows
from change_contract import _mac
from parental import _connected_device

WOL = "wol_list"
FILTER = "macfiltering_list"
PASS = "mac_passthrough_get"
OPERATIONS = {
    "add_wol": (WOL, "wol_create", ("lan_ipv4",)),
    "delete_wol": (WOL, "wol_delete_one", ("rule_id",)),
    "wake_device": (WOL, "wol_wakeon", ("rule_id",)),
    "change_mac_filter_mode": (FILTER, "macfiltering_update", ("filter_mode", "new_filter_mode", "clear_rule_count")),
    "set_mac_passthrough_active": (PASS, "mac_passthrough_active", ("active",)),
    "add_mac_filter": (FILTER, "macfiltering_create", ("lan_ipv4", "filter_mode")),
    "set_mac_filter": (FILTER, "macfiltering_patch", ("rule_id", "active", "filter_mode")),
    "delete_mac_filter": (FILTER, "macfiltering_delete_one", ("rule_id", "filter_mode")),
    "add_mac_passthrough": (PASS, "mac_passthrough_create", ("lan_ipv4",)),
    "replace_mac_passthrough": (PASS, "mac_passthrough_patch", ("rule_id", "lan_ipv4")),
    "delete_mac_passthrough": (PASS, "mac_passthrough_delete_one", ("rule_id",)),
}
DEVICE_READS = {kind: spec[0] for kind, spec in OPERATIONS.items()}
DEVICE_STATUS = {api: "experimental_action" if kind == "wake_device" else
                 "experimental_create" if kind.startswith("add_") else "experimental_change"
                 for kind, (_, api, _) in OPERATIONS.items()}


def _unicast(value):
    mac = _mac(value)
    return mac if mac and mac != "00:00:00:00:00:00" and not int(mac[:2], 16) & 1 else None


def describe(operation, data):
    rows = data.get("rules") if isinstance(data, dict) else None
    if not _valid_object(data) or not isinstance(rows, list):
        raise ValueError("対象一覧の形式を確認できません。")
    result = {"entries": []}
    if operation == FILTER:
        mode = data.get("filterMode")
        if mode not in ("blacklist", "whitelist"):
            raise ValueError("MACフィルターのモードが不明です。")
        result["filter_mode"] = mode
    if type(data.get("active")) is bool:
        result["active"] = data["active"]
    ids, macs = set(), set()
    for row in rows:
        if not _valid_object(row):
            raise ValueError("対応していない端末ルールです。")
        key, mac = row.get("id"), _unicast(row.get("macAddress"))
        if type(key) is not int or key < 0 or key in ids or not mac or mac in macs:
            raise ValueError("ルールIDまたは端末を一意に確認できません。")
        ids.add(key)
        macs.add(mac)
        item = {"rule_id": key}
        if operation != WOL:
            if type(row.get("active")) is not bool:
                raise ValueError("ルールの有効状態が不明です。")
            item["active"] = row["active"]
        result["entries"].append(item)
    return result


def target_summary(operation, data, devices, ip, reservations=None):
    """Resolve an offline WOL record only when a reservation corroborates its last IP."""
    summary = describe(operation, data)
    if not isinstance(devices, list) or not all(_valid_object(d) for d in devices):
        raise ValueError("端末一覧の形式が不明です。")
    selected = [d for d in devices if ip_address(d) == ip]
    if len(selected) != 1:
        raise ValueError("端末を1件に特定できません。")
    device = selected[0]
    key = _binding_key(device, "id")
    if (key is None or sum(d.get("id") == key[0] for d in devices) != 1
            or connection(devices, key[1]) is None):
        raise ValueError("端末の識別情報が不明または重複しています。")
    if not device["connected"]:
        if operation != WOL or not _valid_object(reservations) or reservations.get("active") is not True:
            raise ValueError("接続中の端末または有効なIP予約を確認できません。")
        rows = reservations.get("rules")
        matches = _target_rows(rows, ip)
        if (len(matches) != 1 or matches[0].get("active", True) is not True
                or _binding_key(matches[0], "deviceId") != key
                or sum(r.get("deviceId") == key[0] or _mac(r.get("macAddress")) == key[1] for r in rows) != 1):
            raise ValueError("切断中の端末とIP予約が一致しません。")
    entries = []
    for row, entry in zip(data["rules"], summary["entries"]):
        matched = _mac(row["macAddress"]) == key[1]
        # MAC passthrough uses a display name in deviceId, not a numeric key.
        if operation != PASS and row.get("deviceId") is not None:
            if type(row["deviceId"]) is not int or (row["deviceId"] == key[0]) != matched:
                raise ValueError("端末とルールの識別情報が一致しません。")
        if matched:
            entries.append(entry)
    result = dict(connected=device["connected"], matching_rows=len(entries), entries=entries)
    if operation != WOL:
        result["feature_active"] = summary.get("active")
    if operation == FILTER:
        result["filter_mode"] = summary["filter_mode"]
    return result


def connection(devices, address):
    if not isinstance(devices, list) or any(not _valid_object(d) for d in devices):
        return None
    matches = [d for d in devices if _mac(d.get("macAddress")) == _mac(address)]
    if len(matches) != 1 or type(matches[0].get("connected")) is not bool:
        return None
    return matches[0]["connected"]


def preview_device(request, path, devices_path, change, capture):
    kind = change["kind"]
    operation, _, fields = OPERATIONS[kind]
    if (set(change) != {"kind", *fields}
            or ("rule_id" in fields and (type(change["rule_id"]) is not int or change["rule_id"] < 0))
            or ("active" in fields and type(change["active"]) is not bool)
            or ("lan_ipv4" in fields and not ip_address({"ipAddress": change["lan_ipv4"]}))):
        raise ValueError("操作に必要な端末IPv4、ルールID、有効状態、モードを確認してください。")
    data = request(path, auth=True)
    info = describe(operation, data)
    if operation == FILTER and change["filter_mode"] != info["filter_mode"]:
        raise ValueError("指定モードが現在のMACフィルター設定と一致しません。")
    warnings = []
    if operation == FILTER:
        warnings.append("許可・拒否リストの変更で管理端末の接続が切れるおそれがあります。")
    if operation == PASS:
        warnings.append("MACパススルーの変更で端末の外部公開範囲や通信経路が変わる可能性があります。")
    expected = deepcopy(data)
    rows = expected["rules"]
    identity = []
    before, after = None, None
    body, endpoint, method = {}, path, "POST"
    if "rule_id" in fields:
        row = next((r for r in rows if r["id"] == change["rule_id"]), None)
        if row is None:
            raise ValueError("指定したルールIDがありません。")
        before = next(r for r in info["entries"] if r["rule_id"] == row["id"])
        endpoint = f"{path}/{row['id']}"
    if kind == "change_mac_filter_mode":
        mode, count = change["new_filter_mode"], change["clear_rule_count"]
        if mode not in ("blacklist", "whitelist") or mode == info["filter_mode"]:
            raise ValueError("現在と異なる許可・拒否モードを指定してください。")
        if type(count) is not int or count != len(rows):
            raise ValueError("消去対象の件数が一致しません。MACフィルター一覧を確認してください。")
        if (set(data) - {"rules", "filterMode", "maxRules", "active"}
                or ("active" in data and type(data["active"]) is not bool)
                or ("maxRules" in data and (type(data["maxRules"]) is not int or len(rows) > data["maxRules"]))
                or any(set(r) - {"id", "active", "deviceId", "macAddress", "name"} for r in rows)):
            raise ValueError("未対応のMACフィルター項目があります。")
        method = "PUT"
        body = {"rules": [], "filterMode": mode}
        expected.update(body)
        before = info
        after = describe(operation, expected)
        warnings.append(f"モード変更により現在のMACフィルタールール全{count}件を消去します。"
                        "許可リストは1件以上登録するまで機能しません。")
    elif kind == "set_mac_passthrough_active":
        if (set(data) - {"active", "maxRules", "rules"} or "active" not in info
                or type(data.get("maxRules")) is not int or len(rows) > data["maxRules"]
                or any(set(r) != {"id", "active", "deviceId", "macAddress"}
                       or not isinstance(r["deviceId"], str) for r in rows)):
            raise ValueError("MACパススルー全体の送信形式を確認できません。")
        method = "PUT"
        expected["active"] = change["active"]
        body = deepcopy(expected)
        before = info
        after = describe(operation, expected)
        warnings.append("登録済みの全端末に対するMACパススルーの有効状態を変更します。")
    elif "lan_ipv4" in fields:
        device = _connected_device(request, devices_path, change["lan_ipv4"])
        mac = device["macAddress"]
        if not _unicast(mac):
            raise ValueError("個別端末のMACアドレスを確認できません。")
        name = device.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("接続端末名を確認できません。")
        identity = [device["id"], mac]
        if any(_mac(r["macAddress"]) == _mac(mac) for r in rows):
            raise ValueError("同じ端末が登録されています。")
        if kind.startswith("add_"):
            if type(data.get("maxRules")) is not int or len(rows) >= data["maxRules"]:
                raise ValueError("登録上限を確認できないか、空きがありません。")
        after = {"lan_ipv4": change["lan_ipv4"]}
        if operation == PASS:
            # This UI uses the selected device name as the deviceId field.
            if kind == "replace_mac_passthrough":
                if set(row) != {"id", "deviceId", "macAddress", "active"}:
                    raise ValueError("未対応のパススルー項目があります。")
                method = "PUT"
                row.update(deviceId=name, macAddress=mac)
                body = deepcopy(row)
                after.update(before)
            else:
                body = {"active": True, "deviceId": name, "macAddress": mac}
                after["active"] = True
        else:
            body = {"deviceId": None, "macAddress": mac, "name": name}
            if operation == FILTER:
                body["active"] = after["active"] = True
    elif kind.startswith("delete_"):
        method = "DELETE"
        rows.remove(row)
    elif kind == "set_mac_filter":
        if (set(row) != {"id", "active", "deviceId", "macAddress", "name"}
                or not isinstance(row["name"], str)
                or (row["deviceId"] is not None and type(row["deviceId"]) is not int)):
            raise ValueError("MACフィルターの編集形式を確認できません。")
        method = "PUT"
        row["active"] = change["active"]
        body = {k: v for k, v in row.items() if k != "id"}
        after = dict(before, active=change["active"])
    elif kind == "wake_device":
        devices = request(devices_path, auth=True, allow_list=True)
        if connection(devices, row["macAddress"]) is not False:
            raise ValueError("登録端末が切断中であることを確認できません。")
        endpoint = path + "/wakeon"
        body = {"id": row["id"], "macAddress": row["macAddress"], "deviceId": None}
        after = dict(before, wake_requested=True)
        warnings.append("端末の起動を要求します。送信直後の接続状態だけでは起動成否を判定できません。")
    if capture is not None:
        capture.update(endpoint=endpoint, method=method, body=body, original=data,
                       expected=expected, identity=identity)
    cleared = ({"clear_rule_count": len(data["rules"]), "cleared_rule_ids": [r["id"] for r in data["rules"]]}
               if kind == "change_mac_filter_mode" else {})
    return {"kind": kind, **cleared, "before": before, "after_proposed": after, "warnings": warnings,
            "filter_mode": info.get("filter_mode"), "table_active": info.get("active"),
            "status": "already_configured" if before == after else "preview_only",
            "write_attempted": False, "changes_applied": False, "can_apply": False,
            "write_verified_on_device": False}
