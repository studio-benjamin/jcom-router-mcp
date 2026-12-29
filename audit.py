"""Join read-only router tables without exposing MACs, WAN IPs or credentials."""
from collections import Counter
from ipaddress import IPv4Address, ip_network
import re
import unicodedata

from forward_presets import matching_preset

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

def response_ok(reply):
    return (isinstance(reply, dict) and not {"error", "errors", "errorCode", "failure"}.intersection(reply)
            and reply.get("success", True) is True)


def ports(value):
    if type(value) is int:
        value={"start":value,"end":value}
    if not response_ok(value):return None
    a,b=value.get("start"),value.get("end")
    return [a,b] if type(a) is int and type(b) is int and 1<=a<=b<=65535 else None

def safe_label(label):
    if not isinstance(label,str): return ""
    # Strip control, invisible and bidi control characters from untrusted device names.
    return "".join(c for c in label if not unicodedata.category(c).startswith("C"))[:80]

MANAGED_TARGETS = ("MANAGED_DEVICES", "MANAGED_SITES", "MANAGED_SERVICES")
DEVICE_TARGETS = ("WOL", "MAC_FILTERING", "MAC_PASSTHROUGH")
TARGET_SCREENS = ("PORT_FORWARDING", "UPNP", "RESERVED_IP", *MANAGED_TARGETS, *DEVICE_TARGETS)


def _port_rule(rule, source, active):
    proto = rule.get("protocol")
    result = {"source": source, "enabled": False if active is False else truth(rule.get("active")),
              "protocol": proto.upper() if isinstance(proto, str) and proto.upper() in ("UDP", "TCP", "TCP/UDP", "BOTH") else None,
              "external_ports": ports(rule.get("externalPort")),
              "internal_ports": ports(rule.get("localPort" if source == "static" else "internalPort"))}
    if source == "static" and result["external_ports"] == result["internal_ports"]:
        preset = matching_preset(rule.get("serviceType"), proto, result["external_ports"])
        if preset:
            result["service_preset"] = preset
    return result


def _valid_object(data):
    return (isinstance(data, dict) and "error" not in data and not data.get("errors")
            and data.get("success", True) is True)


def _target_rows(data, ip):
    if not isinstance(data, list) or any(not _valid_object(row) or not ip_address(row) for row in data):
        raise ValueError("一覧の転送先または予約先を確認できません。")
    return [row for row in data if ip_address(row) == ip]


def _binding_mac(row):
    mac = row.get("macAddress")
    if (not isinstance(mac, str) or not re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", mac)
            or mac == "00:00:00:00:00:00" or int(mac[:2], 16) & 1):
        return None
    return mac.lower()


def _binding_key(row, id_field):
    identifier, mac = row.get(id_field), _binding_mac(row)
    if type(identifier) is not int or identifier < 0 or not mac:
        return None
    return identifier, mac


RULE_TABLES = ("portforwarding_list", "reservedip_list", "upnp_portmapping_get")


def _duplicate(counts, key):
    if key is None:
        return None
    if counts[key] > 1:
        return True
    return None if counts[None] else False


def rule_table(operation, data):
    """Number destinations within this response only. Never return raw identities."""
    upnp = operation == "upnp_portmapping_get"
    reservation = operation == "reservedip_list"
    records = data if upnp else (data.get("rules") if _valid_object(data) else None)
    if not isinstance(records, list) or not all(_valid_object(row) for row in records):
        return {"format_unavailable": True}
    entries = []
    result = {"count": len(records), "entries": entries}
    if not upnp:
        result["active"] = truth(data.get("active"))
        limit = data.get("maxRules")
        result["max_rules"] = limit if type(limit) is int and limit >= len(records) else None
        ids = [row.get("id") for row in records]
        show_ids = all(type(i) is int and i >= 0 for i in ids) and len(set(ids)) == len(ids)
    if reservation:
        ips = Counter(ip_address(row) for row in records)
        macs = Counter(_binding_mac(row) for row in records)
    groups = {}
    for row in records:
        ip = ip_address(row)
        entry = {"destination_group": groups.setdefault(ip, len(groups) + 1) if ip else None,
                 "active": truth(row.get("active"))}
        if not upnp and show_ids:
            entry["rule_id"] = row["id"]
        if reservation:
            entry.update(duplicate_ip=_duplicate(ips, ip), duplicate_mac=_duplicate(macs, _binding_mac(row)))
        else:
            entry.update(_port_rule(row, "upnp" if upnp else "static", result.get("active")))
            if result.get("active") is None and entry["enabled"] is True:
                entry["enabled"] = None
        entries.append(entry)
    return result


def _binding_location(source, id_field, devices, reservations):
    """Compare by both identifiers, without returning the peer address."""
    if len(source) != 1:
        return None
    key = _binding_key(source[0], id_field)
    if key is None:
        return None
    addresses = []
    for rows, field in ((devices, "id"), (reservations, "deviceId")):
        candidates = [r for r in rows if r.get(field) == key[0]
                      or str(r.get("macAddress", "")).lower() == key[1]]
        if len(candidates) != 1 or _binding_key(candidates[0], field) != key:
            return None
        row = candidates[0]
        address = ip_address(row)
        if (not address or sum(ip_address(r) == address for r in rows) != 1
                or (field == "id" and row.get("connected") is not True)):
            return None
        addresses.append(address)
    return "same_ip" if addresses[0] == addresses[1] else "different_ip"


def forward_port_matches(table, port, protocol):
    """Filter the anonymized table without treating malformed rows as nonmatches."""
    if not response_ok(table) or ("active" in table and truth(table["active"]) is None):
        raise ValueError("転送設定を確認できません。")
    summary = rule_table("portforwarding_list", table)
    if summary.get("format_unavailable"):
        raise ValueError("転送一覧を確認できません。")
    matches = []
    for row, entry in zip(table["rules"], summary["entries"]):
        if (not response_ok(row) or not entry["protocol"] or not row["protocol"].isascii()
                or ("active" in row and entry["active"] is None)
                or not entry["external_ports"] or not entry["internal_ports"]):
            raise ValueError("転送ルールを照合できません。")
        if entry["protocol"] not in (protocol, "TCP/UDP", "BOTH"):
            continue
        sides = [side for side in ("external", "internal")
                 if entry[side + "_ports"][0] <= port <= entry[side + "_ports"][1]]
        if sides:
            matches.append(dict(entry, matched_ranges=sides))
    return {"active": summary["active"], "matches": matches}


def forward_binding(devices, table, ip):
    """Check destination identity only, without disclosing client identifiers."""
    if not response_ok(table) or type(table.get("active")) is not bool:
        return "unavailable"
    rules = table.get("rules")
    if any(not isinstance(group, list) or not all(response_ok(row) for row in group)
           for group in (devices, rules)):
        return "unavailable"
    if not table["active"]:
        return "reservation_inactive"
    clients = [row for row in devices if ip_address(row) == ip]
    reserved = [row for row in rules if ip_address(row) == ip]
    if not clients:
        return "unavailable" if any(not ip_address(row) for row in devices) else "device_not_found"
    if len(clients) != 1 or len(reserved) > 1:
        return "ambiguous"
    if clients[0].get("connected") is not True:
        return "disconnected" if clients[0].get("connected") is False else "unavailable"
    if not reserved:
        return "unavailable" if any(not ip_address(row) for row in rules) else "no_reservation"
    active = reserved[0].get("active", True)
    if active is not True:
        return "reservation_inactive" if active is False else "unavailable"
    client = _binding_key(clients[0], "id")
    reservation = _binding_key(reserved[0], "deviceId")
    if not client or not reservation:
        return "unavailable"
    if client != reservation:
        return "identity_mismatch"
    return "matched" if _binding_location(clients, "id", devices, rules) == "same_ip" else "ambiguous"


def target_summary(screen, values, ip):
    """Project only the selected IP. Missing or malformed tables are never empty matches."""
    operation = {"UPNP": "upnp_get", "PORT_FORWARDING": "portforwarding_list",
                 "RESERVED_IP": "reservedip_list"}[screen]
    table = values[operation]
    if not _valid_object(table) or type(table.get("active")) is not bool:
        raise ValueError("機能の有効状態を確認できません。")
    source = "upnp" if screen == "UPNP" else "static"
    data = values["upnp_portmapping_get"] if source == "upnp" else table.get("rules")
    matches = _target_rows(data, ip)
    result = {"feature_active": table["active"], "matching_rows": len(matches)}
    if screen != "RESERVED_IP":
        result["external_reachability_tested"] = False
        result["port_rules"] = [_port_rule(row, source, table["active"]) for row in matches]
        return result
    devices = values["devices_list"]
    lan = values["lan_get"]
    if (not isinstance(devices, list) or not all(_valid_object(d) for d in devices)
            or not _valid_object(lan) or not _valid_object(lan.get("ipv4"))):
        raise ValueError("接続端末またはLANの設定を確認できません。")
    dhcp = lan["ipv4"].get("dhcp")
    result["dhcp_active"] = truth(dhcp.get("active")) if _valid_object(dhcp) else None
    result["reservation_active"] = truth(matches[0].get("active")) if len(matches) == 1 else None
    selected = [d for d in devices if ip_address(d) == ip]
    result["connected"] = truth(selected[0].get("connected")) if len(selected) == 1 else None
    result["reserved_device_location"] = _binding_location(matches, "deviceId", devices, data)
    result["connected_device_reservation"] = _binding_location(selected, "id", devices, data)
    result["device_matches_reservation"] = None
    if len(matches) == len(selected) == 1 and result["connected"]:
        client = _binding_key(selected[0], "id")
        reserved = _binding_key(matches[0], "deviceId")
        if client and reserved and client != reserved:
            result["device_matches_reservation"] = False
        elif result["reserved_device_location"] == "same_ip":
            result["device_matches_reservation"] = True
    return result


def validate_options(include_local_details=False, max_devices=40):
    if type(include_local_details) is not bool or type(max_devices) is not int or not 1<=max_devices<=100:
        raise ValueError("include_local_detailsは真偽値、max_devicesは1〜100です。")

def combine(devices,reserved,forwarded,upnp,include_local_details=False,max_devices=40,*,upnp_active=None):
    validate_options(include_local_details, max_devices)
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
            config = forwarded if source == "static" else {"active": upnp_active}
            active = truth(config.get("active")) if _valid_object(config) else None
            entry = _port_rule(rule, source, active)
            if active is None and entry["enabled"] is True:
                entry["enabled"] = None
            d["port_rules"].append(entry)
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
            "upnp_enabled":truth(upnp_active),
            "static_forwarding_enabled":truth(forwarded.get("active")) if _valid_object(forwarded) else None,
            "ip_reservation_enabled":truth(reserved.get("active")) if isinstance(reserved,dict) else None,
            "totals":{"lan_devices":len(result),"connected":sum(x["connected"] is True for x in result.values()),
                      "ip_reservations":sum(x["ip_reserved"] for x in result.values()),
                      "enabled_static_rules":sum(r["enabled"] is True and r["source"]=="static"
                                                for x in result.values() for r in x["port_rules"]),
                      "enabled_upnp_rules":sum(r["enabled"] is True and r["source"]=="upnp"
                                              for x in result.values() for r in x["port_rules"])},
            "devices":out,"omitted":omitted,"not_shown":max(0,len(result)-max_devices),
            "labels_are_untrusted":include_local_details}
