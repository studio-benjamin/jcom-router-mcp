"""HGJ310V4 LAN form. Never request a reboot or follow an address change."""
from copy import deepcopy
from ipaddress import IPv4Address, IPv4Network

from audit import _valid_object
import supplemental_reads
import wan_connection
import wan_settings
import operation_mode
from state_snapshot import snapshot

READ = "lan_get"
ADDRESS = "change_lan_router_address"
MIGRATE = "migrate_lan_subnet"
ADDRESS_FIELDS = {ADDRESS: ("router_ipv4",), MIGRATE: ("router_ipv4", "lan_prefix", "pool_start", "pool_end")}
NARROW = "narrow_lan_subnet"
EXPAND = "expand_lan_subnet"
NARROW_POOL = "narrow_lan_subnet_and_pool"
EXPAND_POOL = "expand_lan_subnet_and_pool"
PREFIXES = {NARROW: (16, 24), NARROW_POOL: (16, 24), EXPAND: (8, 16), EXPAND_POOL: (8, 16)}
FIELDS = {**dict.fromkeys(PREFIXES, ("lan_prefix",)),
          **dict.fromkeys((NARROW_POOL, EXPAND_POOL), ("lan_prefix", "pool_start", "pool_end")),
          "set_dhcp_pool": ("pool_start", "pool_end"), "set_dhcp_lease": ("lease_minutes",),
          "set_dhcp_active": ("active",)}
PRIVATE = tuple(IPv4Network(prefix) for prefix in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def _ip(value):
    try:
        if isinstance(value, str):
            address = IPv4Address(value)
            if str(address) == value:
                return address
    except ValueError:
        pass
    raise ValueError("LAN内のIPv4アドレスを確認してください。")


def _pool(data):
    ipv4 = data.get("ipv4") if isinstance(data, dict) else None
    dhcp = ipv4.get("dhcp") if isinstance(ipv4, dict) else None
    if (not isinstance(dhcp, dict) or type(dhcp.get("active")) is not bool
            or ipv4.get("subnet") not in ("255.255.255.0", "255.255.0.0", "255.0.0.0")):
        raise ValueError("LANの配布設定を確認できません。")
    router = _ip(ipv4.get("ipAddress"))
    network = IPv4Network((router, ipv4["subnet"]), strict=False)
    start, end = _ip(dhcp.get("startIP")), _ip(dhcp.get("endIP"))
    if (not any(network.subnet_of(n) for n in PRIVATE) or router in (network.network_address, network.broadcast_address)
            or start not in network or end not in network or start <= router <= end or start > end
            or any(ip.packed[-1] in (0, 255) for ip in (start, end))):
        raise ValueError("配布範囲はルーター自身を含まないLAN内の端末用アドレスで指定してください。")
    return network, start, end


def describe(data):
    network, start, end = _pool(data)
    config = data["ipv4"]["dhcp"]
    seconds = config.get("leaseTime")
    minutes = seconds // 60 if type(seconds) is int and seconds % 60 == 0 and 300 <= seconds <= 86400 else None
    return {"active": config["active"], "lease_minutes": minutes, "prefix_length": network.prefixlen,
            "pool_start_offset": int(start) - int(network.network_address),
            "pool_end_offset": int(end) - int(network.network_address),
            "address_count": int(end) - int(start) + 1}


def pool_bindings(request, catalog, original, expected):
    network, old_start, old_end = _pool(original)
    _, start, end = _pool(expected)
    snapshots = []
    for op in ("reservedip_list", "devices_list", "portforwarding_list", "upnp_portmapping_get"):
        data = request(catalog[op]["path"], auth=True, allow_list=True)
        if op in ("reservedip_list", "portforwarding_list"):
            data = data.get("rules") if _valid_object(data) else None
        if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
            raise ValueError("予約・端末・転送の一覧を確認できません。")
        bindings = []
        for row in data:
            if op == "devices_list" and row.get("connected") is False:
                continue
            if op == "devices_list" and row.get("connected") is not True:
                raise ValueError("接続状態が不明な端末があります。")
            ip = _ip(row.get("ipAddress"))
            if ip not in network:
                raise ValueError("一覧に別のネットワークの端末が含まれています。")
            inside = start <= ip <= end
            if op == "reservedip_list":
                if not inside:
                    raise ValueError("既存のIP予約が配布範囲から外れます。")
            elif inside != (old_start <= ip <= old_end):
                raise ValueError("接続端末または転送先が配布範囲の境界をまたぎます。")
            bindings.append([int(ip), row.get("id"), row.get("deviceId"), row.get("macAddress")])
        snapshots.append(bindings)
    return snapshots


def _valid_response(data):
    return _valid_object(data) and not {"errors", "errorCode", "failure"}.intersection(data)


def _expansion_routes(request, catalog, expected, network, impact):
    overview = request(catalog["wan_get"]["path"], auth=True)
    status, config = wan_connection.state(overview)
    row = overview["interfaces"][0]
    wan = request(wan_settings.WAN, auth=True)
    v4 = wan.get("ipv4") if isinstance(wan, dict) else None
    # Dynamic WAN may retain stale static fields. Never treat them as lease data.
    if (impact is not None and _valid_response(wan) and wan.get("connectionType") == "dynamic"
            and row.get("connectionType") == "dynamic" and status["ipv4"] == "connected"
            and _valid_response(overview) and _valid_response(row)
            and wan_settings.ipv4_summary(wan)["ipv4_active"]
            and ("ipv4" not in row or snapshot(row["ipv4"]) == snapshot(v4))):
        impact["blocked_by"].append("dynamic_wan_lease_unverified")
    elif (status["ipv4"] != "connected" or not isinstance(v4, dict)
            or type(wan.get("id")) is not int or wan["id"] != 0 or wan.get("switchMode") != "router"
            or wan.get("connectionType") != "static" or v4.get("active") is not True
            or not all(_valid_response(item) for item in (overview, row, wan, v4))
            or not {"address", "subnet", "gateway", "dnsServer1", "dnsServer2"} <= v4.keys()
            or v4.get("dnsAuto") is not False):
        raise ValueError("接続中の単一WANと固定IPv4・DNS設定を確認できません。")
    elif (row.get("connectionType", "static") != "static"
            or ("ipv4" in row and snapshot(row["ipv4"]) != snapshot(v4))):
        raise ValueError("WANの一覧と個別設定が一致しません。")
    else:
        wan_settings._validate_static(v4, expected)
        for key in ("dnsServer1", "dnsServer2"):
            if key == "dnsServer2" and v4[key] in ("", "0.0.0.0"):
                continue
            if wan_settings._address(v4[key]) in network:
                raise ValueError("拡大後のLANにWAN側のDNSサーバーが含まれます。")
    operation = "staticroute_list"
    routes = request(supplemental_reads.READS[operation][1], auth=True)
    if (not _valid_response(routes)
            or supplemental_reads._summary(operation, routes, strict=True)["rule_count"]):
        raise ValueError("静的IPv4経路がある場合はLANを拡大できません。")
    return snapshot([status, config, wan, routes])


def _review(kind, before, after, impact, warnings):
    return dict(kind=kind, status="review", before=before, after_proposed=after, impact=impact,
                changes_applied=False, write_attempted=False, can_apply=False, write_verified_on_device=False,
                warnings=warnings + ["比較のみです。WANとの重複や関連設定の移行を確認できないため送信しません。"
                                     "予約・転送の変更や削除も行いません。"])


def subnet_bindings(request, catalog, expected, kind, original, *, impact=None):
    network, start, end = _pool(expected)
    router = _ip(expected["ipv4"]["ipAddress"])
    if start.packed[-1] < router.packed[-1] < end.packed[-1]:
        raise ValueError("管理画面のLANアドレス末尾と配布範囲の条件を満たしません。")
    records = {}
    if kind == NARROW_POOL:
        _, old_start, old_end = _pool(original)
        if not old_start <= start <= end <= old_end or (start, end) == (old_start, old_end):
            raise ValueError("現在の配布範囲の内側に縮小してください。")
    if kind == EXPAND_POOL:
        _, old_start, old_end = _pool(original)
        if not start <= old_start <= old_end <= end or (start, end) == (old_start, old_end):
            raise ValueError("現在の配布範囲をすべて含む、より広い範囲を指定してください。")
    if kind in (EXPAND, EXPAND_POOL, MIGRATE):
        records["routing"] = _expansion_routes(request, catalog, expected, network, impact)
        # A stale host outside the current subnet must not become local by accident.
        network, old_start, old_end = _pool(original)
    for op in ("qmode_get", "dmz_get", "reservedip_list", "devices_list",
               "portforwarding_list", "upnp_portmapping_get"):
        data = request(catalog[op]["path"], auth=True, allow_list=True)
        if isinstance(data, dict) and not _valid_response(data):
            raise ValueError("LANの関連設定を確認できません。")
        records[op] = data
        if op in ("qmode_get", "dmz_get"):
            if not isinstance(data, dict) or (not operation_mode.standalone_router(data) if op == "qmode_get"
                                              else data.get("active") is not False):
                raise ValueError("ルーターモードでDMZが無効な場合だけ変更できます。")
            continue
        if op in ("reservedip_list", "portforwarding_list"):
            data = data.get("rules") if _valid_object(data) else None
        if not isinstance(data, list) or not all(_valid_response(row) for row in data):
            raise ValueError("LANの関連一覧が不明です。")
        if kind == MIGRATE and impact is not None:
            counts = impact.setdefault("row_counts", {})
            counts[op] = len(data)
            if op == "devices_list":
                counts["outside_current_pool"] = sum(
                    not old_start <= _ip(row.get("ipAddress")) <= old_end for row in data)
                if counts["outside_current_pool"]:
                    impact["blocked_by"].append("devices_outside_current_pool")
            elif data:
                impact["blocked_by"].append(op)
                continue
        if kind == MIGRATE and op != "devices_list" and data:
            raise ValueError("予約・常設転送・UPnP転送が残っているため移行できません。")
        for row in data:
            ip = _ip(row.get("ipAddress") if isinstance(row, dict) else None)
            if kind == MIGRATE and impact is None and not old_start <= ip <= old_end:
                raise ValueError("現在の配布範囲外の端末があるため移行できません。")
            if kind == EXPAND_POOL and start <= ip <= end and not old_start <= ip <= old_end:
                raise ValueError("新たに配布する範囲に端末・予約・転送先が含まれています。")
            if kind == NARROW_POOL and old_start <= ip <= old_end and not start <= ip <= end:
                raise ValueError("既存の端末・予約・転送先が配布範囲から外れます。")
            if (ip not in network or ip in (network.network_address, network.broadcast_address, router)
                    or (op == "reservedip_list" and not start <= ip <= end)):
                raise ValueError("端末・予約・転送先が変更後の利用可能範囲から外れます。")
    return snapshot(records)


def _lan_form(request, catalog):
    path = catalog[READ]["path"]
    original = request(path, auth=True)
    if not _valid_response(original):
        raise ValueError("LAN設定の取得に失敗しました。")
    before = describe(original)
    ipv4 = original["ipv4"]
    if (set(ipv4) != {"ipAddress", "subnet", "dhcp"}
            or set(ipv4["dhcp"]) != {"active", "startIP", "endIP", "leaseTime"}
            or before["lease_minutes"] is None):
        raise ValueError("IPv4の送信形式またはリース時間が不明です。")
    return path, original, before


def _validate_pool_range(start, end):
    # Mirror both octet checks used by the LAN form.
    if (any(a > b for a, b in zip(start.packed, end.packed))
            or (start.packed[2] == end.packed[2] and end.packed[3] - start.packed[3] < 32)):
        raise ValueError("管理画面の配布範囲条件を満たしません。同じ第3オクテットでは末尾の差が32以上必要です。")


def preview_address(request, catalog, change, capture):
    path, original, before = _lan_form(request, catalog)
    network, start, end = _pool(original)
    old = _ip(original["ipv4"]["ipAddress"])
    target = _ip(change["router_ipv4"])
    kind = change["kind"]
    expected = deepcopy(original)
    expected["ipv4"]["ipAddress"] = str(target)
    if not before["active"] or target.packed[-1] in (0, 255):
        raise ValueError("DHCP有効時に末尾0・255以外のアドレスを指定してください。")
    if kind == MIGRATE:
        prefix = change["lan_prefix"]
        if type(prefix) is not int or prefix not in (8, 16, 24) or (target.packed[0] == 192 and prefix != 24):
            raise ValueError("管理画面で選択可能な移行先のプレフィックス長を指定してください。")
        expected["ipv4"]["subnet"] = str(IPv4Network((0, prefix)).netmask)
        expected["ipv4"]["dhcp"].update(startIP=change["pool_start"], endIP=change["pool_end"])
        destination, new_start, new_end = _pool(expected)
        if network.overlaps(destination):
            raise ValueError("現在のLANと重ならない別のサブネットを指定してください。")
        _validate_pool_range(new_start, new_end)
    elif target == old or target not in network or start <= target <= end:
        raise ValueError("同一LAN内で配布範囲外の別の端末用アドレスを指定してください。")
    impact = {"blocked_by": []}
    bindings = subnet_bindings(request, catalog, expected, kind, original, impact=impact)
    if capture is not None and not impact["blocked_by"]:
        capture.update(endpoint=path, method="PUT", lan_original=original, original=snapshot([original, bindings]),
                       expected=snapshot([expected, bindings]), lan_payload={"ipv4": expected["ipv4"], "ipv6": None})
    before["router_offset"] = int(old) - int(network.network_address)
    after = describe(expected)
    after["router_offset"] = int(target) - int(_pool(expected)[0].network_address)
    warnings = []
    if kind == MIGRATE:
        after["subnet_changed"] = True
        warnings.append("LANと配布範囲が変わり、端末の再接続や固定IPの再設定が必要です。VPNや上流網との重複を確認してください。")
    if impact["blocked_by"]:
        return _review(kind, before, after, impact, warnings)
    return dict(kind=kind, status="preview_only", before=before, after_proposed=after,
                write_attempted=False, changes_applied=False, can_apply=False, write_verified_on_device=False,
                warnings=warnings + ["管理接続が切れる可能性があります。一覧外の固定IPとの重複と現地での復旧手段を確認してください。",
                          "管理画面では保存後に再起動を要求します。この操作は再起動も新アドレスへの接続も行いません。"])


def execute_address(request, catalog, plan, result, captured, same_device):
    result.update(status="write_outcome_uncertain", write_attempted=True, changes_applied=None,
                  write_response_received=False, settings_match=None, restart_requested=False,
                  new_address_verified=False)
    accepted = False
    try:
        reply = request(plan.path, captured["lan_payload"], auth=True, method="PUT")
        result["write_response_received"] = True
        accepted = _valid_object(reply) and not {"errorCode", "failure"}.intersection(reply)
    except (RuntimeError, ValueError):
        pass
    try:
        if same_device(request(catalog["about"]["path"], auth=True)):
            actual = request(plan.path, auth=True)
            bindings = subnet_bindings(request, catalog, actual, result["kind"], captured["lan_original"])
            result["settings_match"] = snapshot([actual, bindings]) == plan.expected
    except (RuntimeError, ValueError, RecursionError):
        pass
    if accepted and result["settings_match"]:
        result.update(status="applied_readback_verified", changes_applied=True)
    else:
        result["warnings"].append("保存結果は不明です。再送せず現地で管理画面を確認してください。")
    return result


def preview(request, catalog, change, capture):
    kind = change["kind"]
    if kind == "set_dhcp_pool":
        if not {"kind"} < change.keys() <= {"kind", *FIELDS[kind]}:
            raise ValueError("配布範囲の開始・終了の少なくとも一方を指定してください。")
    elif set(change) != {"kind", *FIELDS[kind]}:
        raise ValueError("DHCP操作に対応する引数だけを指定してください。")
    path, original, before = _lan_form(request, catalog)
    ipv4 = original["ipv4"]
    expected = deepcopy(original)
    config = expected["ipv4"]["dhcp"]
    warnings = ["端末の再接続やリース更新時に通信が切れる可能性があります。"]
    if kind == "set_dhcp_active":
        if type(change["active"]) is not bool:
            raise ValueError("DHCPの有効状態を指定してください。")
        config["active"] = change["active"]
        warnings.append("他のDHCPサーバーの有無と無効化後の接続手段を確認してください。")
    elif not before["active"]:
        raise ValueError("DHCPが無効なため配布条件を変更できません。")
    elif kind in PREFIXES:
        prefix = change["lan_prefix"]
        if type(prefix) is not int or prefix not in PREFIXES[kind]:
            raise ValueError("操作に対応したLANプレフィックス長を指定してください。")
        if kind in (NARROW, NARROW_POOL) and prefix <= before["prefix_length"]:
            raise ValueError("現在より狭い /16 または /24 を指定してください。")
        if kind in (NARROW_POOL, EXPAND_POOL):
            config.update(startIP=change["pool_start"], endIP=change["pool_end"])
        if kind == NARROW_POOL:
            warnings.append("サブネットとDHCP配布範囲を同時に縮小します。配布可能なアドレス数が減ります。")
        if kind == EXPAND_POOL:
            warnings.append("DHCP配布範囲も広げます。新しい配布範囲に一覧外の固定IP端末がないことを確認してください。")
        if kind in (EXPAND, EXPAND_POOL):
            first = _ip(ipv4["ipAddress"]).packed[0]
            if first != 10 and not (first == 172 and prefix == 16):
                raise ValueError("管理画面で選択できないサブネットです。")
            if prefix >= before["prefix_length"]:
                raise ValueError("現在より広い /8 または /16 を指定してください。")
            warnings.append("拡大範囲への通信がLAN側に向かいます。VPNや上流の社内網と重複しないことを確認してください。")
        expected["ipv4"]["subnet"] = str(IPv4Network((0, prefix)).netmask)
        warnings.append("一覧にない固定IP端末や古いリースの端末と通信できなくなる場合があります。"
                        "管理端末の接続と復旧手段を確認してください。再起動要求は送りません。")
    elif kind == "set_dhcp_lease":
        minutes = change["lease_minutes"]
        if type(minutes) is not int or not 5 <= minutes <= 1440:
            raise ValueError("リース時間は5〜1440分の整数です。")
        config["leaseTime"] = minutes * 60
    else:
        config.update(startIP=change.get("pool_start", config["startIP"]),
                      endIP=change.get("pool_end", config["endIP"]))
    after = describe(expected)
    identity = []
    if after != before and after["active"] and kind != "set_dhcp_lease":
        _, start, end = _pool(expected)
        _validate_pool_range(start, end)
        if kind in PREFIXES:
            impact = {"blocked_by": []}
            identity = subnet_bindings(request, catalog, expected, kind, original, impact=impact)
            if impact["blocked_by"]:
                return _review(kind, before, after, impact, warnings)
        else:
            identity = pool_bindings(request, catalog, original, expected)
            warnings.append("一覧にない固定IP端末との競合は判定できません。")
    if capture is not None:
        capture.update(endpoint=path, method="PUT", body={"ipv4": deepcopy(expected["ipv4"]), "ipv6": None},
                       original=original, expected=expected, identity=identity)
    return {"kind": kind, "before": before, "after_proposed": after,
            "status": "already_configured" if before == after else "preview_only", "warnings": warnings,
            "changes_applied": False, "write_attempted": False, "can_apply": False, "write_verified_on_device": False}
