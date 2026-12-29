"""Whitelisted settings with known UI fields. No mutating requests."""

from change_contract import FIRMWARE
from inventory import CATALOG
import wireless
import remote_rules
import supplemental_reads
import admin_language
import ddns
import ssid_access
import wps
import channel_usage
import wifi_restart
import wifi_defaults
import wifi_schedule
import guest_delete
import guest_edit
import primary_edit
import usb_eject
import private_export
import dlna
import anonymous_sharing
import operation_mode
import device_actions
import parental
import wan_connection
import connected_devices
import dmz
import screen_queries
import firmware_settings
import alg
import network_options
import ipv6_settings
import wan_settings
import dhcp
import link_diagnostics
import system_settings
import firewall
import ip_filter
import port_trigger
from device_rules import DEVICE_READS, preview_device
from docsis import frequency_mhz
from parental import EDIT_READS, preview_edit, TABLE_READS, preview_table, ACTIONS, CREATIONS, DAYS, TRUST_ACTIONS, preview_add, preview_managed, preview_trust

READS = {"set_vpn_passthrough": network_options.READ, "set_guest_wifi": "interface_get", "set_alg": "alg_get", **DEVICE_READS, **TABLE_READS, **EDIT_READS, **ACTIONS, **CREATIONS, **TRUST_ACTIONS, "reboot_schedule": "reboot_schedule_get", "upnp": "upnp_get", "initial_frequency": "frequency_get"}


READS.update(dict.fromkeys(link_diagnostics.ACTIONS, "wan_get_one"))
READS.update(dict.fromkeys(firmware_settings.FIELDS, "firmware_get"))
READS.update({kind: spec[0] for kind, spec in supplemental_reads.DELETIONS.items()})
READS.update(dict.fromkeys(remote_rules.FIELDS, remote_rules.READ))
READS[ddns.KIND] = READS[ddns.HOSTNAME] = READS[ddns.TOKEN] = READS[ddns.CREDENTIALS] = READS[ddns.SWITCH] = READS[ddns.INITIAL] = ddns.READ
READS[admin_language.CHANGE] = admin_language.READ
READS[dmz.KIND] = "dmz_get"
READS.update(dict.fromkeys(network_options.SWITCHES, network_options.READ))
READS[screen_queries.CAPTCHA_CHANGE] = "get_login_captcha"
READS[connected_devices.RENAME] = "devices_list"
READS.update(dict.fromkeys(wps.ACTIONS, "wps_get"))
READS.update(dict.fromkeys(device_actions.ACTIONS, "about"))
READS.update(dict.fromkeys(parental.ACTIVE_MODES, parental.DEVICE_READ))
READS.update(dict.fromkeys(operation_mode.TARGETS, operation_mode.READ))
READS.update(dict.fromkeys(wan_connection.ACTIONS, "wan_get"))
READS.update(dict.fromkeys(dlna.ACTIONS, dlna.READ))
READS.update({kind: service + "_get" for kind, (service, _) in anonymous_sharing.ACTIONS.items()})
READS.update(dict.fromkeys(wifi_schedule.FIELDS, wifi_schedule.READ))
READS.update(dict.fromkeys((*network_options.TIMER_ACTIONS, network_options.DISABLE, *network_options.PORT_ACTIONS), network_options.READ))
READS[private_export.OPENVPN] = "vpn_server_get"
READS[private_export.LOG] = "log_get"
READS[private_export.NAMED_LOG] = "log_get_type"
READS[usb_eject.KIND] = usb_eject.READ
READS.update(dict.fromkeys(primary_edit.SHARED, primary_edit.SHARED_READ))
READS.update(dict.fromkeys(primary_edit.FIELDS, "interface_get"))
READS.update(dict.fromkeys(guest_edit.FIELDS, "interface_get"))
READS[guest_delete.KIND] = "interface_get"
READS.update(dict.fromkeys(wifi_defaults.ACTIONS, "interface_get"))
READS.update(dict.fromkeys(wifi_restart.ACTIONS, "interface_get"))
READS[channel_usage.ACTION] = "interface_get"
READS.update(dict.fromkeys(ssid_access.FIELDS, "interface_get"))
READS.update(dict.fromkeys(wireless.RADIO_FIELDS, "interface_get"))
READS.update(dict.fromkeys(wan_settings.FIELDS, "wan_get_one"))
READS.update(dict.fromkeys((ipv6_settings.ACTIVE, *ipv6_settings.FIELDS), "lan_get"))
READS.update(dict.fromkeys((*dhcp.FIELDS, *dhcp.ADDRESS_FIELDS), dhcp.READ))
READS.update(system_settings.READS)
READS.update(firewall.READS)
READS[firewall.DELETE] = "firewall_ipv4_get"
READS.update(dict.fromkeys(ip_filter.OPERATIONS, ip_filter.READ))
READS.update(dict.fromkeys(port_trigger.OPERATIONS, port_trigger.READ))


def preview_setting(request, change, firmware, *, capture=None, diagnostic_target=None, username=None, about=None, selected_file=None, selected_account=None):
    if firmware != FIRMWARE:
        raise RuntimeError("対象はファームウェア2.1.5のみです。")
    kind = change.get("kind")
    if isinstance(kind, str) and kind in device_actions.ACTIONS:
        return device_actions.preview(request, CATALOG, change, about, username, capture, selected_file, selected_account)
    if kind == ddns.KIND:
        return ddns.preview(request, CATALOG[ddns.READ]["path"], change, capture)
    if kind == admin_language.CHANGE:
        return admin_language.preview(request, change, username, capture)
    if isinstance(kind, str) and kind in link_diagnostics.ACTIONS:
        return link_diagnostics.preview(request, change, diagnostic_target, capture, CATALOG["lan_get"]["path"])
    if isinstance(kind, str) and kind in wan_settings.FIELDS:
        return wan_settings.preview(request, CATALOG, change, capture)
    if isinstance(kind, str) and kind in ipv6_settings.FIELDS:
        return ipv6_settings.preview(request, CATALOG, change, capture)
    if isinstance(kind, str) and kind in dhcp.FIELDS:
        return dhcp.preview(request, CATALOG, change, capture)
    if isinstance(kind, str) and kind in ip_filter.OPERATIONS:
        return ip_filter.preview(request, CATALOG, change, capture)
    if isinstance(kind, str) and kind in firewall.READS:
        return firewall.preview(request, CATALOG, change, capture)
    if isinstance(kind, str) and kind in system_settings.READS:
        return system_settings.preview(request, CATALOG[READS[kind]]["path"], change, capture)
    if isinstance(kind, str) and kind in firmware_settings.FIELDS:
        return firmware_settings.preview(request, CATALOG[READS[kind]]["path"], change, capture)
    if kind == screen_queries.CAPTCHA_CHANGE:
        return screen_queries.preview_captcha(request, change, capture)
    if kind == connected_devices.RENAME:
        return connected_devices.preview(request, CATALOG, change, capture)
    if isinstance(kind, str) and kind in wps.ACTIONS:
        return wps.preview(request, CATALOG, change, capture)
    if kind in wifi_restart.ACTIONS:
        return wifi_restart.preview(request, CATALOG, change, capture)
    if kind == channel_usage.ACTION:
        return channel_usage.preview(request, CATALOG[READS[kind]]["path"], change, capture)
    if isinstance(kind, str) and kind in wireless.RADIO_FIELDS:
        return wireless.preview_radio(request, CATALOG, change, capture)
    if isinstance(kind, str) and kind in ssid_access.FIELDS:
        return ssid_access.preview(request, CATALOG, change, capture)
    if kind == "set_guest_wifi":
        return wireless.preview(request, CATALOG[READS[kind]]["path"], change, capture)
    if isinstance(kind, str) and kind in supplemental_reads.DELETIONS:
        return supplemental_reads.preview_delete(request, change, capture, CATALOG)
    if isinstance(kind, str) and kind in remote_rules.FIELDS:
        return remote_rules.preview(request, CATALOG, change, capture)
    if kind == dmz.KIND:
        return dmz.preview(request, CATALOG, change, capture)
    if kind in ("set_vpn_passthrough", *network_options.SWITCHES):
        return network_options.preview(request, CATALOG[READS[kind]]["path"], change, capture)
    if kind == "set_alg":
        return alg.preview(request, CATALOG[READS[kind]]["path"], change, capture)
    if isinstance(kind, str) and kind in port_trigger.OPERATIONS:
        return port_trigger.preview_trigger(request, CATALOG, change, capture)
    if isinstance(kind, str) and kind in DEVICE_READS:
        return preview_device(request, CATALOG[READS[kind]]["path"], CATALOG["devices_list"]["path"],
                              change, capture)
    if isinstance(kind, str) and kind in EDIT_READS:
        return preview_edit(request, CATALOG[READS[kind]]["path"], CATALOG["devices_list"]["path"], change, capture)
    if isinstance(kind, str) and kind in CREATIONS:
        return preview_add(request, CATALOG[READS[kind]]["path"], CATALOG["devices_list"]["path"],
                           change, capture)
    if isinstance(kind, str) and kind in TABLE_READS:
        return preview_table(request, CATALOG[READS[kind]]["path"], change, capture)
    if isinstance(kind, str) and kind in TRUST_ACTIONS:
        return preview_trust(request, CATALOG[READS[kind]]["path"], CATALOG["devices_list"]["path"],
                             change, capture)
    if isinstance(kind, str) and kind in ACTIONS:
        return preview_managed(request, CATALOG[READS[kind]]["path"], change, capture)
    if kind == "initial_frequency":
        mhz = change.get("frequency_mhz")
        if (set(change) != {"kind", "frequency_mhz"} or type(mhz) is not int
                or frequency_mhz({"initialFrequency": mhz}) is None):
            raise ValueError("初期周波数は85〜1002 MHzの整数で指定してください。")
        data = request(CATALOG[READS[kind]]["path"], auth=True)
        current = frequency_mhz(data)
        if current is None or set(data) != {"initialFrequency"}:
            raise RuntimeError("初期周波数の単位または設定形式を確認できません。")
        if capture is not None:
            capture.update(data)
        return {"kind": kind, "before": {"frequency_mhz": current},
                "after_proposed": {"frequency_mhz": mhz},
                "status": "already_configured" if mhz == current else "preview_only",
                "changes_applied": False, "write_attempted": False, "can_apply": False,
                "write_verified_on_device": False,
                "warnings": ["初期周波数の変更で再起動や回線切断が起きる可能性があります。事業者の指定値を確認してください。"]}
    scheduled = kind == "reboot_schedule"
    if scheduled:
        fields = set(change) - {"kind"}
        if (not fields or not fields <= {"active", "day", "start_time"}
                or ("active" in change and type(change["active"]) is not bool)
                or ("day" in change and change["day"] not in DAYS)
                or ("start_time" in change and not system_settings.valid_hour(change["start_time"]))):
            raise ValueError("再起動予定の有効状態・曜日・毎正時の時刻のうち1項目以上を指定してください。")
    elif kind != "upnp" or set(change) != {"kind", "active"} or type(change["active"]) is not bool:
        raise ValueError("有効状態を指定してください。")
    data = request(CATALOG[READS[kind]]["path"], auth=True)
    if not isinstance(data, dict) or type(data.get("active")) is not bool:
        raise RuntimeError("有効状態を取得できません。")
    before = {"active": data["active"]}
    if scheduled:
        try:
            before = system_settings.reboot_schedule(data)
        except ValueError as exc:
            raise RuntimeError(str(exc)) from None
    if capture is not None:
        capture.update(data)
    after = {key: change.get(key, value) for key, value in before.items()}
    return {"kind": kind, "before": before, "after_proposed": after,
            "status": "already_configured" if before == after else "preview_only",
            "changes_applied": False, "write_attempted": False, "can_apply": False,
            "write_verified_on_device": False,
            "changed_fields": [key for key in before if before[key] != after[key]],
            "warnings": ["予定の再起動中は通信が切断されます。" if scheduled else
                         "UPnPの変更はLAN端末による自動ポート転送に影響します。"]}
