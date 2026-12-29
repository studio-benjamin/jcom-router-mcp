"""HGJ310V4 2.1.5 date/time and log filter forms. Never expose logs or time hosts."""
from copy import deepcopy
from ipaddress import IPv4Address
import json
from pathlib import Path
import re

from parental import DAYS

FIELDS = {
    "set_time_zone": ("zone_index",),
    "set_time_zone_and_dst": ("zone_index", "active"),
    "set_daylight_saving": ("active",),
    "add_ntp_server": ("ntp_host",),
    "edit_ntp_server": ("server_number", "ntp_host"),
    "delete_ntp_server": ("server_number",),
    "set_log_filter": ("facility", "period"),
}
READS = {kind: "log_get" if kind == "set_log_filter" else "datetime_get" for kind in FIELDS}
FACILITIES = {"system": 5, "event": 1, "firewall": 4, "cable_modem": 6}
ADMIN_FACILITIES = ("event", "firewall")
PERIODS = {"today": 0, "yesterday": 1, "last_week": 2, "last_month": 3, "last_90_days": 4}
# Firmware selector positions, not UTC offsets or current civil time rules.
ZONES = json.loads(Path(__file__).with_name("time_zones.json").read_text(encoding="utf-8"))
ZONE_COUNT = len(ZONES)
DST = {z["zone_index"] for z in ZONES if z["dst_supported"]}


def list_time_zones(query=""):
    """Use firmware labels and selector positions, never the host timezone database."""
    if not isinstance(query, str) or len(query) > 80 or (query and not query.isprintable()):
        raise ValueError("検索語は80文字以内の表示可能な文字列で指定してください。")
    term = query.strip().casefold()
    rows = [dict(zone) for zone in ZONES
            if (term == str(zone["zone_index"]) if term.isdecimal() else term in zone["example"].casefold())]
    return {"zones": rows, "count": len(rows), "changes_applied": False,
            "note": "HGJ310V4 2.1.5の選択肢です。現在の地域の時差や夏時間制度は確認していません。"}


# LogAnalysis displays severity verbatim. Do not infer a numeric encoding.
_SEVERITIES = ("emergency", "alert", "critical", "error", "warning", "notice", "info", "debug")
_ALIASES = {"emerg": "emergency", "crit": "critical", "err": "error",
            "warn": "warning", "informational": "info"}


def severity_counts(rows):
    counts = {}
    for row in rows:
        value = row.get("severity") if isinstance(row, dict) else None
        label = value.strip().lower() if isinstance(value, str) and value.isascii() else ""
        label = _ALIASES.get(label, label)
        if label not in _SEVERITIES:
            label = "unknown"
        counts[label] = counts.get(label, 0) + 1
    return counts


def valid_hour(value):
    return isinstance(value, str) and re.fullmatch(r"(?:[01][0-9]|2[0-3]):00", value) is not None


def reboot_schedule(data):
    if (not isinstance(data, dict) or type(data.get("active")) is not bool
            or data.get("success", True) is not True
            or {"error", "errors", "errorCode", "failure"}.intersection(data)):
        raise ValueError("再起動予定の取得に失敗しました。")
    days = data.get("day")
    if not isinstance(days, list) or len(days) != 1 or days[0] not in DAYS or not valid_hour(data.get("startTime")):
        raise ValueError("現在の再起動予定を単一の曜日・時刻として確認できません。")
    return {"active": data["active"], "day": days[0], "start_time": data["startTime"]}


def _host(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 32 or not value.isascii():
        return False
    if re.fullmatch(r"[0-9.]+", value):
        try:
            ip = IPv4Address(value)
            return not (ip.is_multicast or ip.is_loopback or ip.is_unspecified or ip.is_reserved)
        except ValueError:
            return False
    return all(re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?", part)
               for part in value.split("."))


def settings(operation, data):
    if not isinstance(data, dict):
        raise ValueError("設定を確認できません。")
    if operation == "log_get":
        facility = data.get("facility")
        if (set(data) - {"active", "facility", "period", "log"} or type(data.get("active")) is not bool
                or not isinstance(facility, list) or len(facility) > 1
                or any(type(f) is not int or f not in FACILITIES.values() for f in facility)
                or type(data.get("period")) is not int or data["period"] not in PERIODS.values()
                or not isinstance(data.get("log", []), list)):
            raise ValueError("ログの抽出設定を確認できません。")
        return {k: data[k] for k in ("active", "facility", "period")}
    zone, dst, ntp = data.get("timeZone"), data.get("daylightSavingTime"), data.get("ntp")
    if (operation != "datetime_get" or set(data) - {"currentDateTime", "timeZone", "daylightSavingTime", "ntp"}
            or type(zone) is not int or not 0 <= zone < ZONE_COUNT or not isinstance(dst, dict)
            or set(dst) - {"active", "startDate", "endDate"} or type(dst.get("active")) is not bool
            or dst.get("startDate") is not None or dst.get("endDate") is not None
            or not isinstance(ntp, dict) or set(ntp) != {"server", "active"} or type(ntp["active"]) is not bool
            or not isinstance(ntp["server"], list) or len(ntp["server"]) > 3
            or not all(_host(s) for s in ntp["server"])):
        raise ValueError("日時設定の形式が不明、または独自の夏時間期間が設定されています。")
    return {"timeZone": zone, "ntp": ntp, "daylightSavingTime": dict(dst, startDate=None, endDate=None)}


def summary(config):
    if "facility" in config:
        return {"active": config["active"], "facility": next((k for k, v in FACILITIES.items()
                if v in config["facility"]), None), "period": next(k for k, v in PERIODS.items() if v == config["period"])}
    return {**ZONES[config["timeZone"]],
            "daylight_saving": config["daylightSavingTime"]["active"], "ntp_active": config["ntp"]["active"],
            "server_count": len(config["ntp"]["server"])}


def preview(request, path, change, capture):
    kind = change["kind"]
    fields = set(change) - {"kind"}
    if kind == "set_log_filter":
        if not fields or not fields <= set(FIELDS[kind]):
            raise ValueError("ログ種別と期間のうち1項目以上を指定してください。")
    elif fields != set(FIELDS[kind]):
        raise ValueError("設定項目に対応した引数を指定してください。")
    original = settings(READS[kind], request(path, auth=True))
    expected = deepcopy(original)
    number = change.get("server_number")
    details = {}
    warning = "時刻の変更はログや時間帯制限、再起動予定に影響します。"
    if kind == "set_log_filter":
        current = summary(original)
        # LogAnalysis.initData selects event only when the saved list is empty.
        defaulted = "facility" not in change and current["facility"] is None
        facility = change.get("facility", current["facility"] or "event")
        period = change.get("period", current["period"])
        if not isinstance(facility, str) or facility not in FACILITIES or not isinstance(period, str) or period not in PERIODS:
            raise ValueError("ログ種別と期間を確認してください。")
        if facility not in ADMIN_FACILITIES and len(fields) < 2:
            raise ValueError("管理者画面の選択肢にないログ種別は部分変更できません。")
        expected.update(active=True, facility=[FACILITIES[facility]], period=PERIODS[period])
        warning = "ログの抽出を有効にして表示条件を変更します。保存や消去は行いません。"
        if defaulted:
            warning += "保存済みの種別が空のため、管理画面の初期値 event を使用します。"
        if facility not in ADMIN_FACILITIES:
            warning += "この種別は管理者画面の選択肢に含まれません。利用権限と機種対応は未確認です。"
        details = {"facility_defaulted": defaulted,
                   "changed_fields": [key for key in expected if expected[key] != original[key]]}
    elif kind in ("set_time_zone", "set_time_zone_and_dst"):
        zone = change["zone_index"]
        if type(zone) is not int or not 0 <= zone < ZONE_COUNT:
            raise ValueError("管理画面のタイムゾーン番号を指定してください。")
        if kind == "set_time_zone_and_dst":
            if type(change["active"]) is not bool:
                raise ValueError("夏時間の有効状態を指定してください。")
            expected["daylightSavingTime"]["active"] = change["active"]
        if expected["daylightSavingTime"]["active"] and zone not in DST:
            raise ValueError("夏時間が有効なため、非対応地域への変更を中止しました。")
        expected["timeZone"] = zone
    elif kind == "set_daylight_saving":
        if type(change["active"]) is not bool or expected["timeZone"] not in DST:
            raise ValueError("現在のタイムゾーンで夏時間を設定できません。")
        expected["daylightSavingTime"]["active"] = change["active"]
    else:
        servers = expected["ntp"]["server"]
        if not expected["ntp"]["active"]:
            raise ValueError("NTPが無効です。")
        if "server_number" in change and (type(number) is not int or not 1 <= number <= len(servers)):
            raise ValueError("現在のNTPサーバー番号を指定してください。")
        if kind == "delete_ntp_server":
            if len(servers) <= 1:
                raise ValueError("最後の時刻同期先は削除できません。")
            servers.pop(number - 1)
        else:
            host = change["ntp_host"]
            if not _host(host):
                raise ValueError("32文字以内のホスト名またはIPv4を指定してください。")
            if kind == "add_ntp_server":
                if len(servers) >= 3:
                    raise ValueError("時刻同期先は3件までです。")
                servers.append(host)
                number = len(servers)
            else:
                servers[number - 1] = host
            if len(set(s.lower() for s in servers)) != len(servers):
                raise ValueError("時刻同期先が重複しています。")
        warning += "同期先は非表示です。管理画面の番号と信頼できる同期先を照合してください。"
    if capture is not None:
        capture.update(original=original, expected=expected)
    return {"kind": kind, **details, "before": summary(original), "after_proposed": summary(expected),
            **({"server_number": number, "server_changed": original != expected} if number is not None else {}),
            "status": "already_configured" if original == expected else "preview_only",
            "changes_applied": False, "write_attempted": False, "can_apply": False,
            "write_verified_on_device": False, "warnings": [warning]}
