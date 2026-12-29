"""Fixed service choices from the HGJ310V4 2.1.5 forwarding dialog."""
PRESETS = {
    "HTTP": (80, 80, "TCP"), "HTTPS": (443, 443, "TCP"),
    "FTP": (20, 21, "TCP"), "TFTP": (69, 69, "UDP"),
    "SMTP": (25, 25, "TCP"), "POP3": (110, 110, "TCP"),
    "NNTP": (119, 119, "TCP"), "Telnet": (23, 23, "TCP"),
    "IRC": (194, 194, "TCP"), "SNMP": (161, 162, "UDP"),
    "Finger": (79, 79, "TCP"), "Gopher": (70, 70, "TCP"),
    "LDAP": (389, 389, "TCP"), "UUCP": (540, 540, "TCP"),
    "RDP": (3389, 3389, "TCP"),
}


def matching_preset(label, protocol, port_range):
    """Return a fixed catalog name only for an exact service definition."""
    if not isinstance(protocol, str) or not protocol.isascii():
        return None
    for name, (start, end, transport) in PRESETS.items():
        if label == name and protocol.upper() == transport and port_range == [start, end]:
            return name
    return None


def expand(change):
    if set(change) != {"kind", "lan_ipv4", "service_preset"} or change["kind"] != "add_static_forward":
        raise ValueError("定義済みサービスと手入力のポート・プロトコル・名前は併用できません。")
    name = change["service_preset"]
    if not isinstance(name, str) or name not in PRESETS:
        raise ValueError("管理画面にある定義済みサービスを選んでください。")
    start, end, protocol = PRESETS[name]
    return dict(kind="add_static_forward", lan_ipv4=change["lan_ipv4"], external_port=start,
                internal_port=start, external_port_end=end, protocol=protocol)


def ensure_unique(rows, name, selected=None):
    if any(not isinstance(row.get("serviceType"), str) or
           (row is not selected and row["serviceType"].strip().casefold() == name.casefold())
           for row in rows):
        raise ValueError("既存のルール名と重複するか、名前を照合できません。")
