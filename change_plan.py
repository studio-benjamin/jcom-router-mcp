"""Read-before-write checks for static port forwarding and DHCP reservations."""
from ipaddress import IPv4Address, IPv4Network

from audit import _binding_key, _binding_location, _binding_mac, ip_address, rows, ports
import port_trigger
import forward_presets

KINDS=("reserve_ip","add_static_forward")


def active_dhcp(data):
    for key in ("ipv4", "dhcp", None):
        if (not isinstance(data, dict) or {"error", "errors", "errorCode", "failure"}.intersection(data)
                or data.get("success", True) is not True):
            return False
        if key:
            data = data.get(key)
    return data.get("active") is True


def _reservation_target(res, current, target, devices):
    """Check both addresses before moving a connected client to an unused lease."""
    if not ip_address({"ipAddress": target}):
        raise ValueError("予約先にはLAN内のIPv4を指定してください。")
    try:
        lan = res["lan"]["ipv4"]
        router = IPv4Address(lan["ipAddress"])
        network = IPv4Network(f"{router}/{lan['subnet']}", strict=False)
        dhcp = lan["dhcp"]
        first, last = IPv4Address(dhcp["startIP"]), IPv4Address(dhcp["endIP"])
        address = IPv4Address(target)
        valid = (all(isinstance(v, str) for v in (lan["ipAddress"], lan["subnet"], dhcp["startIP"], dhcp["endIP"]))
                 and active_dhcp(res["lan"]) and first in network and last in network
                 and first <= address <= last and address not in (router, network.network_address, network.broadcast_address)
                 and IPv4Address(current) in network and address.packed[:3] == router.packed[:3]
                 and 1 <= address.packed[3] <= 254)
    except (ValueError, TypeError, KeyError):
        valid = False
    if not valid:
        return "有効なDHCP配布範囲と管理画面で指定できる予約先を確認してください。"
    if len(devices) != 1:
        return "現在の端末を一意に確認できません。"
    client = devices[0]
    key = _binding_key(client, "id")
    if key is None:
        return "現在の端末の識別情報が不明です。"
    device_id, mac = key
    for row in rows(res["devices"]) + rows(res["reservation"]):
        if row.get("success", True) is not True or {"error", "errors", "errorCode", "failure"}.intersection(row):
            return "端末または予約の取得結果にエラーがあります。"
    if current == target:
        # A reservation at the existing address does not move any traffic.
        entries = rows(res["devices"])
        if (sum(r.get("ipAddress") == current for r in entries) != 1
                or sum(r.get("id") == device_id for r in entries) != 1
                or sum(_binding_mac(r) == mac for r in entries) != 1):
            return "現在のIP、端末ID、MACアドレスを一意に確認できません。"
        for entry in rows(res["reservation"]):
            if (entry.get("ipAddress") == current or entry.get("deviceId") == device_id
                    or _binding_mac(entry) == mac):
                if (entry.get("ipAddress") != current or _binding_mac(entry) != mac
                        or ("deviceId" in entry and _binding_key(entry, "deviceId") != key)):
                    return "現在の端末と既存予約の識別情報が一致しません。"
        return None
    for table in (res.get("reservation"), res.get("forwarded"), res.get("dmz")):
        if (not isinstance(table, dict) or "error" in table or table.get("errors")
                or table.get("success", True) is not True or type(table.get("active")) is not bool):
            return "予約・転送・DMZの設定を確認できません。"
    for entries in (res["reservation"].get("rules"), res["forwarded"].get("rules"), res["devices"], res["upnp"]):
        if not isinstance(entries, list) or any(not isinstance(entry, dict) for entry in entries):
            return "既存予約・転送・端末の一覧を確認できません。"
    dmz = res["dmz"]
    if dmz["active"] and (not ip_address({"ipAddress": dmz.get("destination")})
                          or dmz["destination"] in (current, target)):
        return "現在のIPまたは予約先のDMZ設定を確認してください。"
    for entry in rows(res["devices"]):
        if entry is client:
            continue
        if (not ip_address(entry) or entry.get("ipAddress") in (current, target) or entry.get("id") == client["id"]
                or str(entry.get("macAddress", "")).lower() == mac.lower()):
            return "接続端末一覧に重複または使用中のIPがあります。"
    for entry in rows(res["reservation"]):
        if (not ip_address(entry) or entry["ipAddress"] in (current, target)
                or entry.get("deviceId") == client["id"] or str(entry.get("macAddress", "")).lower() == mac.lower()):
            return "既存の予約があります。新規追加では変更できません。"
    for entry in rows(res["forwarded"]) + rows(res["upnp"]):
        if not ip_address(entry) or entry["ipAddress"] in (current, target):
            return "現在のIPまたは予約先に常設転送・UPnPの依存関係がある可能性があります。"
    return None


def forward_ports(change):
    a, b, proto = change["external_port"], change["internal_port"], change["protocol"]
    if any(type(p) is not int or not 1 <= p <= 65535 for p in (a, b)) or proto not in port_trigger.PROTOCOLS:
        raise ValueError("ポートは1〜65535、プロトコルはTCP、UDP、TCP/UDPです。")
    end = change.get("external_port_end", a)
    if type(end) is not int or not a <= end <= 65535 or (end != a and a != b):
        raise ValueError("範囲転送は内外の開始ポートを揃え、終了を開始以上65535以下にしてください。")
    local_end = end if end != a else b
    return a, b, proto, end, local_end


def preview(res, change):
    if not isinstance(change, dict) or change.get("kind") not in KINDS:
        raise ValueError("変更種類は reserve_ip / add_static_forward のいずれかです。")
    if "service_preset" in change:
        expanded = forward_presets.expand(change)
        result = preview(res, expanded)
        result["after_proposed"]["service_preset"] = change["service_preset"]
        if result["status"] == "ready_for_manual_apply":
            forward_presets.ensure_unique(rows(res["forwarded"]), change["service_preset"])
        return result
    kind=change["kind"]
    expected={"kind","lan_ipv4"}|({"external_port","internal_port","protocol"} if kind=="add_static_forward" else set())
    if kind == "reserve_ip" and "reserved_ipv4" in change:
        expected.add("reserved_ipv4")
    if kind == "add_static_forward" and "external_port_end" in change:
        expected.add("external_port_end")
    if set(change)!=expected:
        raise ValueError("変更の引数が足りないか、余分な引数があります。")
    ip=ip_address({"ipAddress":change["lan_ipv4"]})
    if ip is None:
        raise ValueError("対象端末のLAN内IPv4を指定してください。")
    devs=[d for d in rows(res["devices"]) if d.get("ipAddress")==ip and d.get("connected") is True]
    reservation=[r for r in rows(res["reservation"]) if r.get("ipAddress")==ip]
    found={"connected_devices":len(devs),"existing_ip_reservations":len(reservation)}
    notes=[]
    if (len(devs)==1 and len(reservation)==1 and
       isinstance(devs[0].get("macAddress"),str) and isinstance(reservation[0].get("macAddress"),str)
       and devs[0]["macAddress"].lower()!=reservation[0]["macAddress"].lower()):
        notes.append("IP予約の端末と、現在そのIPを使用中の端末が一致しません。")
    if res["reservation"].get("active") is False:
        notes.append("IP予約全体が無効です。")
    if len(devs)!=1:
        notes.append("対象IPで接続中の端末を1台に確定できません。")
    result={"changes_applied":False,"operation":kind,"lan_ipv4":ip,"before":found,
            "status":"review","warnings":notes}
    if kind=="reserve_ip":
        target = change.get("reserved_ipv4", ip)
        blocker = _reservation_target(res, ip, target, devs)
        if blocker:
            notes.append(blocker)
        if reservation:
            result["status"]="review" if notes else "already_configured"
        else:
            result["status"]="review" if notes else "ready_for_manual_apply"
            notes.append("公式アプリで初回IP予約を行うと再起動する場合があります。")
        result["after_proposed"]={"reserve_current_ip":target == ip}
        if target != ip:
            result["after_proposed"]["reserved_ipv4"] = target
        return result

    a, b, proto, end, local_end = forward_ports(change)
    if end != a and "triggers" not in res:
        notes.append("ポートトリガーの着信範囲を確認できません。")
    if not reservation:
        notes.append("先に対象端末のIP予約が必要です。")
    else:
        devices, reservations = rows(res["devices"]), rows(res["reservation"])
        if (_binding_location(devs, "id", devices, reservations) != "same_ip"
                or len(reservation) != 1 or reservation[0].get("active", True) is not True
                or any(row.get("success", True) is not True
                       or {"error", "errors", "errorCode", "failure"}.intersection(row)
                       for row in devices + reservations)):
            notes.append("転送先のIP・端末ID・MACアドレスを接続端末と有効な予約で一意に照合できません。")
    if res["forwarded"].get("active") is False:
        notes.append("常設ポート転送全体が無効です。")
    conflicts=[]
    exact_count=0
    for origin,table in (("static",res["forwarded"]),("upnp",res["upnp"])):
        for rule in rows(table):
            ext=ports(rule.get("externalPort"))
            if ext is None or ext[1] < a or end < ext[0]:
                continue
            known=str(rule.get("protocol") or "").upper()
            if known in ("TCP","UDP") and proto in ("TCP","UDP") and known!=proto:
                continue
            dst=ports(rule.get("localPort") if origin=="static" else rule.get("internalPort"))
            if (origin=="static" and rule.get("ipAddress")==ip and ext==[a,end]
                and dst==[b,local_end] and known==proto and rule.get("active") is True):
                exact_count+=1
            else:
                conflicts.append({"source":origin,"protocol":known if known in ("TCP","UDP","TCP/UDP","BOTH") else None,
                                  "external_range":ext,"active":rule.get("active") is True})
    if "triggers" in res:
        for trigger in port_trigger.describe(res["triggers"])["entries"]:
            incoming = trigger["forward"]
            if port_trigger.overlaps(incoming, {"start": a, "end": end, "protocol": proto}):
                conflicts.append({"source": "trigger", "protocol": incoming["protocol"],
                                  "external_range": [incoming["start"], incoming["end"]],
                                  "active": trigger["active"]})
    if conflicts or exact_count>1:
        notes.append("外部ポートが既存設定と重複しています。上書きしないでください。")
    result["status"]= "review" if notes else ("already_configured" if exact_count else "ready_for_manual_apply")
    result["before"].update({"matching_static_rules":exact_count,"conflicting_rules":conflicts})
    result["after_proposed"]={"protocol":proto,"external_port":a,"internal_port":b}
    if end != a:
        result["after_proposed"].update(external_port_end=end, internal_port_end=end, port_count=end-a+1)
    return result
