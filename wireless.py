"""Fixed Wi-Fi routes used by the HGJ310V4 2.1.5 administration screens."""
from copy import deepcopy
import hashlib
import json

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


def snapshot(rows):
    # Keep a comparison value only. Never retain SSID names or credentials in a pending plan.
    payload = json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()
    return {"digest": hashlib.sha256(payload).hexdigest()}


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
