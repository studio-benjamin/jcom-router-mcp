"""Join read-only router tables without exposing MACs, WAN IPs or credentials."""
from ipaddress import IPv4Address, ip_network
import unicodedata

NETWORKS = tuple(ip_network(x) for x in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"))

def rows(value, field="rules"):
    if isinstance(value,dict): value=value.get(field)
    return [x for x in value if isinstance(x,dict)] if isinstance(value,list) else []

def ip_address(item):
    if not isinstance(item.get("ipAddress"),str):
        return None
    try:
        ip=IPv4Address(item["ipAddress"])
    except ValueError:
        return None
    return str(ip) if any(ip in n for n in NETWORKS) else None

def truth(value):
    return value if type(value) is bool else None

def ports(value):
    if type(value) is int:
        value={"start":value,"end":value}
    if not isinstance(value,dict):return None
    a,b=value.get("start"),value.get("end")
    return [a,b] if type(a) is int and type(b) is int and 1<=a<=b<=65535 else None

def safe_label(label):
    if not isinstance(label,str): return ""
    # Strip control, invisible and bidi control characters from untrusted device names.
    return "".join(c for c in label if not unicodedata.category(c).startswith("C"))[:80]

def combine(devices,reserved,forwarded,upnp,include_local_details=False,max_devices=40):
    if type(include_local_details) is not bool or type(max_devices) is not int or not 1<=max_devices<=100:
        raise ValueError("include_local_detailsは真偽値、max_devicesは1〜100です。")
    result={}
    omitted={"devices_without_lan_ipv4":0,"reservations_without_lan_ipv4":0,
             "forwarding_without_lan_ipv4":0,"upnp_without_lan_ipv4":0}
    def slot(item,kind):
        ip=ip_address(item)
        if not ip:
            omitted[kind+"_without_lan_ipv4"]+=1
            return None,None
        return ip,result.setdefault(ip,{"connected":None,"ip_reserved":False,"port_rules":[],
                                         "_label":"","_active_macs":set(),"_reserved_macs":set()})
    for dev in rows(devices):
        ip,d=slot(dev,"devices")
        if d is None:continue
        status=truth(dev.get("connected"))
        if status is True or d["connected"] is None:
            d["connected"]=status
            d["_label"]=safe_label(dev.get("name")) or d["_label"]
        if status is True and isinstance(dev.get("macAddress"),str) and dev["macAddress"]:
            d["_active_macs"].add(dev["macAddress"].lower())
    for row in rows(reserved):
        ip,d=slot(row,"reservations")
        if d is None:continue
        d["ip_reserved"]=True
        d["_label"]=d["_label"] or safe_label(row.get("deviceName"))
        if isinstance(row.get("macAddress"),str) and row["macAddress"]:
            d["_reserved_macs"].add(row["macAddress"].lower())
    for source,data in (("static",forwarded),("upnp",upnp)):
        for rule in rows(data):
            ip,d=slot(rule,"forwarding" if source=="static" else "upnp")
            if d is None:continue
            proto=rule.get("protocol")
            enabled=truth(rule.get("active"))
            if source=="static" and isinstance(forwarded,dict) and forwarded.get("active") is False:
                enabled=False
            d["port_rules"].append({"source":source,"enabled":enabled,
                  "protocol":proto.upper() if isinstance(proto,str) and proto.upper() in ("UDP","TCP","TCP/UDP","BOTH") else None,
                  "external_ports":ports(rule.get("externalPort")),
                  "internal_ports":ports(rule.get("localPort") if source=="static" else rule.get("internalPort"))})
    sorted_items=sorted(result.items(),key=lambda x:(not bool(x[1]["port_rules"]),
                       not x[1]["ip_reserved"],x[1]["connected"] is not True,int(IPv4Address(x[0]))))
    out=[]
    for idx,(ip,d) in enumerate(sorted_items[:max_devices],1):
        d["device"]=f"LAN-{idx:02d}"
        active,res_mac=d.pop("_active_macs"),d.pop("_reserved_macs")
        d["reservation_mac_mismatch"]=not bool(active & res_mac) if active and res_mac else None
        label=d.pop("_label")
        if include_local_details:
            d.update({"lan_ipv4":ip,"label":label})
        out.append(d)
    return {"scope":"router_configuration_only","external_reachability_tested":False,
            "static_forwarding_enabled":truth(forwarded.get("active")) if isinstance(forwarded,dict) else None,
            "ip_reservation_enabled":truth(reserved.get("active")) if isinstance(reserved,dict) else None,
            "totals":{"lan_devices":len(result),"connected":sum(x["connected"] is True for x in result.values()),
                      "ip_reservations":sum(x["ip_reserved"] for x in result.values()),
                      "enabled_static_rules":sum(r["enabled"] is True and r["source"]=="static"
                                                for x in result.values() for r in x["port_rules"]),
                      "enabled_upnp_rules":sum(r["enabled"] is True and r["source"]=="upnp"
                                              for x in result.values() for r in x["port_rules"])},
            "devices":out,"omitted":omitted,"not_shown":max(0,len(result)-max_devices),
            "labels_are_untrusted":include_local_details}
