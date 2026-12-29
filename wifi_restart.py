"""Standalone radio restart requests, never chained to a configuration change."""
from connected_devices import connection_snapshot, summarize_connections
import operation_mode
from state_snapshot import snapshot
from wireless import air_mode_summary, interfaces, guests, valid_record
import wps

ONE = "restart_wifi_interface"
ALL = "restart_wifi_all"
ACTIONS = (ONE, ALL)


def radio_state(request, catalog, *, ssid_lists=None):
    def get(path):
        data = request(path, auth=True)
        if not valid_record(data):
            raise ValueError("無線の状態が不明です。")
        return data

    bands = interfaces(get(catalog["interface_get"]["path"]))
    mode = get(catalog["qmode_get"]["path"])
    if not operation_mode.standalone_router(mode):
        raise ValueError("ルーターモードでのみ無線操作に対応します。")
    pairing = wps.describe(get(catalog["wps_get"]["path"]))
    if pairing["status"] == "in_progress":
        raise ValueError("WPS受付中は無線操作ができません。")
    overview, records = [], []
    for index, band in enumerate(bands):
        radio = get(f"/wifi/{index}/radio")
        if type(radio.get("active")) is not bool:
            raise ValueError("無線の有効状態が不明です。")
        rows = request(f"/wifi/{index}/ssid", auth=True, allow_list=True)
        guests(rows)
        if not any(row["index"] == 0 for row in rows):
            raise ValueError("メインSSIDを確認できません。")
        if ssid_lists is not None:
            ssid_lists.append(rows)
        overview.append({"interface_id": index, "band": band, "active": radio["active"],
                         **air_mode_summary(radio, band)})
        records.append({"radio": snapshot(radio), "ssid": snapshot(rows)})
    return overview, {"context": snapshot([bands, mode, pairing]), "records": records}


def ssid_impact(overview, lists, indices):
    if any(index >= len(overview) for index in indices):
        raise ValueError("指定の帯域を確認できません。")
    targets = []
    for index in indices:
        rows = lists[index]
        primary = next(row for row in rows if row["index"] == 0)
        if primary["type"] != "primary" or type(primary.get("active")) is not bool:
            raise ValueError("メインSSIDの種類または有効状態が不明です。")
        selected = guests(rows)
        targets.append(dict(overview[index], primary_active=primary["active"],
                            active_guest_indices=[row["ssid_index"] for row in selected if row["active"]],
                            other_ssid_count=len(rows) - len(selected) - 1))
    return targets


def _connected_rows(request, catalog, overview, targets, capture=None):
    try:
        rows = request(catalog["devices_list"]["path"], auth=True, allow_list=True)
    except (RuntimeError, ValueError):
        return None
    summary = summarize_connections(rows)
    if summary.get("format_unavailable"):
        return None
    if capture is not None:
        capture["members"] = connection_snapshot(rows, [target["band"] for target in targets])
    groups = summary["connected_by_network"]
    by_band = {}
    for radio in overview:
        band = radio["band"]
        by_band[band] = {kind: groups.get(f"{kind}_{band}", 0) for kind in ("primary", "guest", "unknown")}
    matched = sum(sum(counts.values()) for counts in by_band.values())
    return {"selected": [{"interface_id": target["interface_id"], **by_band[target["band"]]}
                         for target in targets],
            "unmatched_connected": summary["connected"] - groups.get("wired", 0) - matched,
            "unknown_status": summary["unknown_status"]}


def selection_impact(request, catalog, indices):
    """Read-only projection of individually selected radios, never a batch action."""
    lists = []
    overview, _ = radio_state(request, catalog, ssid_lists=lists)
    targets = ssid_impact(overview, lists, indices)
    return {"targets": targets, "unselected_interface_ids": [
                row["interface_id"] for row in overview if row["interface_id"] not in indices],
            "connected_rows": _connected_rows(request, catalog, overview, targets),
            "all_selected": len(targets) == len(overview),
            "write_attempted": False, "can_apply": False,
            "note": "接続中の一覧行を帯域名の完全一致で集計します。実際の切断や復旧は判定できません。再起動は行いません。"}


def preview(request, catalog, change, capture):
    single = change["kind"] == ONE
    index = change.get("interface_id")
    if (set(change) != ({"kind", "interface_id"} if single else {"kind"})
            or single and (type(index) is not int or index not in range(3))):
        raise ValueError("単一帯域のときだけ無線インターフェース番号を指定してください。")
    lists = []
    overview, original = radio_state(request, catalog, ssid_lists=lists)
    targets = ssid_impact(overview, lists, [index] if single else range(len(overview)))
    if not any(row["active"] for row in targets):
        raise ValueError("対象の有効な無線インターフェースを確認できません。")
    clients = {}
    connected = _connected_rows(request, catalog, overview, targets, clients)
    if capture is not None:
        capture.update(endpoint=f"/wifi/{index}/restart" if single else "/wifi/all/restart",
                       original=original, connection_summary=snapshot([connected, clients]))
    return {"kind": change["kind"], "before": {"interfaces": overview, "connected_rows": connected},
            "after_proposed": {"restart_interfaces": targets}, "status": "preview_only",
            "write_attempted": False, "changes_applied": False, "can_apply": False,
            "write_verified_on_device": False, "restart_verified": False,
            "warnings": ["対象のWi-Fi接続が切断され、管理画面との通信も途切れる可能性があります。"
                         "有線接続から操作してください。ルーター本体の再起動や初期化は行いません。"]}


def execute(request, catalog, plan, result):
    result.update(status="wifi_restart_uncertain", write_attempted=True,
                  write_response_received=False, settings_match=None)
    accepted = False
    try:
        reply = request(plan.path, {}, auth=True, method="POST")
        result["write_response_received"] = True
        accepted = valid_record(reply)
    except RuntimeError:
        pass
    try:
        _, current = radio_state(request, catalog)
        result["settings_match"] = current == plan.original
    except (RuntimeError, ValueError, RecursionError):
        pass
    if accepted and result["settings_match"]:
        result["status"] = "wifi_restart_response_received"
    result["warnings"].append("応答や設定の一致だけではWi-Fiの再起動・復旧を確認できません。再送せず接続状態を確認してください。")
    return result
