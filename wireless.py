"""Fixed Wi-Fi routes used by the HGJ310V4 2.1.5 administration screens."""
from copy import deepcopy
from ipaddress import IPv4Address

import operation_mode
from state_snapshot import snapshot

SCREENS = {"PRIMARYWIRELESS": "ssid_get", "GUESTWIRELESS": "ssid_list_all", "ADVANCED_SETTING": "radio_get"}
BANDS = ("2.4g", "5g", "5gl", "5gh", "6g")
PERSONAL = ("WPA2-PSK", "WPA3-SAE", "WPA3-SAE/WPA2-PSK")
SECURITY = (*PERSONAL, "NONE", "WPA2/WPA-PSK", "WPA2-ENTERPRISE", "WPA2/WPA-ENTERPRISE")


def interfaces(data):
    bands = data.get("interfaces") if isinstance(data, dict) else None
    if (not isinstance(bands, list) or not valid_record(data)
            or not 1 <= len(bands) <= 3
            or any(b not in BANDS for b in bands) or len(set(bands)) != len(bands)):
        raise ValueError("無線インターフェース構成を確認できません。")
    return bands


def valid_record(data):
    return (isinstance(data, dict) and not {"error", "errors", "failure", "errorCode"}.intersection(data)
            and data.get("success", True) is True)


def _state(data):
    if not valid_record(data) or type(data.get("active")) is not bool:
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
        if (not valid_record(row) or type(index) is not int or index < 0 or index in seen or not isinstance(row.get("type"), str)):
            raise ValueError("SSID番号または種類を確認できません。")
        seen.add(index)
        if row["type"] == "guest":
            if index == 0:
                raise ValueError("メインSSIDとの区別ができません。")
            result.append(dict(_state(row), ssid_index=index, security=_security(row.get("securityType"))))
    return result


def protected_profile(detail):
    """Internal comparison only. Never return an endpoint to the caller of a tool."""
    security = detail.get("security")
    if not valid_record(security) or set(security) - {"type", "personal", "enterprise"}:
        return None
    mode = _security(security.get("type"))
    if not mode or mode == "NONE":
        return None
    enterprise = mode.endswith("-ENTERPRISE")
    branch = security.get("enterprise" if enterprise else "personal")
    if (not valid_record(branch) or security.get("personal" if enterprise else "enterprise") is not None
            or branch.get("encryption") not in ("AES", "AES/TKIP", "TKIP")
            or set(branch) - {"encryption", "radius" if enterprise else "password"}):
        return None
    endpoint = None
    if enterprise:
        endpoint = _radius_endpoint(detail)
        if (not endpoint or None in endpoint
                or set(branch["radius"]) - {"server", "port", "key"}):
            return None
    return mode, branch["encryption"], endpoint


def protected_review(summary, detail):
    """Compare non-secret fields only. Never construct a credential-bearing PUT."""
    profile = protected_profile(detail)
    if not profile:
        return False
    mode = profile[0]
    if _security(summary.get("securityType", mode)) != mode:
        return False
    if "security" in summary:
        listed = summary["security"]
        if not valid_record(listed) or _security(listed.get("type")) != mode:
            return False
        if set(listed) != {"type"} and protected_profile(summary) != profile:
            return False
    elif "securityType" not in summary:
        return False
    common = {k: v for k, v in summary.items() if k not in ("security", "securityType", "password")}
    return common.keys() <= detail.keys() and snapshot(common) == snapshot({k: detail[k] for k in common})


def review_only(kind, before, after, mode, warning):
    return dict(kind=kind, status="review", before=dict(before, security=mode),
                after_proposed=dict(after, security=mode), changes_applied=False,
                write_attempted=False, can_apply=False, write_verified_on_device=False,
                blocked_by="wifi_credential_preservation_unverified",
                warnings=[warning, "認証付きSSIDは比較専用です。認証情報の維持を確認できないため送信しません。"])


def profile_switch(row, key, value):
    """Return the coupled Wi-Fi fields shown by the editor, never the SSID active flag."""
    if key not in ("hiddenSSID", "APIsolate", "internetOnly") or type(value) is not bool:
        raise ValueError("変更するスイッチの真偽値を指定してください。")
    if row[key] is value or (key == "APIsolate" and row["internetOnly"] and not value):
        raise ValueError("変更がないか、インターネット専用設定と競合します。")
    edits = {key: value}
    if key == "internetOnly":
        if row["internetOnly"] and not row["APIsolate"]:
            raise ValueError("インターネット専用と端末間分離の状態が一致しません。")
        edits["APIsolate"] = True
        warning = ("インターネット専用と端末間分離を有効にします。" if value else
                   "専用設定の解除後は次回有効化時にLANへ接続できる可能性があります。端末間分離は維持します。")
    elif key == "APIsolate":
        warning = ("端末間の通信を制限します。" if value else
                   "分離を解除すると、次回有効化時に端末間で通信できる可能性があります。")
    else:
        warning = "SSID非表示は認証の代わりにはなりません。"
    return edits, warning


def _radius_endpoint(data):
    """Keep the endpoint local. Ignore inactive branches and never inspect the shared key."""
    security = data.get("security")
    if not valid_record(security) or not (_security(security.get("type")) or "").endswith("-ENTERPRISE"):
        return None
    enterprise = security.get("enterprise")
    radius = enterprise.get("radius") if valid_record(enterprise) else None
    if not valid_record(radius):
        return None
    server, port = radius.get("server"), radius.get("port")
    try:
        address = IPv4Address(server) if isinstance(server, str) else None
    except ValueError:
        address = None
    if address is not None and not 1 <= address.packed[-1] <= 254:
        address = None
    if isinstance(port, str) and 1 <= len(port) <= 5 and port.isascii() and port.isdecimal():
        port = int(port)
    if type(port) is not int or not 1 <= port <= 65535:
        port = None
    return address, port


def _ssid_summary(data):
    state = _state(data)
    security = data.get("security")
    mode = _security(security.get("type")) if valid_record(security) else None
    state["security"] = mode
    # Inactive branches may contain stale configuration. Only read the selected mode.
    if mode and mode != "NONE":
        branch = security.get("enterprise" if mode.endswith("-ENTERPRISE") else "personal")
        cipher = branch.get("encryption") if valid_record(branch) else None
        if cipher in ("AES", "AES/TKIP", "TKIP"):
            state["encryption"] = cipher
    endpoint = _radius_endpoint(data)
    if endpoint is not None:
        address, port = endpoint
        state["radius"] = {"server_format_ok": address is not None, "port_format_ok": port is not None,
                           "uses_default_port": port == 1812 if port is not None else None}
    for key in ("hiddenSSID", "APIsolate", "internetOnly"):
        if type(data.get(key)) is bool:
            state[key] = data[key]
    return state


MODES_24 = ("802.11b+g", "802.11b+g+n", "802.11n")
MODES_5 = ("802.11a", "802.11a+n", "802.11a+n+ac", "802.11n", "802.11n+ac", "802.11ac")
CHANNELS_5 = (*range(36, 65, 4), *range(100, 145, 4))
BASIC_OPTIONS = {
    "channel": ("auto", *(str(n) for n in (*range(1, 14), *CHANNELS_5))),
    "bandwidth": ("auto", "20", "40", "80", "160"),
    "output_power": ("high", "medium", "low"),
    "wireless_mode": tuple(dict.fromkeys(MODES_24 + MODES_5)),
    "sideband": ("upper", "lower"),
}
BASIC_FIELDS = {f"set_radio_{key}": ("interface_id", key) for key in BASIC_OPTIONS}
BASIC_FIELDS["set_radio_protection"] = ("interface_id", "active")


def _channels(data):
    rows = data.get("channelList")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 233:
        return []
    result = []
    for row in rows:
        channel = row.get("channel") if isinstance(row, dict) else None
        if isinstance(channel, str) and channel.isascii() and channel.isdigit() and len(channel) <= 3:
            channel = int(channel)
        if type(channel) is not int or not 1 <= channel <= 233 or channel in result:
            return []
        result.append(channel)
    return result


def _basic_change(radio, before, index, band, field, value):
    if (index, band) not in ((0, "2.4g"), (1, "5g")):
        raise ValueError("無線の帯域と番号を確認できません。")
    if field in BASIC_OPTIONS and (value not in BASIC_OPTIONS[field] or field not in before):
        raise ValueError("無線設定の現在値または指定値を確認できません。")
    basic = radio.get("basic")
    if not isinstance(basic, dict):
        raise ValueError("無線基本設定が不明です。")
    if field == "output_power":
        basic["outputPower"] = value
        return
    mode = before.get("wireless_mode")
    modes = MODES_24 if index == 0 else MODES_5
    if mode not in modes:
        raise ValueError("帯域に対応する無線規格を確認できません。")
    if field == "active":
        if index != 0 or "n" not in mode or "protection" not in before:
            raise ValueError("802.11n保護を切り替えられる状態ではありません。")
        radio["advanced"]["802dot11Protection"] = value
        return
    channels = _channels(radio)
    channel = before.get("channel")
    width = before.get("bandwidth")
    if field == "channel":
        channel = value if value == "auto" else int(value)
    if (not channels or not isinstance(basic.get("bandwidth"), dict)
            or not isinstance(basic.get("channel"), dict) or width is None
            or (channel != "auto" and (channel not in channels or
                channel not in (range(1, 14) if index == 0 else CHANNELS_5)))):
        raise ValueError("管理画面とルーターのチャネル候補を確認してください。")
    if field == "wireless_mode":
        if value not in modes:
            raise ValueError("この帯域では選べない無線規格です。")
        if mode == value:
            return
        mode = basic["wirelessMode"] = value
        if index == 0:
            width = "auto" if channel == "auto" and "n" in mode else 20
            if "n" not in mode:
                if "protection" not in before:
                    raise ValueError("802.11n保護の状態が不明です。")
                radio["advanced"]["802dot11Protection"] = False
        elif mode == "802.11a":
            width = 20
    elif field == "channel":
        if channel == before["channel"]:
            return
        basic["channel"]["set"] = value
        if channel == "auto" and index == 0:
            width = "auto"
        elif channel != "auto":
            basic["channel"]["used"] = channel
            if "n" not in mode:
                width = 20
    elif field == "bandwidth":
        if channel == "auto" or mode in ("802.11b+g", "802.11a"):
            raise ValueError("自動チャネルまたは現在の規格では帯域幅を指定できません。")
        width = value if value == "auto" else int(value)
    allowed = ("auto", 20, 40) if index == 0 else (20, 40, 80, 160)
    if width not in allowed or (width == 160 and mode in ("802.11a+n", "802.11n")):
        raise ValueError("現在の規格・帯域で選べない帯域幅です。")
    if width != before["bandwidth"]:
        basic["bandwidth"]["set"] = str(width)
        if width == "auto":
            basic["bandwidth"]["used"] = "auto"
    if index == 0 and width == 40 and channel != "auto":
        if (len(channels) not in (11, 13) or set(channels) != set(range(1, len(channels) + 1))
                or "sideband" not in before):
            raise ValueError("40MHzの拡張チャネルを確認できません。")
        forced = "upper" if channel <= 4 else "lower" if channel > len(channels) - 4 else None
        if forced:
            if field == "sideband":
                raise ValueError("このチャネルでは拡張方向が固定です。")
            basic["sideband"] = forced
        elif field == "sideband":
            basic["sideband"] = value
    elif field == "sideband":
        raise ValueError("拡張方向は2.4GHzの固定チャネル・40MHzで指定してください。")


def air_mode_summary(data, band):
    state = {}
    if "olsWifi" in data:
        ols = data["olsWifi"]
        mode = ols.get("airMode") if valid_record(ols) else None
        # Mirror the home screen's isNotWlan condition only for named bands.
        # Never synthesize the UI fallback (4) for a missing or unknown value.
        known = type(mode) is int and mode in (2, 3, 4)
        state["air_mode"] = mode if known else None
        state["wlan_restricted"] = None
        if known and band in ("2.4g", "5g"):
            state["wlan_restricted"] = mode == 3 or (band == "5g" and mode == 2)
    return state


def _radio(data, band):
    state = _state(data)
    state.update(air_mode_summary(data, band))
    basic = data.get("basic")
    if isinstance(basic, dict):
        for key, allowed in (("channel", range(1, 234)), ("bandwidth", (20, 40, 80, 160, 320))):
            field = basic.get(key)
            value = field.get("set") if isinstance(field, dict) else None
            if isinstance(value, str) and value.isascii() and value.isdigit() and len(value) <= 3:
                value = int(value)
            if value == "auto" or (type(value) is int and value in allowed):
                state[key] = value
        for key, field in (("outputPower", "output_power"), ("wirelessMode", "wireless_mode"), ("sideband", "sideband")):
            if basic.get(key) in BASIC_OPTIONS[field]:
                state[field] = basic[key]
    channels = _channels(data)
    if channels:
        state["available_channels"] = channels
    advanced = data.get("advanced")
    if isinstance(advanced, dict) and type(advanced.get("802dot11Protection")) is bool:
        state["protection"] = advanced["802dot11Protection"]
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


def access_summary(data):
    if (not isinstance(data, dict) or type(data.get("active")) is not bool
            or type(data.get("allow")) is not bool or type(data.get("maxRules")) is not int
            or not isinstance(data.get("rules"), list) or len(data["rules"]) > data["maxRules"]
            or not valid_record(data) or any(not valid_record(row) for row in data["rules"])):
        raise ValueError("SSIDのアクセス制御を確認できません。")
    result = {"active": data["active"], "allow": data["allow"],
              "rule_count": len(data["rules"]), "max_rules": data["maxRules"]}
    result["remaining_rules"] = result["max_rules"] - result["rule_count"]
    ids = [row.get("id") for row in data["rules"]]
    if all(type(i) is int and i >= 0 for i in ids) and len(set(ids)) == len(ids):
        result["rule_ids"] = ids
        result["last_allow_rule_protected"] = data["active"] and data["allow"] and len(ids) == 1
        result["clear_count"] = len(ids) if ids and not data["active"] else None
    return result


def read_ssid(request, screen, panels, unavailable, interface_id, ssid_index):
    """Only follow a primary or guest entry already resolved on the current screen."""
    guest = screen == "GUESTWIRELESS"
    entries = panels.get(SCREENS[screen], [])
    entry = next((row for row in entries if row["interface_id"] == interface_id), None)
    selected = entry
    if guest and entry:
        selected = next((row for row in entry["guests"] if row["ssid_index"] == ssid_index), None)
    if selected is None:
        if guest:
            unavailable.append("ssid_get")
        unavailable.append("ssid_accesscontrol_get")
        return
    path = f"/wifi/{interface_id}/ssid/{ssid_index}"
    scope = {"interface_id": interface_id, "band": entry["band"], "ssid_index": ssid_index}
    if guest:
        try:
            detail = request(path, auth=True)
            if (not valid_record(detail) or detail.get("type") != "guest"
                    or type(detail.get("index")) is not int or detail["index"] != ssid_index
                    or detail.get("active") is not selected["active"]):
                raise ValueError
            summary = _ssid_summary(detail)
            if selected["security"] is not None and summary["security"] != selected["security"]:
                raise ValueError
            panels["ssid_get"] = dict(scope, **summary)
        except (ValueError, RuntimeError):
            unavailable.extend(("ssid_get", "ssid_accesscontrol_get"))
            return
    try:
        panels["ssid_accesscontrol_get"] = dict(scope, **access_summary(request(path + "/accessControl", auth=True)))
    except (ValueError, RuntimeError):
        unavailable.append("ssid_accesscontrol_get")


def steering_summary(data):
    if not valid_record(data) or type(data.get("active")) is not bool:
        return {"format_unavailable": True}
    return _ssid_summary(data)


def _compare_steering(profile, detail, value):
    # Compare local values only. Do not return names, digests or credential material.
    shared = steering_summary(profile)
    if "active" not in shared:
        return
    same_name = same_security = None
    names = (profile.get("name"), detail.get("name"))
    if all(isinstance(name, str) and name.strip() for name in names):
        same_name = names[0] == names[1]
    if shared["security"] is not None and value["security"] is not None:
        same_security = shared["security"] == value["security"]
    value["steering_match"] = {"ssid_name": same_name, "security_type": same_security}
    for key in ("hiddenSSID", "APIsolate", "internetOnly"):
        if key in shared or key in value:
            value["steering_match"][key] = shared[key] == value[key] if key in shared and key in value else None
    if "encryption" in shared and "encryption" in value:
        value["steering_match"]["encryption"] = shared["encryption"] == value["encryption"]
    if "radius" in shared and "radius" in value:
        common, band = _radius_endpoint(profile), _radius_endpoint(detail)
        for key, left, right in zip(("radius_server", "radius_port"), common, band):
            value["steering_match"][key] = left == right if left is not None and right is not None else None


def steering_disable_impact(bands, shared, details):
    """Describe the UI's multi-request disable path using redacted read panels only."""
    if len(bands) not in (2, 3) or shared.get("active") is not True:
        raise ValueError("有効な共通設定と対象帯域を確認できません。")
    rows = {row["interface_id"]: row for row in details}
    targets = []
    for index, band in enumerate(bands):
        row = rows.get(index, {})
        match = row.get("steering_match", {})
        fields = ["ssid_name", "security_type", "hiddenSSID", "APIsolate", "internetOnly"]
        modes = (shared.get("security"), row.get("security"))
        if any(mode in SECURITY and mode != "NONE" for mode in modes):
            fields.append("encryption")
        if any(mode and mode.endswith("-ENTERPRISE") for mode in modes):
            fields.extend(("radius_server", "radius_port"))
        targets.append({"interface_id": index, "band": band, "detail_available": index in rows,
                        "different_fields": [field for field in fields if match.get(field) is False],
                        "unknown_fields": [field for field in fields if match.get(field) is None]})
    return {"band_steering_after": False, "primary_ssid_updates": targets,
            "ui_settings_write_count": 1 + len(targets), "ui_requests_wifi_restart": True,
            "credentials_compared": False, "can_apply": False, "blocked_by": "multiple_settings_writes"}


def primary_summary(detail):
    if (not valid_record(detail) or detail.get("type") == "guest"
            or type(detail.get("index", 0)) is not int or detail.get("index", 0) != 0):
        raise ValueError("メインSSIDを確認できません。")
    return _ssid_summary(detail)


def read_details(request, screen, bands, unavailable, *, steering=None):
    details = []
    for index, band in enumerate(bands):
        if screen == "GUESTWIRELESS" and index > 1:
            continue
        base = f"/wifi/{index}"
        try:
            if screen == "GUESTWIRELESS":
                value = {"guests": guests(request(base + "/ssid", auth=True, allow_list=True))}
                try:
                    radio = request(base + "/radio", auth=True)
                    value["radio"] = dict(_state(radio), **air_mode_summary(radio, band))
                except (ValueError, RuntimeError):
                    unavailable.append(f"radio_get[{index}]")
            elif screen == "PRIMARYWIRELESS":
                detail = request(base + "/ssid/0", auth=True)
                value = primary_summary(detail)
                if steering is not None:
                    _compare_steering(steering, detail, value)
            elif screen == "ADVANCED_SETTING":
                value = _radio(request(base + "/radio", auth=True), band)
            else:
                raise ValueError("未対応の画面です。")
            details.append(dict(value, interface_id=index, band=band))
        except (ValueError, RuntimeError):
            unavailable.append(f"{SCREENS[screen]}[{index}]")
    return details


def guest_radio_identity(request, bands, interface):
    if interface >= len(bands) or bands[interface] != ("2.4g", "5g")[interface]:
        raise ValueError("ゲストの対象帯域を照合できません。")
    radio = request(f"/wifi/{interface}/radio", auth=True)
    if (not _state(radio)["active"]
            or air_mode_summary(radio, bands[interface]).get("wlan_restricted", False) is not False):
        raise ValueError("対象帯域の無線が無効、制限中、または状態不明のためゲストを有効化・編集できません。")
    return [snapshot([bands, radio])]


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
    identity = bands
    if active and not before["active"]:
        identity = guest_radio_identity(request, bands, interface)
    if capture is not None:
        expected = deepcopy(rows)
        next(r for r in expected if r["index"] == index)["active"] = active
        capture.update(endpoint=f"{read_path}/{index}/active", read_path=read_path, body={"active": active},
                       original=snapshot(rows), expected=snapshot(expected), identity=identity)
    return {"kind": change["kind"], "interface_id": interface, "band": bands[interface],
            "before": before, "after_proposed": dict(before, active=active),
            "status": "already_configured" if before["active"] == active else "preview_only",
            "changes_applied": False, "can_apply": False, "write_attempted": False,
            "write_verified_on_device": False,
            "warnings": ["ゲスト接続の許可または切断を伴います。管理画面で対象とアクセス範囲を照合してください。"]}


RADIO_FIELDS = {
    **BASIC_FIELDS,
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
    if not operation_mode.standalone_router(mode):
        raise ValueError("ルーターモードでのみ無線設定を変更できます。")
    path = f"/wifi/{index}"
    return {"bands": bands, "mode": mode, "radio": request(path + "/radio", auth=True),
            "ssids": request(path + "/ssid", auth=True, allow_list=True)}


def _radio_form(data, band):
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
    if "wmm" in body and (not isinstance(body["wmm"], dict) or set(body["wmm"]) != {"active"}
                          or type(body["wmm"]["active"]) is not bool):
        raise ValueError("WMMの設定を確認できません。")
    summary = _radio(data, band)
    if "olsWifi" in body and (summary["wlan_restricted"] is not False or set(body["olsWifi"]) != {"airMode"}):
        raise ValueError("無線の付加設定を保持できません。")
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
    band = original["bands"][index]
    before = _radio(radio, band)
    if "olsWifi" in radio and before["wlan_restricted"] is not False:
        raise ValueError("対象帯域の利用が制限されているか、無線モードを確認できません。")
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
        if kind in BASIC_FIELDS:
            _basic_change(radio, before, index, original["bands"][index], field, change[field])
        elif field in INTERVALS:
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
        endpoint, method, body = path, "PUT", _radio_form(radio, band)
    after = _radio(radio, band)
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
