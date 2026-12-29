"""HGJ310V4 DMZ form. Only an already reserved, connected host can be selected."""
from audit import ip_address
from change_contract import _check_lan, _mac, _same, _table
from connected_devices import _target

KIND = "set_dmz"


def identity(request, catalog, ip):
    lan = request(catalog["lan_get"]["path"], auth=True)
    if not _check_lan(lan, ip):
        raise ValueError("ルーター以外のLAN内端末を指定してください。")
    dhcp = lan["ipv4"].get("dhcp")
    if not isinstance(dhcp, dict) or dhcp.get("active") is not True:
        raise ValueError("LANのDHCPが有効であることを確認できません。")
    devices = request(catalog["devices_list"]["path"], auth=True, allow_list=True)
    device = _target(devices, ip)
    if sum(row.get("ipAddress") == ip for row in devices) != 1:
        raise ValueError("同じIPv4を使う別の端末が記録されています。")
    mac = _mac(device["macAddress"])
    table = request(catalog["reservedip_list"]["path"], auth=True)
    rows = _table({"reservation": table}, "reservation")
    if not table["active"] or any(not ip_address(r) or not _mac(r.get("macAddress")) for r in rows):
        raise ValueError("有効なDHCP予約を確認できません。")
    matches = [r for r in rows if r["ipAddress"] == ip or _mac(r["macAddress"]) == mac
               or r.get("deviceId") == device["id"]]
    if (len(matches) != 1 or matches[0]["ipAddress"] != ip or _mac(matches[0]["macAddress"]) != mac
            or not _same(matches[0].get("deviceId"), device["id"])
            or matches[0].get("active", True) is not True):
        raise ValueError("接続端末と既存のDHCP予約が一意に一致しません。")
    return [device["id"], mac, lan["ipv4"]["ipAddress"], lan["ipv4"]["subnet"], dhcp, matches[0]]


def preview(request, catalog, change, capture):
    active = change.get("active")
    target = change.get("lan_ipv4")
    fields = {"kind", "active", "lan_ipv4"} if active else {"kind", "active"}
    if (type(active) is not bool or set(change) != fields
            or (active and not ip_address({"ipAddress": target}))):
        raise ValueError("DMZの有効化時だけ対象端末のIPv4を指定してください。")
    data = request(catalog["dmz_get"]["path"], auth=True)
    if (not isinstance(data, dict) or type(data.get("active")) is not bool
            or set(data) - {"active", "destination"}):
        raise ValueError("DMZの設定を確認できません。")
    if data["active"] and not ip_address({"ipAddress": data.get("destination")}):
        raise ValueError("既存のDMZ転送先が不明です。")
    expected = {"active": True, "destination": target} if active else dict(data, active=False)
    binding = identity(request, catalog, target) if active else []
    if capture is not None:
        capture.update(original=data, expected=expected, identity=binding)
    warning = ("対象端末がインターネットから広範な着信を受ける可能性があります。"
               if active else "DMZ経由の外部接続が停止します。")
    before = {"active": data["active"]}
    after = {"active": active}
    if active:
        before["matches_target"] = data["active"] and data["destination"] == target
        after["matches_target"] = True
    return {"kind": KIND, "before": before, "after_proposed": after,
            "status": "already_configured" if data == expected else "preview_only",
            "changes_applied": False, "write_attempted": False, "can_apply": False,
            "write_verified_on_device": False, "warnings": [warning]}
