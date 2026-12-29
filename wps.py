"""One confirmed WPS push-button action. Never use PINs or response-supplied URLs."""
from state_snapshot import snapshot
from wireless import air_mode_summary, interfaces, primary_summary, valid_record

START = "start_wps_button"
CANCEL = "cancel_wps_button"
ACTIONS = {START: "activate", CANCEL: "cancel"}
STATES = {"In Progress": "in_progress", "InProgress": "in_progress",
          "Cancel": "canceled", "Fail": "failed", "Success": "succeeded"}


def describe(data):
    value = data.get("status") if isinstance(data, dict) else None
    if not isinstance(value, str) or value not in STATES or not valid_record(data):
        raise ValueError("WPSの状態を確認できません。")
    state = {"status": STATES[value]}
    seconds = data.get("timeEnd")
    if state["status"] == "in_progress" and type(seconds) is int and 0 <= seconds <= 120:
        state["seconds_remaining"] = seconds
    return state


def _condition(radio, primary, band):
    if not valid_record(radio) or type(radio.get("active")) is not bool:
        return "radio_unknown"
    if not radio["active"]:
        return "radio_off"
    restricted = air_mode_summary(radio, band).get("wlan_restricted", False)
    if restricted is None:
        return "air_mode_unknown"
    if restricted:
        return "wlan_restricted"
    if primary is None:
        return "ssid_unknown"
    if not primary["active"]:
        return "ssid_off"
    if "hiddenSSID" not in primary:
        return "visibility_unknown"
    if primary["hiddenSSID"]:
        return "hidden"
    if primary["security"] is None:
        return "security_unknown"
    if primary["security"] not in ("WPA2-PSK", "WPA3-SAE/WPA2-PSK"):
        return "unsupported_security"
    return "eligible"


def readiness(request, bands, details, status):
    primary = {row["interface_id"]: row for row in details}
    rows = []
    for index, band in enumerate(bands):
        try:
            radio = request(f"/wifi/{index}/radio", auth=True)
        except RuntimeError:
            radio = None
        rows.append(dict(interface_id=index, band=band, condition=_condition(radio, primary.get(index), band)))
    reasons = {row["condition"] for row in rows}
    ready = (status.get("status") in ("canceled", "failed", "succeeded")
             and "eligible" in reasons and reasons <= {"eligible", "radio_off", "ssid_off"})
    return dict(bands=rows, start_conditions_met=ready, write_attempted=False)


def _eligible(request, path):
    data = request(path, auth=True)
    if not valid_record(data):
        raise ValueError("無線構成を確認できません。")
    bands = interfaces(data)
    eligible, records = [], []
    for index, band in enumerate(bands):
        base = f"/wifi/{index}"
        radio = request(base + "/radio", auth=True)
        records.append(radio)
        primary = None
        if valid_record(radio) and radio.get("active") is True:
            detail = request(base + "/ssid/0", auth=True)
            records.append(detail)
            primary = primary_summary(detail)
        condition = _condition(radio, primary, band)
        if condition in ("radio_off", "ssid_off"):
            continue
        if condition in ("wlan_restricted", "air_mode_unknown"):
            raise ValueError("有効な帯域に利用制限があるか、無線モードが不明なためWPSを開始できません。")
        if condition != "eligible":
            raise ValueError("有効な無線とメインSSIDの公開状態・WPS対応の認証方式を確認できません。")
        eligible.append(band)
    if not eligible:
        raise ValueError("WPSを開始できる有効なメインSSIDがありません。")
    return eligible, snapshot([bands, records])


def preview(request, catalog, change, capture):
    kind = change["kind"]
    if set(change) != {"kind"}:
        raise ValueError("WPSボタン操作には追加引数を指定できません。")
    path = catalog["wps_get"]["path"]
    data = request(path, auth=True)
    before = describe(data)
    running = before["status"] == "in_progress"
    if running != (kind == CANCEL):
        raise ValueError("WPSの現在の状態では指定操作を実行できません。")
    identity, bands = [], []
    if kind == START:
        bands, config = _eligible(request, catalog["interface_get"]["path"])
        identity.append(config)
        warning = "WPS受付中は近くの意図しない端末が接続する可能性があります。対象端末を手元で確認してください。"
    else:
        if not before.get("seconds_remaining"):
            raise ValueError("WPSの残り時間を確認できません。")
        warning = "現在のWPS受付を停止します。ほかの利用者の接続操作にも影響します。"
    if capture is not None:
        capture.update(endpoint=path + "/" + ACTIONS[kind], identity=identity,
                       original=snapshot({k: v for k, v in data.items() if k != "timeEnd"}))
    return {"kind": kind, "before": before, "eligible_bands": bands,
            "after_proposed": {"request": ACTIONS[kind]}, "status": "preview_only",
            "write_attempted": False, "changes_applied": False, "can_apply": False,
            "write_verified_on_device": False, "warnings": [warning]}


def execute(request, catalog, plan, result):
    result.update(status="wps_outcome_uncertain", write_attempted=True, write_response_received=False,
                  device_connection_verified=False)
    starting = result["kind"] == START
    if starting:
        result["settings_match"] = None
    try:
        reply = request(plan.path, {}, auth=True, method="POST")
        result["write_response_received"] = valid_record(reply)
    except RuntimeError:
        pass
    try:
        after = describe(request(plan.read_path, auth=True))
        result["readback"] = after
        if starting:
            _, config = _eligible(request, catalog["interface_get"]["path"])
            result["settings_match"] = config == plan.identity[0]
        expected = "in_progress" if starting else "canceled"
        if (result["write_response_received"] and after["status"] == expected
                and (not starting or result["settings_match"])):
            result["status"] = "wps_state_observed"
            return result
    except (RuntimeError, ValueError, RecursionError):
        pass
    result["warnings"].append("結果は不明です。再送せず管理画面で状態を確認してください。")
    return result
