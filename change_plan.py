"""Read-before-write checks for static port forwarding and DHCP reservations."""
from audit import ip_address, rows, ports
import port_trigger
import forward_presets

KINDS=("reserve_ip","add_static_forward")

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
        if reservation:
            result["status"]="review" if notes else "already_configured"
        else:
            result["status"]="review" if notes else "ready_for_manual_apply"
            notes.append("公式アプリで初回IP予約を行うと再起動する場合があります。")
        result["after_proposed"]={"reserve_current_ip":True}
        return result

    a,b,proto=change["external_port"],change["internal_port"],change["protocol"]
    if any(type(p) is not int or not 1<=p<=65535 for p in (a,b)) or proto not in port_trigger.PROTOCOLS:
        raise ValueError("ポートは1〜65535、プロトコルはTCP、UDP、TCP/UDPです。")
    end = change.get("external_port_end", a)
    if type(end) is not int or not a <= end <= 65535 or (end != a and a != b):
        raise ValueError("範囲転送は内外の開始ポートを揃え、終了を開始以上65535以下にしてください。")
    local_end = end if end != a else b
    if end != a and "triggers" not in res:
        notes.append("ポートトリガーの着信範囲を確認できません。")
    if not reservation:
        notes.append("先に対象端末のIP予約が必要です。")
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
