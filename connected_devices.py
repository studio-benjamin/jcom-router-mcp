"""Connected device lookup and display-name changes for HGJ310V4."""
from copy import deepcopy
import re
import unicodedata

from audit import ip_address
from change_contract import _check_lan, _mac, _same
from state_snapshot import snapshot

RENAME = "rename_connected_device"


def _valid_device(row):
    return (isinstance(row, dict) and row.get("success", True) is True
            and not {"error", "errors", "failure", "errorCode"}.intersection(row))


def _connection(row):
    interface = row.get("interface")
    if interface in ("lan", "eth"):
        return "wired"
    if interface not in ("2.4g", "5g", "5gl", "5gh", "6g"):
        return "unknown"
    network = row.get("networkType")
    network = network.lower() if isinstance(network, str) and network.isascii() else None
    if network not in ("primary", "guest"):
        network = "unknown"
    return network + "_" + interface


def summarize_connections(rows):
    if not isinstance(rows, list):
        return {"format_unavailable": True}
    groups = {}
    disconnected = unknown = 0
    for row in rows:
        if not _valid_device(row) or type(row.get("connected")) is not bool:
            unknown += 1
        elif not row["connected"]:
            disconnected += 1
        else:
            group = _connection(row)
            groups[group] = groups.get(group, 0) + 1
    return {"count": len(rows), "connected": sum(groups.values()), "disconnected": disconnected,
            "unknown_status": unknown, "connected_by_network": groups}


def connection_snapshot(rows, bands):
    """Bind approval to selected clients without retaining names or addresses."""
    members = []
    for row in rows:
        if (not _valid_device(row) or row.get("connected") is not True
                or row.get("interface") not in bands):
            continue
        identifier = row.get("id")
        members.append((_connection(row), identifier if type(identifier) is int and identifier >= 0 else -1,
                        _mac(row.get("macAddress")) or ""))
    return snapshot(sorted(members))


def resolve(devices, ip):
    if not isinstance(devices, list) or any(not isinstance(d, dict) for d in devices):
        raise RuntimeError("接続端末一覧の形式が不明です。")
    matches = [d for d in devices if d.get("connected") is True and d.get("ipAddress") == ip]
    if len(matches) != 1:
        raise ValueError("接続中の端末を1台に特定できません。")
    device_id = matches[0].get("id")
    mac = _mac(matches[0].get("macAddress"))
    if (type(device_id) is not int or device_id < 0 or not mac
            or sum(d.get("id") == device_id for d in devices) != 1
            or sum(_mac(d.get("macAddress")) == mac for d in devices) != 1):
        raise ValueError("端末の識別情報を一意に確認できません。")
    return matches[0]


def _target(rows, ip):
    row = resolve(rows, ip)
    mac = row["macAddress"]
    if int(mac[:2], 16) & 1 or mac == "00:00:00:00:00:00":
        raise ValueError("個別端末のMACアドレスを確認できません。")
    return row


def detail(request, path, rows, ip):
    row = _target(rows, ip)
    data = request(f"{path}/{row['id']}", auth=True)
    if (not _valid_device(row) or not _valid_device(data)
            or not _same(data.get("id"), row["id"])
            or _mac(data.get("macAddress")) != _mac(row["macAddress"])
            or data.get("ipAddress") != ip or data.get("connected") is not True
            or not isinstance(data.get("name"), str) or data["name"] != row.get("name")):
        raise ValueError("端末詳細と一覧の対応を確認できません。")
    result = {"connected": True, "name_present": bool(data["name"].strip()),
              "ipv6_present": bool(data["ipv6Address"]) if isinstance(data.get("ipv6Address"), (str, list)) else None}
    if "interface" in row or "interface" in data:
        group = _connection(row)
        result["network"] = group if group == _connection(data) else None
    return result


def read(request, catalog):
    return {"lan": request(catalog["lan_get"]["path"], auth=True),
            "devices": request(catalog["devices_list"]["path"], auth=True, allow_list=True)}


def preview(request, catalog, change, capture):
    ip, name = change.get("lan_ipv4"), change.get("device_name")
    if (set(change) != {"kind", "lan_ipv4", "device_name"} or not ip_address({"ipAddress": ip})
            or not isinstance(name, str) or not re.fullmatch(r"[\w .-]{1,32}", name) or name != name.strip()
            or not any(c.isalnum() for c in name)):
        raise ValueError("LAN内のIPv4と1〜32文字の端末名（文字・数字・空白・下線・ドット・ハイフン）を指定してください。")
    original = read(request, catalog)
    if not _check_lan(original["lan"], ip):
        raise ValueError("対象がルーター自身またはLANの範囲外です。")
    expected = deepcopy(original)
    rows = expected["devices"]
    row = _target(rows, ip)
    device_type = row.get("type")
    if (not isinstance(row.get("name"), str)
            or not ((type(device_type) is int and device_type >= 0)
                    or (isinstance(device_type, str) and re.fullmatch(r"[\w .-]{1,64}", device_type)))):
        raise ValueError("現在の端末名または種別を確認できません。")
    def normalized(value):
        return unicodedata.normalize("NFKC", value.strip()).casefold()
    if any(other is not row and isinstance(other.get("name"), str)
           and normalized(other["name"]) == normalized(name) for other in rows):
        raise ValueError("同名の端末が登録されています。")
    changed = row["name"] != name
    before = {"connected": True, "name_present": bool(row["name"].strip())}
    row["name"] = name
    if capture is not None:
        capture.update(endpoint=f"{catalog['devices_list']['path']}/{row['id']}",
                       body={"deviceName": name, "type": device_type},
                       original=snapshot(original), expected=snapshot(expected))
    return {"kind": RENAME, "before": before, "after_proposed": {"connected": True, "name_present": True},
            "changed_fields": ["name"] if changed else [],
            "status": "preview_only" if changed else "already_configured",
            "changes_applied": False, "write_attempted": False, "can_apply": False,
            "write_verified_on_device": False,
            "warnings": ["ルーターの端末表示名を変更します。対象と新しい名前を管理画面と入力内容で照合してください。"]}
