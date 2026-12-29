"""Fixed status queries from the 2.1.5 UI. No file downloads or raw report data."""
import parental
import remote_rules
from audit import TARGET_SCREENS, ip_address, response_ok
from link_diagnostics import POLL_LIMIT
from system_settings import PERIODS

TYPES = {"all": 0, "sites": 1, "services": 2, "devices": 3}
QUERIES = {"REPORTS": "generate_parental_report", "CAPTCHA": "get_login_captcha"}


CAPTCHA_PATH = "/gateway/users/login_captcha"
CAPTCHA_CHANGE = "set_login_captcha"


def captcha_status(request):
    reply = request(CAPTCHA_PATH, {}, auth=True, method="POST")
    if not response_ok(reply) or type(reply.get("captcha_use")) is not bool:
        raise ValueError("画像認証の状態が不明です。")
    return {"active": reply["captcha_use"]}


def preview_captcha(request, change, capture):
    if set(change) != {"kind", "active"} or type(change["active"]) is not bool:
        raise ValueError("画像認証の有効・無効だけを指定してください。")
    before = captcha_status(request)
    after = {"active": change["active"]}
    if capture is not None:
        capture.update(original=before, expected=after)
    warning = ("有効化後はCLI・MCPで再ログインできなくなる可能性があります。"
               if change["active"] else "無効化するとログイン時の保護が弱まります。")
    return {"kind": CAPTCHA_CHANGE, "before": before, "after_proposed": after,
            "status": "already_configured" if before == after else "preview_only",
            "write_attempted": False, "changes_applied": False, "can_apply": False,
            "write_verified_on_device": False, "warnings": [warning]}


def validate(screen, options):
    if options and (screen in ("FIREWALL", "PORT_TRIGGERING")
                    or (screen == "PORT_FORWARDING" and isinstance(options, dict) and "port" in options)):
        if (not isinstance(options, dict) or set(options) != {"port", "protocol"}
                or type(options["port"]) is not int or not 1 <= options["port"] <= 65535
                or options["protocol"] not in ("TCP", "UDP")):
            raise ValueError("照合するポート番号とTCPまたはUDPを指定してください。")
        return
    if screen == "ADVANCED_SETTING" and isinstance(options, dict) and set(options) == {"restart_interfaces"}:
        indices = options["restart_interfaces"]
        if (not isinstance(indices, list) or not 1 <= len(indices) <= 3
                or any(type(i) is not int or i not in range(3) for i in indices)
                or len(set(indices)) != len(indices)):
            raise ValueError("照合する帯域番号を0〜2から重複なく指定してください。")
        return
    if (screen in ("MANAGED_SITES", "MANAGED_SERVICES") and isinstance(options, dict)
            and options and "lan_ipv4" not in options):
        parental.validate_lookup(screen, options)
        return
    if screen == "REMOTE_ACCESS" and isinstance(options, dict) and set(options) == {"remote_source"}:
        remote_rules.source_address(options["remote_source"])
        return
    if screen == "DMZ" and isinstance(options, dict) and set(options) == {"current_destination"}:
        if options["current_destination"] is not True:
            raise ValueError("現在のDMZ転送先の照合にはtrueを指定してください。")
        return
    if screen == "LOG_ANALYSIS" and isinstance(options, dict) and set(options) == {"named_log"}:
        if options["named_log"] is not True:
            raise ValueError("種別指定ログの照会にはtrueを指定してください。")
        return
    if screen == "PRIMARYWIRELESS" and isinstance(options, dict) and set(options) == {"wps_readiness"}:
        if options["wps_readiness"] is not True:
            raise ValueError("WPSの事前確認にはtrueを指定してください。")
        return
    if screen in ("PRIMARYWIRELESS", "GUESTWIRELESS") and options:
        if not isinstance(options, dict) or set(options) != {"interface_id", "ssid_index"}:
            raise ValueError("無線インターフェース番号とSSID番号を併せて指定してください。")
        interface, index = options["interface_id"], options["ssid_index"]
        guest = screen == "GUESTWIRELESS"
        if (type(interface) is not int or type(index) is not int
                or interface not in range(2 if guest else 3) or (index < 1 if guest else index != 0)):
            raise ValueError("メインはSSID番号0、ゲストは一覧の正の番号を指定してください。")
        return
    if screen == "DIAGNOSTICS" and isinstance(options, dict) and set(options) == {"route_checks"}:
        if type(options["route_checks"]) is not int or not 1 <= options["route_checks"] <= POLL_LIMIT:
            raise ValueError(f"経路結果の照会回数は1〜{POLL_LIMIT}の整数で指定してください。")
        return
    if screen in ("HOMEPAGE", "DMZ", "IPV6", *TARGET_SCREENS) and isinstance(options, dict) and set(options) == {"lan_ipv4"}:
        if not ip_address({"ipAddress": options["lan_ipv4"]}):
            raise ValueError("接続端末のLAN内IPv4を指定してください。")
        return
    if screen == "ADVANCED_SETTING" and isinstance(options, dict) and set(options) == {"interface_id"}:
        if type(options["interface_id"]) is not int or options["interface_id"] not in range(3):
            raise ValueError("無線インターフェース番号を確認してください。")
        return
    if not isinstance(options, dict) or set(options) - {"report_type", "period"}:
        raise ValueError("未対応の画面引数です。")
    if screen != "REPORTS" and options:
        raise ValueError("種類と期間はREPORTSだけで指定できます。")
    for key, allowed in (("report_type", TYPES), ("period", PERIODS)):
        if key in options and (not isinstance(options[key], str) or options[key] not in allowed):
            raise ValueError("レポートの種類と期間を確認してください。")


def generate_report(request, report_type="all", period="today"):
    body = {"type": TYPES[report_type], "period": PERIODS[period]}
    data = request("/security/parentalControl/generate", body, auth=True, method="POST")
    rows = data.get("report") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not response_ok(data):
        raise ValueError("レポート形式が不明です。")
    counts = dict.fromkeys(("sites", "services", "devices", "unknown"), 0)
    for row in rows:
        status = row.get("status") if response_ok(row) else None
        key = {0: "sites", 1: "services", 2: "devices"}.get(status) if type(status) is int else None
        counts[key or "unknown"] += 1
    # The selection uses 1..3, whereas the returned status codes use 0..2.
    outside = sum(count for name, count in counts.items()
                  if report_type != "all" and name not in (report_type, "unknown"))
    return {"report_type": report_type, "period": period, "entry_count": len(rows), "blocked": counts,
            "outside_requested_type": outside, "period_verified": False}


def read(request, screen, title, firmware, options):
    validate(screen, options)
    operation = QUERIES[screen]
    panels, unavailable = {}, []
    if firmware != "2.1.5":
        unavailable.append(operation)
    else:
        try:
            if screen == "REPORTS":
                panels[operation] = generate_report(request, **options)
            else:
                panels[operation] = captcha_status(request)
        except (ValueError, RuntimeError):
            unavailable.append(operation)
    return {"screen": screen, "title": title, "panels": panels, "unavailable": unavailable,
            "changes_applied": False, "note": "管理画面の照会用POSTです。本文や画像、認証情報は返しません。"}
