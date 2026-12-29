"""One confirmed WPS push-button action. Never use PINs or response-supplied URLs."""
from state_snapshot import snapshot
from wireless import interfaces

START = "start_wps_button"
CANCEL = "cancel_wps_button"
ACTIONS = {START: "activate", CANCEL: "cancel"}
STATES = {"In Progress": "in_progress", "InProgress": "in_progress",
          "Cancel": "canceled", "Fail": "failed", "Success": "succeeded"}


def describe(data):
    value = data.get("status") if isinstance(data, dict) else None
    if not isinstance(value, str) or value not in STATES or "error" in data:
        raise ValueError("WPSの状態を確認できません。")
    state = {"status": STATES[value]}
    seconds = data.get("timeEnd")
    if state["status"] == "in_progress" and type(seconds) is int and 0 <= seconds <= 120:
        state["seconds_remaining"] = seconds
    return state


def _eligible(request, path):
    bands = interfaces(request(path, auth=True))
    eligible, records = [], []
    for index, band in enumerate(bands):
        base = f"/wifi/{index}"
        radio = request(base + "/radio", auth=True)
        if not isinstance(radio, dict) or "error" in radio or type(radio.get("active")) is not bool:
            raise ValueError("無線の有効状態が不明です。")
        records.append(radio)
        if not radio["active"]:
            continue
        primary = request(base + "/ssid/0", auth=True)
        records.append(primary)
        if not isinstance(primary, dict) or "error" in primary or type(primary.get("active")) is not bool:
            raise ValueError("メインSSIDの有効状態が不明です。")
        if not primary["active"]:
            continue
        security = primary.get("security")
        if (primary.get("hiddenSSID") is not False or not isinstance(security, dict)
                or security.get("type") not in ("WPA2-PSK", "WPA3-SAE/WPA2-PSK")):
            raise ValueError("有効なメインSSIDの公開状態またはWPS対応の認証方式を確認できません。")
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


def execute(request, plan, result):
    result.update(status="wps_outcome_uncertain", write_attempted=True, write_response_received=False,
                  device_connection_verified=False)
    try:
        reply = request(plan.path, {}, auth=True, method="POST")
        result["write_response_received"] = isinstance(reply, dict) and "error" not in reply
    except RuntimeError:
        pass
    try:
        after = describe(request(plan.read_path, auth=True))
        result["readback"] = after
        expected = "in_progress" if result["kind"] == START else "canceled"
        if result["write_response_received"] and after["status"] == expected:
            result["status"] = "wps_state_observed"
            return result
    except (RuntimeError, ValueError):
        pass
    result["warnings"].append("結果は不明です。再送せず管理画面で状態を確認してください。")
    return result
