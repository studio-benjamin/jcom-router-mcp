"""Explicit allowlist of read-only administration panels."""
import json
import re
from collections import Counter
from copy import deepcopy
from pathlib import Path

import audit
import anonymous_sharing
import supplemental_reads
import scoped_reads
import admin_language
import ddns
import dmz
import docsis
import gateway_usage
import wireless
import wifi_restart
import remote_rules
import wps
import channel_usage
import connected_devices
import mesh_status
import firmware_settings
import operation_mode
import usb_eject
import alg
import screen_queries
import network_options
import ipv6_settings
import wan_settings
import wan_connection
import dhcp
import link_diagnostics
import system_settings
import firewall
import ip_filter
import port_trigger
from parental import lookup as managed_lookup
from parental import TABLES, mode_change_impact, summarize_table, trust_summary, target_summary as managed_target_summary
from device_rules import DEVICE_READS, DEVICE_STATUS, describe, target_summary as device_target_summary

CATALOG=json.loads(Path(__file__).with_name("read_catalog.json").read_text(encoding="utf-8"))
OPERATION_NAMES = (*CATALOG, *supplemental_reads.READS, *scoped_reads.READS, admin_language.READ, supplemental_reads.USER_LIST)
CATEGORIES=tuple(dict.fromkeys(e["category"] for e in CATALOG.values()))
PRIVATE=re.compile(r"password|passwd|passphrase|secret|token|credential|macaddress|username|pre.?shared|\bpin\b|wifikey|privatekey|publickey|psk|ssid(?:name)?$|host(?:name)?$|url|linklocal|e.?mail|serial|phone",re.I)
# Response keys can themselves be user-defined device, account or share names.
SUMMARY_FIELDS = frozenset("""
    active enabled disabled status state mode type level protocol direction priority
    account profiles threshold location interfaces devices rules list channels radios
    ssids day days startTime endTime id deviceId connected connectivity ipv6Connectivity
    switchMode connectionType networkType band security blocks advanced default
    ipv4 ipv6 dhcp dns lan wan bridge router leaseTime subnet startIP endIP ipAddress
    port ports startPort endPort externalPort internalPort serviceType services
    usb printer printers folders shares clients servers groups filters categories
    downstream upstream upload download bandwidth rate speed maxRules count
    model modelName hardwareVersion softwareVersion firmwareVersion version uptime
    wifi ethernet online available supported allowed blocked automatic success
""".split())
SAFE_ENUMS=frozenset("udp tcp both enabled disabled yes no connected disconnected auto manual always never high medium low bridge router up down on off ipv4 ipv6 allow block 2.4g 5g 6g".split())

def list_reads(category=None):
    if category is not None and category not in CATEGORIES:
        raise ValueError("カテゴリが見つかりません。")
    operations = [{"name": n, "category": x["category"], "status": "read"} for n, x in CATALOG.items()]
    operations.extend({"name": n, "category": group, "status": "experimental_read"}
                      for n, (group, _) in supplemental_reads.READS.items())
    operations.extend({"name": n, "category": "system", "status": "experimental_read",
                       "device_verified": False, "required_environment": key, "https_required": True}
                      for n, (_, key) in scoped_reads.READS.items())
    operations.append({"name": admin_language.READ, "category": "system", "status": "experimental_read",
                       "experimental_change_kind": admin_language.CHANGE})
    operations.append({"name": supplemental_reads.USER_LIST, "category": "security", "status": "experimental_read",
                       "required": ["account_type"], "account_types": list(supplemental_reads.ACCOUNT_PATHS)})
    for entry in operations:
        if entry["name"] in supplemental_reads.LOOKUP_TABLES:
            entry["optional"] = ["rule_id"]
        if entry["name"] in supplemental_reads.DELETE_KINDS:
            entry["experimental_delete_kind"] = supplemental_reads.DELETE_KINDS[entry["name"]]
    return {"categories": dict(Counter(x["category"] for x in operations)),
            "operations": [x for x in operations if category is None or x["category"] == category]}

def summarize_value(v,depth=0):
    if depth>5: return {"truncated":True}
    if type(v) is bool or v is None:return v
    if type(v) in (int,float):return {"type":"number"}
    if isinstance(v,str):return v if v.lower() in SAFE_ENUMS else {"type":"text"}
    if isinstance(v,list):
        return {"count":len(v),"sample_shape":summarize_value(v[0],depth+1) if v else None}
    if isinstance(v,dict):
        if not audit.response_ok(v):
            return {"format_unavailable": True}
        summary = {}
        omitted = 0
        for key, value in v.items():
            if not isinstance(key, str) or PRIVATE.search(key):
                continue
            if key not in SUMMARY_FIELDS:
                omitted += 1
                continue
            summary[key] = summarize_value(value, depth + 1)
        if omitted:
            summary["omitted_field_count"] = omitted
        return summary
    return {"type":"other"}

def _about_summary(data):
    summary = summarize_value(data) if isinstance(data, dict) else {"format_unavailable": True}
    try:
        summary.update(firmware_settings.installed(data))
    except ValueError:
        pass  # Keep the generic redacted summary for unknown firmware formats.
    return summary


def read_panel(request, operation, *, firmware=None, username=None, account_type=None, rule_id=None, cached_about=None):
    supplemental_reads.validate_lookup(operation, rule_id)
    supplemental_reads.validate_scope(operation, account_type)
    if operation in scoped_reads.READS:
        return scoped_reads.read(request, operation, firmware)
    if operation == supplemental_reads.USER_LIST:
        return supplemental_reads.account_count(request, account_type, firmware)
    if operation == admin_language.READ:
        return admin_language.panel(request, username, firmware)
    if operation in supplemental_reads.READS:
        return supplemental_reads.read(request, operation, firmware, rule_id=rule_id)
    if operation not in CATALOG:
        raise ValueError("許可された読み取り操作名だけ指定できます。")
    if operation == "about":
        data = cached_about if cached_about is not None else request(CATALOG[operation]["path"], auth=True)
        return {"operation": operation, "category": "system", "settings": _about_summary(data), "changes_applied": False,
                "note": "更新通知はホームの表示情報です。更新サーバーへの照会や更新開始は行いません。"}
    data=request(CATALOG[operation]["path"],auth=True,allow_list=True)
    if operation == "reboot_schedule_get":
        try:
            settings = system_settings.reboot_schedule(data)
        except ValueError:
            settings = {"format_unavailable": True}
        return {"operation": operation, "category": "system", "settings": settings,
                "changes_applied": False, "note": "ルーターに設定された曜日と時刻です。再起動は行いません。"}
    if operation in audit.RULE_TABLES:
        return {"operation": operation, "category": CATALOG[operation]["category"],
                "settings": audit.rule_table(operation, data), "changes_applied": False,
                "note": "宛先番号は今回の一覧内だけで有効です。外部からの到達性は確認していません。"}
    if operation in docsis.PANELS:
        settings = docsis.PANELS[operation](data)
        if all(value is None for value in settings.values()):
            settings["format_unavailable"] = True
        if operation == "docsis_channel_get" and {"downstream", "upstream"} <= set(settings["unavailable"]):
            settings["format_unavailable"] = True
        return {"operation": operation, "category": "line", "settings": settings,
                "changes_applied": False, "note": "機器の表示値です。通信や通話の成立は未確認です。"}
    if operation in ("open_sync_get", "physical_interfaces_get"):
        describe_status = gateway_usage.open_sync if operation == "open_sync_get" else gateway_usage.physical_links
        return {"operation": operation, "category": CATALOG[operation]["category"],
                "settings": describe_status(data), "changes_applied": False,
                "note": "管理画面の状態表示です。外部への疎通や証明書の有効性は未確認です。"}
    if operation == "connectivity":
        settings = summarize_value(data) if isinstance(data, dict) else {}
        settings["usb_device_count"] = gateway_usage.usb_count(data)
        return {"operation": operation, "category": CATALOG[operation]["category"],
                "settings": settings, "changes_applied": False}
    if operation == "devices_list":
        return {"operation": operation, "category": CATALOG[operation]["category"],
                "settings": connected_devices.summarize_connections(data), "changes_applied": False,
                "note": "端末一覧の行数を接続状態とネットワーク別に集計します。"}
    if operation == mesh_status.READ:
        return {"operation": operation, "category": CATALOG[operation]["category"],
                "settings": mesh_status.describe(data), "changes_applied": False,
                "note": "メッシュ一覧内の接続関係です。番号は今回の応答内だけで有効です。"}
    if operation == "wan_get":
        settings = summarize_value(data) if isinstance(data, dict) else {}
        settings.pop("wan0_connectivity", None)
        settings.pop("wan0_switch_mode", None)
        try:
            settings["wan0_switch_mode"] = wan_connection.switch_mode(data)
            status, _ = wan_connection.state(data)
            settings["wan0_connectivity"] = status
        except ValueError:
            pass
        return {"operation": operation, "category": "network", "settings": settings,
                "changes_applied": False, "note": "単一WANの接続表示です。外部への疎通は未確認です。"}
    if operation == supplemental_reads.PARENTAL_RULES:
        return {"operation": operation, "category": "security", "settings": supplemental_reads.parental_rules(data),
                "changes_applied": False, "note": "共通ルールの番号です。サイト・サービス・端末別の番号とは異なります。"}
    if operation == ddns.READ:
        try:
            settings = ddns.describe(data)
        except ValueError:
            settings = {"format_unavailable": True}
        return {"operation": operation, "category": "rules", "settings": settings,
                "changes_applied": False, "note": "ホスト名と認証情報は非表示です。"}
    if operation == remote_rules.READ:
        try:
            settings = remote_rules.describe(data)
        except ValueError:
            settings = {"format_unavailable": True}
        return {"operation": operation, "category": "security", "settings": settings,
                "changes_applied": False, "note": "許可元のIPは非表示です。"}
    if operation == usb_eject.READ:
        try:
            settings = usb_eject.describe(data)
        except ValueError:
            settings = {"format_unavailable": True}
        return {"operation": operation, "category": "media_qos", "settings": settings,
                "changes_applied": False, "note": "機器名や共有先は表示しません。番号は管理画面で照合してください。"}
    if operation == operation_mode.READ:
        return {"operation": operation, "category": "network", "settings": operation_mode.describe(data),
                "changes_applied": False}
    if operation == "wps_get":
        try:
            settings = wps.describe(data)
        except ValueError:
            settings = {"format_unavailable": True}
        return {"operation": operation, "category": "wifi", "settings": settings, "changes_applied": False}
    if operation == "firmware_get":
        try:
            settings = firmware_settings.preference(data)
        except ValueError:
            settings = {"format_unavailable": True}
        return {"operation": operation, "category": "system", "settings": settings, "changes_applied": False}
    if operation == dhcp.READ:
        settings = summarize_value(data) if isinstance(data, dict) else {}
        try:
            settings["dhcp_summary"] = dhcp.describe(data)
        except ValueError:
            settings["dhcp_summary"] = {"format_unavailable": True}
        return {"operation": operation, "category": "network", "settings": settings,
                "changes_applied": False, "note": "配布範囲はネットワークアドレスからの差で表示します。"}
    if operation == network_options.READ:
        return {"operation": operation, "category": "rules", "settings": network_options.describe(data),
                "changes_applied": False, "note": "不明な項目はnullで表示します。"}
    if operation in system_settings.READS.values():
        try:
            settings = system_settings.summary(system_settings.settings(operation, data))
        except ValueError:
            settings = {"format_unavailable": True}
        if operation == "log_get" and "facility" in settings:
            settings["admin_facility_options"] = list(system_settings.ADMIN_FACILITIES)
            settings["period_options"] = list(system_settings.PERIODS)
            settings["initial_facility"] = settings["facility"] or "event"
        if (operation == "log_get" and isinstance(data, dict) and isinstance(data.get("log"), list)
                and data.get("success", True) is True
                and not {"error", "errors", "errorCode", "failure"}.intersection(data)):
            settings["entry_count"] = len(data["log"])
            settings["severity_counts"] = system_settings.severity_counts(data["log"])
        return {"operation": operation, "category": "system", "settings": settings,
                "changes_applied": False, "note": "ログ本文、現在時刻と同期先は非表示です。"}
    if operation == "ssid_bandsteering_get":
        return {"operation": operation, "category": "wifi", "settings": wireless.steering_summary(data),
                "changes_applied": False}
    if operation == "interface_get":
        try:
            settings = {"bands": wireless.interfaces(data)}
        except ValueError:
            settings = {"format_unavailable": True}
        return {"operation": operation, "category": "wifi", "settings": settings, "changes_applied": False}
    if operation in firewall.READS.values():
        try:
            settings = firewall.describe_panel(data, operation.split("_")[1])
        except ValueError:
            settings = {"format_unavailable": True}
        return {"operation": operation, "category": "security", "settings": settings,
                "changes_applied": False, "note": "保護レベル別の方針です。サービス名・アドレスは非表示です。実際の通信可否は未確認です。"}
    if operation == "alg_get":
        try:
            states = alg.describe(data)
        except ValueError:
            states = {"format_unavailable": True}
        return {"operation": operation, "category": "rules", "settings": states, "changes_applied": False,
                "note": "対応サービスの有効状態のみ表示します。"}
    if operation == ip_filter.READ:
        try:
            settings = ip_filter.describe(data)
        except ValueError:
            settings = {"format_unavailable": True}
        return {"operation": operation, "category": "rules", "settings": settings, "changes_applied": False,
                "note": "名前とIPは非表示。管理画面とIDを照合してください。"}
    if operation == port_trigger.READ:
        try:
            settings = port_trigger.describe(data)
        except ValueError:
            settings = {"format_unavailable": True}
            if isinstance(data, dict) and isinstance(data.get("rules"), list):
                settings["count"] = len(data["rules"])
        return {"operation": operation, "category": "rules", "settings": settings, "changes_applied": False,
                "note": "ルール名は非表示。ポートの開放状況や到達性は確認していません。"}
    if operation in DEVICE_READS.values():
        try:
            settings = describe(operation, data)
        except ValueError:
            settings = {"format_unavailable": True}
            if isinstance(data, dict) and isinstance(data.get("rules"), list):
                settings["count"] = len(data["rules"])
        return {"operation": operation, "category": CATALOG[operation]["category"],
                "settings": settings, "changes_applied": False,
                "note": "端末名とMACは非表示。対象を特定できない場合は操作しないでください。"}
    if operation in TABLES:
        try:
            settings = summarize_table(operation, data)
            if operation == "managed_devices_get":
                settings["mode_change_impact"] = mode_change_impact(data, settings)
        except ValueError:
            settings = {"format_unavailable": True}
            if isinstance(data, dict):
                if type(data.get("active")) is bool:
                    settings["active"] = data["active"]
                if isinstance(data.get(TABLES[operation]), list):
                    settings["count"] = len(data[TABLES[operation]])
        if operation in ("managed_sites_get", "managed_services_get") and isinstance(data, dict):
            settings["trust_summary"] = trust_summary(data)
        return {"operation": operation, "category": CATALOG[operation]["category"],
                "settings": settings, "changes_applied": False,
                "note": "制限の対象名・MAC・URLは非表示。ルールIDと適用時間を管理画面で照合してください。"}
    return {"operation":operation,"category":CATALOG[operation]["category"],
            "settings":summarize_value(data),"changes_applied":False,
            "note":"自由入力の文字列・数値は伏せ、真偽値・既知の状態・配列件数のみ表示。設定変更は行いません。"}

# Inventory only. Never dispatch from frontend names or HTTP verbs.
FRONTEND = json.loads(Path(__file__).with_name("frontend_catalog.json").read_text(encoding="utf-8"))


SCREENS = json.loads(Path(__file__).with_name("screen_catalog.json").read_text(encoding="utf-8"))


NAVIGATION = json.loads(Path(__file__).with_name("frontend_navigation.json").read_text(encoding="utf-8"))
FRONTEND_FORMS = json.loads(Path(__file__).with_name("frontend_forms.json").read_text(encoding="utf-8"))
FRONTEND_BINDINGS = json.loads(Path(__file__).with_name("frontend_bindings.json").read_text(encoding="utf-8"))
DISPATCH_SUMMARY = json.loads(Path(__file__).with_name("frontend_dispatch.json").read_text(encoding="utf-8"))
FRONTEND_DISPATCH = DISPATCH_SUMMARY["api_sites"]
FRONTEND_UI_CALLS = json.loads(Path(__file__).with_name("frontend_ui_calls.json").read_text(encoding="utf-8"))
FRONTEND_ARGUMENTS = json.loads(Path(__file__).with_name("frontend_arguments.json").read_text(encoding="utf-8"))
UNVERIFIED = json.loads(Path(__file__).with_name("unverified.json").read_text(encoding="utf-8"))


EVIDENCE = ("call_site", "mapped_only", "store_only", "wrapper_only")


def coverage(section=None, screen=None, *, unverified_only=False, evidence=None):
    if evidence is not None and (unverified_only is not True or evidence not in EVIDENCE):
        raise ValueError("evidenceは未確認APIの確認範囲を指定してください。")
    if type(unverified_only) is not bool:
        raise ValueError("unverified_onlyには真偽値を指定してください。")
    if screen is not None:
        if section is not None or not isinstance(screen, str) or (screen != "all" and screen not in SCREENS):
            raise ValueError("screenには画面名またはallだけを指定してください。")
        if unverified_only:
            return _screen_gaps(screen, evidence)
        return {"screens": SCREENS if screen == "all" else {screen: SCREENS[screen]},
                **({"navigation": deepcopy(NAVIGATION)} if screen == "all" else {}),
                "changes_applied": False,
                "note": "menusはADMINの表示候補、menu_conditionsは画面と親メニューの動作モード・権限・WAN指定です。空のmodesは指定なし。実機の表示や操作権限は未確認です。"}
    if section is not None and (not isinstance(section, str) or section not in FRONTEND):
        raise ValueError("管理画面の分類を指定してください。")
    operations = []
    for group, methods in FRONTEND.items():
        if section is not None and group != section:
            continue
        for method, names in methods.items():
            for name in names:
                status = "unverified"
                if method == "DELETE" and name in supplemental_reads.DELETE_APIS:
                    status = "experimental_change"
                elif method == "GET" and name in (*supplemental_reads.READS, *scoped_reads.READS):
                    status = "experimental_read"
                elif method == "GET" and name in CATALOG:
                    status = "read"
                elif (group, name) in (("security", "generate_parental_report"), ("gateway", "get_login_captcha"),
                                      ("gateway", admin_language.READ)):
                    status = "experimental_read"
                elif (group, name) in (("gateway", "backup"), ("gateway", "restore"), ("gateway", "upgrade"), ("service", "log_save"),
                                      ("security", "download_parental_report"), ("security", "openvpn_download")):
                    status = "experimental_action"
                elif group == "gateway" and name in ("check_new_update", "reboot", "factory_reset"):
                    status = "experimental_action"
                elif group == "gateway" and name == "user_create":
                    status = "experimental_create"
                elif group == "gateway" and name in ("user_delete", "firmware_update", "devices_update", "login_captcha_update", "language_change"):
                    status = "experimental_change"
                elif group == "gateway" and name in ("devices_getOne", "upgrade_status", supplemental_reads.USER_LIST, *network_options.ACCOUNT_READS, *gateway_usage.PATHS):
                    status = "experimental_read"
                elif (group, name) in (("network", "wan_get_one"), ("network", "macclone_get"), ("service", "diagnostics_routehops")):
                    status = "experimental_read"
                elif group == "mediashare" and name in ("dlna_update", *anonymous_sharing.UPDATES):
                    status = "experimental_change"
                elif group == "mediashare" and name in ("dlna_scan", "usb_remove"):
                    status = "experimental_action"
                elif group == "network" and name == "qmode_update":
                    status = "experimental_change"
                elif group == "network" and name in ("connect_wan", "disconnect_wan", "switchmode_bridge", "switchmode_router"):
                    status = "experimental_action"
                elif group == "service" and name in link_diagnostics.ACTIONS:
                    status = "experimental_action"
                elif group == "wifi" and name in ("scan", "wps_activate", "wps_cancel", "restart", "restartAll", "radio_restore_default", "reset_default", "restore"):
                    status = "experimental_action"
                elif group == "wifi" and method == "GET" and name in (*wireless.SCREENS.values(), "scan_result", "ssid_accesscontrol_get"):
                    status = "experimental_read"
                elif group == "wifi" and name == "deactivation_create":
                    status = "experimental_create"
                elif group == "wifi" and name in ("deactivation_update", "ssid_active", "ssid_guest_delete", "ssid_update", "ssid_bandsteering_update", "radio_active", "radio_change",
                                                      "ssid_accesscontrol_delete_one", "ssid_accesscontrol_delete_all"):
                    status = "experimental_change"
                elif group == "gateway" and name in ("get_auth", "login", "logout"):
                    status = "session"
                elif group == "service" and name in DEVICE_STATUS:
                    status = DEVICE_STATUS[name]
                elif group == "service" and name in ("remote_access_allow_create", "portforwarding_create", "reservedip_create", "porttriggering_create", "port_ipfiltering_create"):
                    status = "experimental_create"
                elif group == "service" and name in ("remote_access_allow_delete", "remote_access_allow_update",
                                                      "remote_access_allow_list_update"):
                    status = "experimental_change"
                elif (group, name) in (("service", "networkOption_update"), ("service", "dmz_update"), ("service", "ddns_update"),
                                       ("gateway", "datetime_update"), ("service", "log_set_filter"),
                                       ("gateway", "reboot_schedule_update"), ("service", "upnp_update"), ("service", "alg_update"),
                                       ("network", "macclone_set"), ("network", "wan_change"), ("network", "wan_lan_ipv6_change"), ("network", "lan_update"), ("network", "frequency_update")):
                    status = "experimental_change"
                elif group == "security" and name in ("managed_sites_create", "managed_services_create", "managed_devices_create"):
                    status = "experimental_create"
                elif group == "security" and name in ("managed_sites_set", "managed_services_set", "managed_devices_set",
                                                        "firewall_ipv4_update", "firewall_ipv6_update", "firewall_ipv4_rule_delete"):
                    status = "experimental_change"
                elif group == "security" and name in {
                        op[:-3] + action for op in TABLES for action in ("update", "delete")}:
                    status = "experimental_change"
                elif group == "service" and name in (
                        "port_ipfiltering_patch", "port_ipfiltering_delete_one",
                        "porttriggering_patch", "porttriggering_delete_one",
                        "portforwarding_patch", "portforwarding_delete_one",
                        "reservedip_patch", "reservedip_delete_one"):
                    status = "experimental_change"
                entry = {"section": group, "name": name, "method": method, "status": status}
                if status == "unverified":
                    entry["reason"] = UNVERIFIED[group][name]
                    entry["frontend_bindings"] = deepcopy(FRONTEND_BINDINGS[name])
                    if group == "gateway" and name in FRONTEND_FORMS:
                        entry["frontend_form"] = deepcopy(FRONTEND_FORMS[name])
                    arguments = FRONTEND_ARGUMENTS[name]
                    entry["frontend_arguments"] = list(arguments) if arguments is not None else None
                elif unverified_only:
                    continue
                entry["mapped_ui_call_sites"] = FRONTEND_UI_CALLS[group][name]
                entry["direct_dispatch_sites"] = FRONTEND_DISPATCH.get(group, {}).get(name, 0)
                if evidence is None or _evidence_level(entry) == evidence:
                    operations.append(entry)
    return {"firmware": "2.1.5", "counts": dict(Counter(row["status"] for row in operations)),
            "operations": operations, "changes_applied": False,
            **({"evidence_counts": _pending_evidence(operations)} if unverified_only else {}),
            **({"dispatch_summary": deepcopy(DISPATCH_SUMMARY)} if section is None and not unverified_only else {}),
            "note": "管理画面コード内の関数一覧。未確認の候補を含み、機器で使える機能数とは異なります。"}


def _evidence_level(row):
    if row["mapped_ui_call_sites"] or row["direct_dispatch_sites"]:
        return "call_site"
    if row["mapped_ui_call_sites"] == 0:
        return "mapped_only"
    if row["frontend_arguments"] is not None:
        return "store_only"
    return "wrapper_only"


def _pending_evidence(operations):
    counts = dict.fromkeys(EVIDENCE, 0)
    for row in operations:
        counts[_evidence_level(row)] += 1
    return counts


def _screen_gaps(screen, evidence):
    # Editorial links by feature, independent of the static Vuex call-site evidence.
    pages = SCREENS if screen == "all" else {screen: SCREENS[screen]}
    links = {}
    for page, details in pages.items():
        for name in details.get("candidate_apis", []):
            links.setdefault(name, []).append(page)
    pending = coverage(unverified_only=True, evidence=evidence)["operations"]
    operations = [dict(row, candidate_screens=links.get(row["name"], [])) for row in pending
                  if screen == "all" or row["name"] in links]
    return {"firmware": "2.1.5", "changes_applied": False,
            "screens": {page: {"title": details["title"], "remaining": details["remaining"],
                               "menus": details["menus"], "menu_conditions": details["menu_conditions"]}
                        for page, details in pages.items()},
            "operations": operations, "counts": {"unverified": len(operations)},
            "evidence_counts": _pending_evidence(operations),
            "without_screen": sum(not row["candidate_screens"] for row in operations),
            "note": "機能別の関連候補です。画面からの呼び出しや実機対応は保証しません。"
                    "候補が0件でも未対応の操作や実機検証が残る場合があります。"
                    "allでは画面未割当の候補も含みます。"}


READABLE_SCREENS = tuple(name for name, page in SCREENS.items() if page["related_reads"] or page.get("experimental_reads"))


def read_screen(request, screen, *, firmware=None, username=None, cached_about=None, **options):
    """Read allowlisted panels, including the UI status queries that use POST."""
    if screen not in READABLE_SCREENS:
        raise ValueError("読み取りに対応した画面を指定してください。")
    screen_queries.validate(screen, options)
    page = SCREENS[screen]
    if screen == "PORT_FORWARDING" and "port" in options:
        panels, unavailable = {}, []
        operation = "portforwarding_list"
        try:
            if firmware != "2.1.5":
                raise ValueError
            table = request(CATALOG[operation]["path"], auth=True)
            panels["rule_matches"] = audit.forward_port_matches(table, **options)
        except (RuntimeError, ValueError):
            unavailable.append(operation)
        return {"screen": screen, "title": page["title"], "panels": panels, "unavailable": unavailable,
                "changes_applied": False, "note": "無効な常設転送も含めて外部・内部ポートを照合します。通信可否は判定しません。"}
    if screen == "PORT_TRIGGERING" and options:
        panels, unavailable = {}, []
        try:
            if firmware != "2.1.5":
                raise ValueError
            table = request(CATALOG[port_trigger.READ]["path"], auth=True)
            panels["rule_matches"] = port_trigger.port_matches(table, **options)
        except (RuntimeError, ValueError):
            unavailable.append(port_trigger.READ)
        return {"screen": screen, "title": page["title"], "panels": panels, "unavailable": unavailable,
                "changes_applied": False, "note": "無効な登録も含め送信側と着信側を照合します。現在の開放状態は判定しません。"}
    if screen == "FIREWALL" and options:
        panels, unavailable = {}, []
        for family in firewall.LEVELS:
            operation = firewall.READS["set_firewall_" + family]
            try:
                if firmware != "2.1.5":
                    raise ValueError
                table = request(CATALOG[operation]["path"], auth=True)
                panels[family] = firewall.port_matches(table, family, **options)
                if panels[family]["matches"] is None:
                    unavailable.append(operation)
            except (RuntimeError, ValueError):
                unavailable.append(operation)
        return {"screen": screen, "title": page["title"], "panels": panels, "unavailable": unavailable,
                "changes_applied": False, "note": "IPv4はレベル別、IPv6は共通の登録ルールを照合します。通信可否は判定しません。"}
    if screen == "ADVANCED_SETTING" and "restart_interfaces" in options:
        panels, unavailable = {}, []
        try:
            if firmware != "2.1.5":
                raise ValueError
            panels["restart_impact"] = wifi_restart.selection_impact(request, CATALOG, options["restart_interfaces"])
        except (RuntimeError, ValueError):
            unavailable.append("restart_impact")
        return {"screen": screen, "title": page["title"], "panels": panels,
                "unavailable": unavailable, "changes_applied": False,
                "note": "帯域選択の照合専用です。WPS受付中やルーターモード以外では照合できません。"}
    if screen in ("MANAGED_SITES", "MANAGED_SERVICES") and options and "lan_ipv4" not in options:
        operation, = page["related_reads"]
        panels, unavailable = {}, []
        try:
            if firmware != "2.1.5":
                raise ValueError
            table = request(CATALOG[operation]["path"], auth=True)
            panels["rule_matches"] = managed_lookup(operation, table, options)
        except (RuntimeError, ValueError):
            unavailable.append("rule_matches")
        return {"screen": screen, "title": page["title"], "panels": panels, "unavailable": unavailable,
                "changes_applied": False, "note": "無効な登録も含む照合結果です。通信可否は判定しません。"}
    if screen in audit.TARGET_SCREENS and "lan_ipv4" in options:
        panels, unavailable, values = {}, [], {}
        managed = screen in audit.MANAGED_TARGETS
        device_rules = screen in audit.DEVICE_TARGETS
        operations = list(page["related_reads"])
        if managed or device_rules:
            operations.append("devices_list")
        if firmware == "2.1.5":
            for operation in operations:
                try:
                    values[operation] = request(CATALOG[operation]["path"], auth=True, allow_list=True)
                except RuntimeError:
                    unavailable.append(operation)
            if not unavailable:
                try:
                    if device_rules:
                        table = operations[0]
                        devices = values["devices_list"]
                        ip = options["lan_ipv4"]
                        reservations = None
                        if (screen == "WOL" and isinstance(devices, list)
                                and any(isinstance(d, dict) and d.get("ipAddress") == ip
                                        and d.get("connected") is False for d in devices)):
                            try:
                                reservations = request(CATALOG["reservedip_list"]["path"], auth=True)
                            except RuntimeError:
                                unavailable.append("reservedip_list")
                        if not unavailable:
                            panels["target_summary"] = device_target_summary(
                                table, values[table], devices, ip, reservations)
                    elif managed:
                        table = operations[0]
                        panels["target_summary"] = managed_target_summary(
                            table, values[table], values["devices_list"], options["lan_ipv4"])
                    else:
                        panels["target_summary"] = audit.target_summary(screen, values, options["lan_ipv4"])
                        if screen == "PORT_FORWARDING":
                            for operation in ("devices_list", "reservedip_list"):
                                try:
                                    values[operation] = request(CATALOG[operation]["path"], auth=True, allow_list=True)
                                except RuntimeError:
                                    unavailable.append(operation)
                            binding = audit.forward_binding(values.get("devices_list"), values.get("reservedip_list"),
                                                            options["lan_ipv4"])
                            panels["target_summary"]["destination_binding"] = binding
                            if binding == "unavailable" and not unavailable:
                                unavailable.append("destination_binding")
                except ValueError:
                    unavailable.append("target_summary")
        else:
            unavailable.append("target_summary")
        return {"screen": screen, "title": page["title"], "panels": panels, "unavailable": unavailable,
                "changes_applied": False, "note": ("指定端末の設定です。通信可否や起動可否は判定しません。" if managed or device_rules else
                                                   "指定IPの設定だけを表示します。外部到達性は未確認です。")}
    if screen in screen_queries.QUERIES:
        return screen_queries.read(request, screen, page["title"], firmware, options)
    if screen == "CHANGE_PASSWORD":
        return {"screen": screen, "title": page["title"],
                **network_options.account_status(request, firmware, username),
                "note": "ログイン中のアカウントの状態のみ照会します。パスワード変更は未対応です。"}
    if screen == "DIAGNOSTICS":
        return link_diagnostics.screen(request, page["title"], firmware, CATALOG["lan_get"]["path"], **options)
    if screen == "CHECK":
        return network_options.checklist(request, CATALOG, page, firmware, username)
    panels = {}
    unavailable = []
    ipv6_data = {}
    steering = None
    devices = None
    mesh = mesh_target = None
    for operation in page["related_reads"]:
        try:
            if screen == "FIRMWARE_UPDATE" and operation == "about":
                data = cached_about if cached_about is not None else request(CATALOG["about"]["path"], auth=True)
                try:
                    panels[operation] = firmware_settings.installed(data)
                except ValueError:
                    unavailable.append(operation)
            elif screen == "HOMEPAGE" and operation == "about":
                data = cached_about if cached_about is not None else request(CATALOG["about"]["path"], auth=True)
                panels[operation] = _about_summary(data)
                if firmware == "2.1.5":
                    seconds = gateway_usage.uptime_seconds(data)
                    if seconds is None:
                        unavailable.append("uptime_seconds")
                    else:
                        panels["uptime_seconds"] = seconds
            elif screen == "HOMEPAGE" and operation == mesh_status.READ:
                mesh = request(CATALOG[operation]["path"], auth=True, allow_list=True)
            elif screen == "HOMEPAGE" and operation == "devices_list" and "lan_ipv4" in options:
                devices = request(CATALOG[operation]["path"], auth=True, allow_list=True)
                panels[operation] = connected_devices.summarize_connections(devices)
            elif operation == remote_rules.READ and "remote_source" in options:
                try:
                    if firmware != "2.1.5":
                        raise ValueError
                    table = request(CATALOG[operation]["path"], auth=True)
                    panels[operation] = remote_rules.describe(table, remote_source=options["remote_source"])
                except ValueError:
                    unavailable.append(operation)
            elif screen == "DMZ" and operation == "dmz_get" and options:
                current = options.get("current_destination")
                panel = "dmz_current" if current else "dmz_target"
                try:
                    data = request(CATALOG[operation]["path"], auth=True)
                    dmz.validate(data)
                    panels[operation] = {"active": data["active"]}
                    if firmware != "2.1.5":
                        raise ValueError
                    if current and not data["active"]:
                        panels[panel] = {"binding": "inactive", "external_reachability_tested": False}
                        continue
                    ip = data["destination"] if current else options["lan_ipv4"]
                    target = dmz.compare_target(request, CATALOG, data, ip)
                    if current:
                        del target["matches_active_destination"]
                    panels[panel] = target
                    if target["binding"] == "unavailable":
                        unavailable.append(panel)
                except (ValueError, RuntimeError):
                    unavailable.append(panel)
                    if operation not in panels:
                        unavailable.append(operation)
            elif screen == "PRIMARYWIRELESS" and operation == "ssid_bandsteering_get":
                steering = request(CATALOG[operation]["path"], auth=True, allow_list=True)
                panels[operation] = wireless.steering_summary(steering)
                if panels[operation].get("format_unavailable"):
                    unavailable.append(operation)
            elif screen == "IPV6":
                data = request(CATALOG[operation]["path"], auth=True)
                ipv6_data[operation.split("_")[0]] = data
                panels[operation] = summarize_value(data)
            else:
                panels[operation] = read_panel(request, operation)["settings"]
                if panels[operation].get("format_unavailable"):
                    unavailable.append(operation)
        except RuntimeError:
            unavailable.append(operation)
    if screen == "LOG_ANALYSIS" and options.get("named_log"):
        named = scoped_reads.read(request, "log_get_type", firmware, compare_filters=True)
        if named.get("unavailable"):
            unavailable.append("log_get_type")
        else:
            details = named["settings"]
            default = panels.get("log_get", {})
            filters = details["filters"]
            match = None
            if filters is not None and filters.keys() <= default.keys():
                match = all(default[k] == value for k, value in filters.items())
            panels["log_get_type"] = dict(details, filters_match=match, device_verified=False)
    if screen == "FIRMWARE_UPDATE":
        try:
            if firmware != "2.1.5":
                raise ValueError
            panels["wan_get_one"] = firmware_settings.wan_status(request(wan_settings.WAN, auth=True))
        except (RuntimeError, ValueError):
            unavailable.append("wan_get_one")
        try:
            if firmware != "2.1.5":
                raise ValueError
            panels["upgrade_status"] = firmware_settings.progress(request)
        except (RuntimeError, ValueError):
            unavailable.append("upgrade_status")
    if screen == "HOMEPAGE":
        gateway_usage.populate(request, firmware, panels, unavailable)
        if "lan_ipv4" in options:
            try:
                if firmware != "2.1.5":
                    raise ValueError
                panels["devices_getOne"] = connected_devices.detail(
                    request, CATALOG["devices_list"]["path"], devices, options["lan_ipv4"])
                mesh_target = connected_devices.resolve(devices, options["lan_ipv4"])["macAddress"].lower()
            except (RuntimeError, ValueError):
                unavailable.append("devices_getOne")
        if mesh_status.READ not in unavailable:
            panels[mesh_status.READ] = mesh_status.describe(mesh, mesh_target)
    if screen == "INTERNET_SETTING":
        summary = {}
        if firmware == "2.1.5":
            for key, path, describe_wan in (("wan_get_one", wan_settings.WAN, wan_settings.ipv4_summary),
                                            ("macclone_get", wan_settings.CLONE, wan_settings.clone_summary)):
                try:
                    summary.update(describe_wan(request(path, auth=True)))
                except (ValueError, RuntimeError):
                    unavailable.append(key)
        if summary:
            panels["wan_summary"] = summary
        else:
            unavailable.append("wan_summary")
    if screen == "IPV6" and not unavailable:
        try:
            panels["ipv6_summary"] = ipv6_settings.describe(ipv6_data)
        except ValueError:
            unavailable.append("ipv6_summary")
    if screen == "IPV6" and "lan_ipv4" in options:
        try:
            if firmware != "2.1.5" or "ipv6_summary" not in panels:
                raise ValueError
            devices = request(CATALOG["devices_list"]["path"], auth=True, allow_list=True)
            ip = options["lan_ipv4"]
            device = connected_devices._target(devices, ip)
            if (not all(connected_devices._valid_device(row) for row in devices)
                    or sum(row.get("ipAddress") == ip for row in devices) != 1):
                raise ValueError
            panels["target_summary"] = ipv6_settings.target_summary(ipv6_data, panels["ipv6_summary"], device)
        except (RuntimeError, ValueError):
            unavailable.append("target_summary")
    if screen in wireless.SCREENS:
        bands = panels.get("interface_get", {}).get("bands")
        operation = wireless.SCREENS[screen]
        if bands and firmware == "2.1.5":
            panels[operation] = wireless.read_details(request, screen, bands, unavailable, steering=steering)
        else:
            unavailable.append(operation)
    if (screen == "PRIMARYWIRELESS" and firmware == "2.1.5"
            and panels.get("ssid_bandsteering_get", {}).get("active") is True):
        if bands and len(bands) in (2, 3):
            panels["steering_disable_impact"] = wireless.steering_disable_impact(
                bands, panels["ssid_bandsteering_get"], panels["ssid_get"])
        else:
            unavailable.append("steering_disable_impact")
    if screen == "PRIMARYWIRELESS" and options.get("wps_readiness"):
        if bands and firmware == "2.1.5":
            panels["wps_readiness"] = wps.readiness(request, bands, panels["ssid_get"], panels.get("wps_get", {}))
        else:
            unavailable.append("wps_readiness")
    elif screen in ("PRIMARYWIRELESS", "GUESTWIRELESS") and options:
        wireless.read_ssid(request, screen, panels, unavailable, **options)
    if screen == "ADVANCED_SETTING" and "interface_id" in options:
        index = options["interface_id"]
        try:
            if firmware != "2.1.5" or not bands or index >= len(bands):
                raise ValueError
            panels["scan_result"] = channel_usage.read(request, index, bands[index])
        except (RuntimeError, ValueError):
            unavailable.append("scan_result")
    return {"screen": screen, "title": page["title"], "panels": panels,
            "unavailable": unavailable, "changes_applied": False,
            "note": "関連APIの匿名化要約です。画面全体の値や通信品質は判定できません。"}
