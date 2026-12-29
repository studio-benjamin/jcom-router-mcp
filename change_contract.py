"""HGJ310V4 2.1.5 request contracts and gated experimental creation.

The request structure was matched to the firmware's local administration
frontend and GET response shapes. This is *not* evidence that a write is
accepted by the router. Submission is opt-in, experimental, and not validated on live hardware.
"""
import ipaddress
import re

from audit import _binding_key, _binding_mac, forward_binding, ip_address, ports, response_ok
from change_plan import active_dhcp, preview
import forward_presets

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


def _valid_rule_ids(rows):
    ids = [row["id"] for row in rows if "id" in row]
    return all(type(i) is int and i >= 0 for i in ids) and len(set(ids)) == len(ids)


def _table(data, name):
    value = data.get(name)
    if name in ("devices", "upnp"):
        if not isinstance(value, list) or not all(isinstance(r, dict) for r in value):
            raise RuntimeError("照合用の一覧形式が確認できません。")
        return value
    if not response_ok(value) or not isinstance(value.get("rules"), list):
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


def _same(a, b):
    """Compare JSON values without treating true, 1 and 1.0 as identical."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return a == b


def prepare(res, change, firmware):
    """Return a redacted, validated request preview; never read/write network."""
    if firmware != FIRMWARE:
        raise RuntimeError("この書込形式の照合対象はファームウェア2.1.5のみです。")
    devs = _table(res, "devices")
    reservations = _table(res, "reservation")
    forwards = _table(res, "forwarded")
    upnp = _table(res, "upnp")
    result = preview(res, change)
    preset = change.get("service_preset")
    if preset is not None:
        change = forward_presets.expand(change)
    kind = change["kind"]
    ip = result["lan_ipv4"]
    reasons = result["warnings"]
    if not _check_lan(res.get("lan"), ip):
        reasons.append("指定IPは管理対象LAN内の端末アドレスではありません。")
    if not active_dhcp(res["lan"]):
        reasons.append("DHCPの有効状態を確認できません。")
    connected = [row for row in devs if row.get("connected") is True and row.get("ipAddress") == ip]
    device = connected[0] if len(connected) == 1 else {}
    mac = _mac(device.get("macAddress"))
    if mac is None or any(row.get("connected") is True and _mac(row.get("macAddress")) == mac
                         and row.get("ipAddress") != ip for row in devs):
        reasons.append("対象端末の識別情報が確定できません。")
    if any(not _mac(row.get("macAddress")) or not ip_address(row) for row in reservations):
        reasons.append("既存予約に未対応形式があり、重複を除外できません。")
    same_ip = [row for row in reservations if row.get("ipAddress") == ip]
    same_mac = [row for row in reservations if mac and _mac(row.get("macAddress")) == mac]
    if any(row.get("active", True) is not True for row in same_ip):
        reasons.append("対象端末の予約が無効または状態不明です。")
    if len(same_ip) > 1 or any(_mac(row.get("macAddress")) != mac for row in same_ip):
        reasons.append("同一IPに識別できない予約または重複予約があります。")
    if any("deviceId" in row and not _same(row["deviceId"], device.get("id")) for row in same_ip):
        reasons.append("予約と接続端末の識別子が一致しません。")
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
    if not _valid_rule_ids(target_table["rules"]) or not all(response_ok(r) for r in target_table["rules"]):
        reasons.append("既存ルールの識別子または取得結果を確認できません。")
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
            "macAddress": "<locally resolved, withheld>", "ipAddress": change.get("reserved_ipv4", ip),
            "deviceId": "<locally resolved, withheld>", "deviceName": "<locally resolved, withheld>"}}
    else:
        proposed = result["after_proposed"]
        result["request_body_preview"] = {
            "active": True, "serviceType": preset or "<operator-defined rule label>",
            "localPort": {"start": change["internal_port"], "end": proposed.get("internal_port_end", change["internal_port"])},
            "externalPort": {"start": change["external_port"], "end": proposed.get("external_port_end", change["external_port"])},
            "ipAddress": ip, "protocol": change["protocol"]}
    return result


def verify_forward_destination(request, original, ip):
    """Check the approved reservation table and the live client at the final IP."""
    reservations = request(CONTRACTS["reserve_ip"]["path"], auth=True)
    devices = request("/gateway/devices", auth=True, allow_list=True)
    return _same(reservations, original) and forward_binding(devices, reservations, ip) == "matched"


def verify_forward_context(request, original):
    """Check the same conflict and LAN inputs used before the single write."""
    lan = request("/network/lan", auth=True)
    mappings = request("/service/upnp/portmapping", auth=True, allow_list=True)
    triggers = request("/service/portTriggering", auth=True)
    return (_same(lan, original["lan"]) and _same(mappings, original["upnp"])
            and _same(triggers, original["triggers"]))


def _reservation_client_state(request, snapshot, device, target):
    """A recorded reservation and the client's current address are distinct observations."""
    current = device["ipAddress"]
    lan = request("/network/lan", auth=True)
    if not active_dhcp(lan) or not _same(lan["ipv4"], snapshot["lan"]["ipv4"]):
        return "unconfirmed"
    if current != target:
        dmz = request("/service/dmz", auth=True)
        forwards = request(CONTRACTS["add_static_forward"]["path"], auth=True)
        mappings = request("/service/upnp/portmapping", auth=True, allow_list=True)
        if (not _same(dmz, snapshot["dmz"]) or not _same(forwards, snapshot["forwarded"])
                or not _same(mappings, snapshot["upnp"])):
            return "unconfirmed"
    devices = request("/gateway/devices", auth=True, allow_list=True)
    key = _binding_key(device, "id")
    if not key or not isinstance(devices, list) or not all(response_ok(row) for row in devices):
        return "unconfirmed"
    related = [row for row in devices if row.get("id") == key[0] or _binding_mac(row) == key[1]
               or row.get("ipAddress") in (current, target)]
    if (len(related) != 1 or related[0].get("connected") is not True
            or _binding_key(related[0], "id") != key):
        return "unconfirmed"
    address = ip_address(related[0])
    if address == target:
        return "at_reserved_ip"
    return "at_previous_ip" if address == current else "unconfirmed"


def apply_creation(snapshot, change, firmware, request, *, confirm=False, rule_label=None):
    """One POST only after a fresh validated snapshot, then read back that table.

    Never retry, edit, delete, or auto-rollback. A failed response can still mean
    that the router persisted the request, so report an uncertain outcome.
    """
    if confirm is not True:
        raise ValueError("実験的な設定追加を明示承認してください。")
    kind = change.get("kind") if isinstance(change, dict) else None
    if kind == "add_static_forward":
        if "service_preset" in change:
            if rule_label is not None:
                raise ValueError("定義済みサービスの名前は変更できません。")
            rule_label = change["service_preset"]
        if not isinstance(rule_label, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", rule_label):
            raise ValueError("ルール名は英数字・ハイフン・下線の1〜32文字で指定してください。")
    elif rule_label is not None:
        raise ValueError("IP予約にはルール名を指定できません。")
    result = prepare(snapshot, change, firmware)
    if result["status"] != "request_draft_only":
        return dict(result, write_attempted=False, verification="not_attempted")
    if kind == "add_static_forward" and "triggers" not in snapshot:
        raise ValueError("ポートトリガー一覧の照合が必要です。")
    ip = result["lan_ipv4"]
    device = next(d for d in snapshot["devices"] if d.get("connected") is True and d.get("ipAddress") == ip)
    if kind == "reserve_ip":
        body = {"rule": {"macAddress": device["macAddress"], "ipAddress": result["request_body_preview"]["rule"]["ipAddress"],
                         "deviceId": device["id"], "deviceName": device["name"]}}
        table = "reservation"
        allowed_fields = body["rule"].keys() | {"id", "active"}
        def matches(row):
            r = body["rule"]
            return (response_ok(row) and row.get("active", True) is True
                    and _mac(row.get("macAddress")) == _mac(r["macAddress"])
                    and row.get("ipAddress") == r["ipAddress"]
                    and _same(row.get("deviceId"), r["deviceId"])
                    and ("deviceName" not in row or row["deviceName"] == r["deviceName"]))
    else:
        body = dict(result["request_body_preview"], serviceType=rule_label)
        table = "forwarded"
        allowed_fields = body.keys() | {"id"}
        def matches(row):
            return response_ok(row) and all(_same(row.get(k), v) for k, v in body.items())
    path = CONTRACTS[kind]["path"]
    result.update(write_attempted=True, network_write_enabled=True, can_apply=False,
                  request_body_preview=None, changes_applied=None)
    try:
        reply = request(path, body, auth=True)
    except RuntimeError:
        reply = None
    try:
        after = request(path, auth=True)
        # Observe the requested rule exactly once and check that earlier rules
        # and the table's global active state remain intact.
        rows = _table({table: after}, table)
        before = snapshot[table]["rules"]
        remaining = list(rows)
        for row in before:
            index = next(i for i, candidate in enumerate(remaining) if _same(candidate, row))
            remaining.pop(index)
        verified = (_valid_rule_ids(rows) and
                    _same({k: v for k, v in after.items() if k != "rules"},
                          {k: v for k, v in snapshot[table].items() if k != "rules"}) and
                    len(remaining) == 1 and remaining[0].keys() <= allowed_fields and
                    matches(remaining[0]) and
                    sum(matches(row) for row in rows) == 1)
    except (RuntimeError, ValueError, KeyError, TypeError, StopIteration, RecursionError):
        verified = False
    result.update(settings_match=verified, post_response_received=isinstance(reply, dict),
                  verification="exact_new_rule" if verified else "not_verified")
    accepted = verified and response_ok(reply)
    if kind == "reserve_ip" and accepted:
        try:
            state = _reservation_client_state(request, snapshot, device, body["rule"]["ipAddress"])
        except (RuntimeError, ValueError, RecursionError, KeyError, TypeError):
            state = "unconfirmed"
        result["reservation_client_state"] = state
        if state == "unconfirmed":
            accepted = False
            result["warnings"].append("端末の一意性、DHCP設定または転送設定を再確認できません。")
        elif state == "at_previous_ip":
            result["warnings"].append("予約は登録されましたが、端末はまだ変更前のIPを使用しています。")
    if kind == "add_static_forward":
        result.update(destination_verified=None, forwarding_context_match=None)
        if accepted:
            try:
                accepted = verify_forward_destination(request, snapshot["reservation"], ip)
                result["destination_verified"] = accepted
            except (RuntimeError, ValueError, RecursionError):
                accepted = False
            if not accepted:
                result["warnings"].append("転送先の接続端末とIP予約が送信前と一致することを確認できません。")
        if accepted:
            try:
                accepted = verify_forward_context(request, snapshot)
                result["forwarding_context_match"] = accepted
            except (RuntimeError, ValueError, RecursionError):
                accepted = False
            if not accepted:
                result["warnings"].append("LAN設定、UPnP転送またはポートトリガーの一致を確認できません。")
    if accepted:
        result.update(status="applied_readback_verified", changes_applied=True)
    else:
        result.update(status="write_outcome_uncertain")
        result["warnings"].append("適用結果を確定できません。再送せず実機設定を確認してください。")
    return result
