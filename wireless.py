"""Fixed Wi-Fi routes used by the HGJ310V4 2.1.5 administration screens."""
from copy import deepcopy

from state_snapshot import snapshot

SCREENS = {"PRIMARYWIRELESS": "ssid_get", "GUESTWIRELESS": "ssid_list_all", "ADVANCED_SETTING": "radio_get"}
BANDS = ("2.4g", "5g", "5gl", "5gh", "6g")
PERSONAL = ("WPA2-PSK", "WPA3-SAE", "WPA3-SAE/WPA2-PSK")
SECURITY = (*PERSONAL, "NONE", "WPA2/WPA-PSK", "WPA2-ENTERPRISE", "WPA2/WPA-ENTERPRISE")


def interfaces(data):
    bands = data.get("interfaces") if isinstance(data, dict) else None
    if (not isinstance(bands, list) or not 1 <= len(bands) <= 3
            or any(b not in BANDS for b in bands) or len(set(bands)) != len(bands)):
        raise ValueError("無線インターフェース構成を確認できません。")
    return bands


def _state(data):
    if not isinstance(data, dict) or type(data.get("active")) is not bool:
        raise ValueError("無線の有効状態が不明です。")
    return {"active": data["active"]}


def _security(value):
    return value.upper() if isinstance(value, str) and value.upper() in SECURITY else None


def guests(rows):
    if not isinstance(rows, list):
        raise ValueError("SSID一覧が不明です。")
    seen, result = set(), []
    for row in rows:
        index = row.get("index") if isinstance(row, dict) else None
        if (type(index) is not int or index < 0 or index in seen or not isinstance(row.get("type"), str)):
            raise ValueError("SSID番号または種類を確認できません。")
        seen.add(index)
        if row["type"] == "guest":
            if index == 0:
                raise ValueError("メインSSIDとの区別ができません。")
            result.append(dict(_state(row), ssid_index=index, security=_security(row.get("securityType"))))
    return result


def _primary(data):
    state = _state(data)
    security = data.get("security")
    state["security"] = _security(security.get("type")) if isinstance(security, dict) else None
    for key in ("hiddenSSID", "APIsolate", "internetOnly"):
        if type(data.get(key)) is bool:
            state[key] = data[key]
    return state


def _radio(data):
    state = _state(data)
    basic = data.get("basic")
    if isinstance(basic, dict):
        for key, allowed in (("channel", range(1, 234)), ("bandwidth", (20, 40, 80, 160, 320))):
            field = basic.get(key)
            value = field.get("set") if isinstance(field, dict) else None
            if isinstance(value, str) and value.isascii() and value.isdigit() and len(value) <= 3:
                value = int(value)
            if value == "auto" or (type(value) is int and value in allowed):
                state[key] = value
    advanced = data.get("advanced")
    for key in ("beamforming", "mumimo"):
        if isinstance(advanced, dict) and type(advanced.get(key)) is bool:
            state[key] = advanced[key]
    if isinstance(data.get("wmm"), dict) and type(data["wmm"].get("active")) is bool:
        state["wmm"] = data["wmm"]["active"]
    if isinstance(advanced, dict):
        for field, (key, low, high) in INTERVALS.items():
            value = advanced.get(key)
            if type(value) is int and low <= value <= high:
                state[field] = value
    return state


def read_details(request, screen, bands, unavailable):
    details = []
    for index, band in enumerate(bands):
        if screen == "GUESTWIRELESS" and index > 1:
            continue
        base = f"/wifi/{index}"
        try:
            if screen == "GUESTWIRELESS":
                value = {"guests": guests(request(base + "/ssid", auth=True, allow_list=True))}
            elif screen == "PRIMARYWIRELESS":
                value = _primary(request(base + "/ssid/0", auth=True))
            elif screen == "ADVANCED_SETTING":
                value = _radio(request(base + "/radio", auth=True))
            else:
                raise ValueError("未対応の画面です。")
            details.append(dict(value, interface_id=index, band=band))
        except (ValueError, RuntimeError):
            unavailable.append(f"{SCREENS[screen]}[{index}]")
    return details


def preview(request, path, change, capture):
    interface = change.get("interface_id")
    index = change.get("ssid_index")
    if (set(change) != {"kind", "interface_id", "ssid_index", "active"}
            or type(interface) is not int or interface not in (0, 1)
            or type(index) is not int or index <= 0 or type(change["active"]) is not bool):
        raise ValueError("ゲストのインターフェース番号、SSID番号、有効状態を指定してください。")
    bands = interfaces(request(path, auth=True))
    if interface >= len(bands):
        raise ValueError("対象の無線インターフェースがありません。")
    read_path = f"/wifi/{interface}/ssid"
    rows = request(read_path, auth=True, allow_list=True)
    before = next((g for g in guests(rows) if g["ssid_index"] == index), None)
    if before is None:
        raise ValueError("指定したゲストSSIDがありません。")
    active = change["active"]
    if active and not before["active"] and before["security"] not in PERSONAL:
        raise ValueError("対応するWPA2/WPA3の認証方式を確認できないため有効化できません。")
    if capture is not None:
        expected = deepcopy(rows)
        next(r for r in expected if r["index"] == index)["active"] = active
        capture.update(endpoint=f"{read_path}/{index}/active", read_path=read_path, body={"active": active},
                       original=snapshot(rows), expected=snapshot(expected), identity=bands)
    return {"kind": change["kind"], "interface_id": interface, "band": bands[interface],
            "before": before, "after_proposed": dict(before, active=active),
            "status": "already_configured" if before["active"] == active else "preview_only",
            "changes_applied": False, "can_apply": False, "write_attempted": False,
            "write_verified_on_device": False,
            "warnings": ["ゲスト接続の許可または切断を伴います。管理画面で対象とアクセス範囲を照合してください。"]}


RADIO_FIELDS = {
    "set_radio_active": ("interface_id", "active"),
    "set_radio_wmm": ("interface_id", "active"),
    "set_radio_beamforming": ("interface_id", "active"),
    "set_radio_mumimo": ("interface_id", "active"),
    "set_radio_beacon": ("interface_id", "beacon_ms"),
    "set_radio_dtim": ("interface_id", "dtim_interval"),
}
INTERVALS = {"beacon_ms": ("beaconInterval", 40, 1000), "dtim_interval": ("dtimInterval", 1, 15)}


def radio_state(request, catalog, index):
    bands = interfaces(request(catalog["interface_get"]["path"], auth=True))
    if index >= len(bands):
        raise ValueError("対象の無線インターフェースがありません。")
    mode = request(catalog["qmode_get"]["path"], auth=True)
    if not isinstance(mode, dict) or mode.get("operation") != "router":
        raise ValueError("ルーターモードでのみ無線設定を変更できます。")
    path = f"/wifi/{index}"
    return {"bands": bands, "mode": mode, "radio": request(path + "/radio", auth=True),
            "ssids": request(path + "/ssid", auth=True, allow_list=True)}


def _radio_form(data):
    body = deepcopy(data)
    body.pop("channelList", None)
    basic, advanced = body.get("basic"), body.get("advanced")
    if (set(body) - {"active", "basic", "advanced", "wmm", "olsWifi"}
            or not isinstance(basic, dict) or not isinstance(advanced, dict)
            or set(basic) - {"channel", "bandwidth", "sideband", "wirelessMode", "outputPower"}
            or set(advanced) - {"beamforming", "mumimo", "802dot11Protection", "beaconInterval", "dtimInterval"}
            or any(type(v) not in (bool, int) for v in advanced.values())
            or any(type(v) not in (str, int) for k, v in basic.items() if k not in ("channel", "bandwidth"))):
        raise ValueError("未対応の無線設定項目があります。")
    for section, key in (("wmm", "active"), ("olsWifi", "airMode")):
        if section in body and (not isinstance(body[section], dict) or set(body[section]) != {key}
                                or type(body[section][key]) is not bool):
            raise ValueError("無線の付加設定を確認できません。")
    summary = _radio(data)
    for field in ("channel", "bandwidth"):
        pair = basic.get(field)
        if (not isinstance(pair, dict) or set(pair) != {"set", "used"}
                or field not in summary or type(pair["used"]) not in (str, int)):
            raise ValueError("チャネルまたは帯域幅の形式が不明です。")
    if basic["channel"]["set"] != "auto":
        basic["channel"]["used"] = int(basic["channel"]["set"])
    if basic["bandwidth"]["set"] == "auto":
        basic["bandwidth"]["used"] = "auto"
    return body


def preview_radio(request, catalog, change, capture):
    kind = change["kind"]
    index = change.get("interface_id")
    if (set(change) != {"kind", *RADIO_FIELDS[kind]} or type(index) is not int or index not in range(3)
            or ("active" in change and type(change["active"]) is not bool)):
        raise ValueError("無線のインターフェース番号と変更項目を確認してください。")
    original = radio_state(request, catalog, index)
    expected = deepcopy(original)
    radio, rows = expected["radio"], expected["ssids"]
    before = _radio(radio)
    guests(rows)
    path = f"/wifi/{index}/radio"
    if kind == "set_radio_active":
        if change["active"] and not before["active"]:
            if (not any(row["index"] == 0 for row in rows)
                    or any(type(row.get("active")) is not bool or
                           ((row["active"] or row["index"] == 0) and _security(row.get("securityType")) not in PERSONAL)
                           for row in rows)):
                raise ValueError("有効なSSIDすべてのWPA2/WPA3認証を確認できません。")
        radio["active"] = change["active"]
        endpoint, method, body = path + "/active", "POST", {"active": radio["active"]}
    else:
        if not before["active"]:
            raise ValueError("無効な無線の詳細設定は変更できません。")
        field = RADIO_FIELDS[kind][1]
        if field in INTERVALS:
            key, low, high = INTERVALS[field]
            if field not in before or type(change[field]) is not int or not low <= change[field] <= high:
                raise ValueError("無線の間隔設定を確認してください。")
            radio["advanced"][key] = change[field]
        elif kind == "set_radio_wmm":
            if "wmm" not in before:
                raise ValueError("WMMの状態が不明です。")
            radio["wmm"]["active"] = change["active"]
        else:
            key = kind.removeprefix("set_radio_")
            if (index == 0 or original["bands"][index] == "2.4g" or key not in before
                    or (key == "mumimo" and not before.get("beamforming"))
                    or (key == "beamforming" and not change["active"] and before.get("mumimo") is not False)):
                raise ValueError("対象帯域、ビームフォーミングとMU-MIMOの有効状態を確認してください。")
            radio["advanced"][key] = change["active"]
        endpoint, method, body = path, "PUT", _radio_form(radio)
    after = _radio(radio)
    if capture is not None:
        capture.update(endpoint=endpoint, method=method, body=body, read_path=path,
                       original=snapshot(original), expected=snapshot(expected), identity=[index])
    return {"kind": kind, "interface_id": index, "band": original["bands"][index],
            "before": before, "after_proposed": after, "restart_requested": False,
            "radio_effect_verified": False, "write_verified_on_device": False,
            "status": "already_configured" if before == after else "preview_only",
            "write_attempted": False, "changes_applied": False, "can_apply": False,
            "warnings": ["帯域内の全SSIDに影響し、接続が切れる可能性があります。"
                         "管理画面のWi-Fi再起動要求は送りません。読み戻しが一致しても電波への反映は未確認です。"]}
