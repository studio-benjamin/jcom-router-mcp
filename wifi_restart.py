"""Standalone radio restart requests, never chained to a configuration change."""
from state_snapshot import snapshot
from wireless import interfaces, guests
import wps

ONE = "restart_wifi_interface"
ALL = "restart_wifi_all"
ACTIONS = (ONE, ALL)


def radio_state(request, catalog, *, primary_rows=None):
    def get(path):
        data = request(path, auth=True)
        if not isinstance(data, dict) or "error" in data or data.get("errors") or data.get("success", True) is not True:
            raise ValueError("無線の状態が不明です。")
        return data

    bands = interfaces(get(catalog["interface_get"]["path"]))
    mode = get(catalog["qmode_get"]["path"])
    if mode.get("operation") != "router":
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
        if primary_rows is not None:
            primary_rows.append(next(row for row in rows if row["index"] == 0))
        overview.append({"interface_id": index, "band": band, "active": radio["active"]})
        records.append({"radio": snapshot(radio), "ssid": snapshot(rows)})
    return overview, {"context": snapshot([bands, mode, pairing]), "records": records}


def preview(request, catalog, change, capture):
    single = change["kind"] == ONE
    index = change.get("interface_id")
    if (set(change) != ({"kind", "interface_id"} if single else {"kind"})
            or single and (type(index) is not int or index not in range(3))):
        raise ValueError("単一帯域のときだけ無線インターフェース番号を指定してください。")
    overview, original = radio_state(request, catalog)
    targets = [row for row in overview if not single or row["interface_id"] == index]
    if not any(row["active"] for row in targets):
        raise ValueError("対象の有効な無線インターフェースを確認できません。")
    if capture is not None:
        capture.update(endpoint=f"/wifi/{index}/restart" if single else "/wifi/all/restart", original=original)
    return {"kind": change["kind"], "before": {"interfaces": overview},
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
        accepted = (isinstance(reply, dict) and "error" not in reply and not reply.get("errors")
                    and reply.get("success", True) is True)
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
