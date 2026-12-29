"""Explicit single-operation GETs from the 2.1.5 shared frontend, not device-verified."""

# These wrappers exist in the shared code. Firmware support and menu visibility vary.
# Never include them in automatic diagnostic or screen reads.
READS = {
    "powersave_mode_get": ("system", "/gateway/powersave"),
    "eco_get": ("system", "/gateway/eco"),
    "deactivation_get": ("wifi", "/wifi/deactivation"),
    "webaccess_get": ("wifi", "/wifi/webaccess"),
    "easymesh_get": ("wifi", "/wifi/easymesh"),
    "staticroute_list": ("rules", "/service/staticRoute"),
    "staticroute_ipv6_list": ("rules", "/service/staticRouteIpv6"),
    "access_control_ipv4_get": ("security", "/security/accessControl?filter=ipv4"),
    "access_control_ipv6_get": ("security", "/security/accessControl?filter=ipv6"),
    "ftp_get": ("media_qos", "/mediashare/ftp2"),
    "samba_get": ("media_qos", "/mediashare/samba2"),
    "dlna_get": ("media_qos", "/mediashare/dlna2"),
    "webdav_get": ("media_qos", "/mediashare/webdav2"),
    "torrent_get": ("media_qos", "/mediashare/torrent2"),
    "timemachine_get": ("media_qos", "/mediashare/timemachine2"),
}
FAMILIES = {"access_control_ipv4_get": "ipv4", "access_control_ipv6_get": "ipv6"}
TABLES = {"staticroute_list", "staticroute_ipv6_list", "deactivation_get", *FAMILIES}


def _check(data):
    if (not isinstance(data, dict) or data.get("error") or data.get("errors")
            or data.get("success", True) is not True):
        raise ValueError("照会結果が不明です。")


def _summary(operation, data):
    # Project only known scalar types and derived counts. Never return arbitrary
    # property names, usernames, paths, IPs, device IDs or configuration values.
    if operation in FAMILIES:
        _check(data)
        data = data.get(FAMILIES[operation])
        _check(data)
    if isinstance(data, list) and operation in TABLES:
        data = {"rules": data}
    _check(data)
    result = {}
    if "active" in data:
        if type(data["active"]) is not bool:
            raise ValueError
        result["active"] = data["active"]
    if operation in TABLES and ("rules" in data or operation in FAMILIES):
        rows = data.get("rules")
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ValueError
        result["rule_count"] = len(rows)
        if rows and all(type(row.get("active")) is bool for row in rows):
            result["active_rule_count"] = sum(row["active"] for row in rows)
    if not result:
        raise ValueError
    return result


def read(request, operation, firmware):
    if firmware != "2.1.5" or operation not in READS:
        raise ValueError("追加照会は2.1.5の対応操作だけに限定しています。")
    category, path = READS[operation]
    result = {"operation": operation, "category": category, "status": "experimental_read",
              "device_verified": False, "changes_applied": False,
              "note": "共通画面コードの固定GETです。実機対応は未確認です。取得不能は無効や0件を意味しません。"}
    try:
        data = request(path, auth=True, allow_list=operation in TABLES)
        result["settings"] = _summary(operation, data)
    except (RuntimeError, ValueError):
        result.update(settings={}, unavailable=[operation])
    return result
