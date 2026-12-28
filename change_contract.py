"""HGJ310V4 2.1.5 request contracts, never dispatches a mutation.

The request structure was matched to the firmware's local administration
frontend and GET response shapes. This is *not* evidence that a write is
accepted by the router. Keep actual submission disabled until separately verified.
"""
import ipaddress
import re

from audit import ports
from change_plan import preview

FIRMWARE = "2.1.5"
CONTRACTS = {
    "reserve_ip": {
        "method": "POST",
        "path": "/service/reservedIP",
        "fields": ["rule.macAddress", "rule.ipAddress", "rule.deviceId", "rule.deviceName"],
    },
    "add_static_forward": {
        "method": "POST",
        "path": "/service/portForwarding",
        "fields": ["active", "serviceType", "localPort.start", "localPort.end",
                   "externalPort.start", "externalPort.end", "ipAddress", "protocol"],
    },
}
MAC = re.compile(r"^[0-9a-fA-F]{2}(:[0-9a-fA-F]{2}){5}$")


def _table(data, name):
    value = data.get(name)
    if name in ("devices", "upnp"):
        if not isinstance(value, list) or not all(isinstance(r, dict) for r in value):
            raise RuntimeError("照合用の一覧形式が確認できません。")
        return value
    if not isinstance(value, dict) or not isinstance(value.get("rules"), list):
        raise RuntimeError("照合用の設定形式が確認できません。")
    if not all(isinstance(r, dict) for r in value["rules"]):
        raise RuntimeError("設定の一覧に未対応の行があるため差分を判定できません。")
    if type(value.get("active")) is not bool:
        raise RuntimeError("設定の有効状態が確認できません。")
    return value["rules"]


def _check_lan(lan, target):
    """Reject a different subnet, network/broadcast, or router address."""
    try:
        ipv4 = lan["ipv4"]
        local = ipaddress.IPv4Address(ipv4["ipAddress"])
        subnet = ipaddress.IPv4Network(f"{local}/{ipv4['subnet']}", strict=False)
        ip = ipaddress.IPv4Address(target)
        return ip in subnet and ip not in (local, subnet.network_address, subnet.broadcast_address)
    except (KeyError, TypeError, ValueError):
        raise RuntimeError("実機LANのサブネットを取得できません。") from None


def _mac(value):
    return value.lower() if isinstance(value, str) and MAC.fullmatch(value) else None


def prepare(res, change, firmware):
    """Return a redacted, validated request preview; never read/write network."""
    if firmware != FIRMWARE:
        raise RuntimeError("この書込形式の照合対象はファームウェア2.1.5のみです。")
    devs = _table(res, "devices")
    reservations = _table(res, "reservation")
    forwards = _table(res, "forwarded")
    upnp = _table(res, "upnp")
    result = preview(res, change)
    kind = change["kind"]
    ip = result["lan_ipv4"]
    reasons = result["warnings"]
    if not _check_lan(res.get("lan"), ip):
        reasons.append("指定IPは管理対象LAN内の端末アドレスではありません。")
    connected = [row for row in devs if row.get("connected") is True and row.get("ipAddress") == ip]
    device = connected[0] if len(connected) == 1 else {}
    mac = _mac(device.get("macAddress"))
    if mac is None or any(row.get("connected") is True and _mac(row.get("macAddress")) == mac
                         and row.get("ipAddress") != ip for row in devs):
        reasons.append("対象端末の識別情報が確定できません。")
    same_ip = [row for row in reservations if row.get("ipAddress") == ip]
    same_mac = [row for row in reservations if mac and _mac(row.get("macAddress")) == mac]
    if len(same_ip) > 1 or any(_mac(row.get("macAddress")) != mac for row in same_ip):
        reasons.append("同一IPに識別できない予約または重複予約があります。")
    if any(row.get("ipAddress") != ip for row in same_mac):
        reasons.append("対象端末には別のIP予約が存在します。")
    if kind == "reserve_ip":
        if type(device.get("id")) is not int or not isinstance(device.get("name"), str):
            reasons.append("対象端末の識別子・名前を確認できません。")
        target_table, count = res["reservation"], len(reservations)
    else:
        # Unknown rows are never ignored when deciding whether an external port is free.
        for table in (forwards, upnp):
            for row in table:
                ext = ports(row.get("externalPort"))
                if ext is None:
                    reasons.append("既存転送に未対応形式があり、衝突を除外できません。")
                    break
        target_table, count = res["forwarded"], len(forwards)
    limit = target_table.get("maxRules")
    if result["status"] != "already_configured" and (type(limit) is not int or count >= limit):
        reasons.append("設定の登録上限を確認できないか、空きがありません。")
    # The existing preview adds a generic reboot caution to reservation previews.
    # Separate that informational message from actual blockers.
    reboot = "公式アプリで初回IP予約を行うと再起動する場合があります。"
    blockers = [r for r in reasons if r != reboot]
    result["status"] = ("review" if blockers else
                        "already_configured" if result["status"] == "already_configured" else
                        "request_draft_only")
    result.update({"firmware": firmware, "write_verified_on_device": False,
                   "network_write_enabled": False, "request_contract": CONTRACTS[kind],
                   "can_apply": False})
    if result["status"] != "request_draft_only":
        result["request_body_preview"] = None
    elif kind == "reserve_ip":
        result["request_body_preview"] = {"rule": {
            "macAddress": "<locally resolved, withheld>", "ipAddress": ip,
            "deviceId": "<locally resolved, withheld>", "deviceName": "<locally resolved, withheld>"}}
    else:
        result["request_body_preview"] = {
            "active": True, "serviceType": "<operator-defined rule label>",
            "localPort": {"start": change["internal_port"], "end": change["internal_port"]},
            "externalPort": {"start": change["external_port"], "end": change["external_port"]},
            "ipAddress": ip, "protocol": change["protocol"]}
    return result
