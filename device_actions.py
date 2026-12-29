"""Owner-selected gateway actions. A response does not prove completion."""
from state_snapshot import snapshot
from audit import response_ok
import wan_connection
import wifi_defaults
import wifi_schedule
import supplemental_reads
import guest_delete
import guest_edit
import primary_edit
import ddns
import dhcp
import firewall
import usb_eject
import private_export
import device_upload
import service_account
import dlna
import anonymous_sharing
import operation_mode
import network_options
import ipv6_settings
import parental

REBOOT = "reboot_router"
RESET = "factory_reset_router"
FIXED = {REBOOT: "/gateway/reboot", RESET: "/gateway/factoryReset", **wan_connection.ACTIONS}
NO_ARGUMENTS = (*FIXED, ddns.HOSTNAME, ddns.TOKEN, ddns.CREDENTIALS, ddns.SWITCH, ddns.INITIAL, *primary_edit.SHARED, *parental.ACTIVE_MODES, *network_options.FIXED_TIMERS, network_options.DISABLE, *device_upload.PATHS, *service_account.ACTIONS, wifi_defaults.ALL, wifi_defaults.RESTORE, *operation_mode.TARGETS, *dlna.ACTIONS, *anonymous_sharing.ACTIONS, private_export.LOG, private_export.NAMED_LOG, private_export.BACKUP, private_export.OPENVPN)
ACTIONS = (*NO_ARGUMENTS, *dhcp.ADDRESS_FIELDS, *network_options.TIMER_LIMITS, ipv6_settings.ACTIVE, *network_options.PORT_ACTIONS, *wifi_schedule.FIELDS, *guest_edit.FIELDS, *primary_edit.FIELDS, private_export.REPORT, wifi_defaults.ONE, guest_delete.KIND, usb_eject.KIND, firewall.DELETE)


def identity(about):
    serial = about.get("serialNo") if response_ok(about) else None
    if (not isinstance(serial, str) or not serial.strip() or about.get("modelName") != "HGJ310V4"
            or not response_ok(about.get("software")) or about["software"].get("version") != "2.1.5"):
        raise ValueError("対象機器の識別情報を確認できません。")
    return snapshot(serial)


def preview(request, catalog, change, about, username, capture, selected_file=None, selected_account=None):
    kind = change["kind"]
    fields = {"kind", "interface_id"} if kind == wifi_defaults.ONE else {"kind"}
    if kind == wifi_schedule.ADD:
        fields = {"kind", *wifi_schedule.COMMON}
    if kind == wifi_schedule.EDIT:
        selected = set(change).intersection(wifi_schedule.COMMON)
        if not selected:
            raise ValueError("変更する停止予定の項目を指定してください。")
        fields = {"kind", "rule_id", *selected}
    if kind == guest_delete.KIND:
        fields = {"kind", "interface_id", "ssid_index"}
    if kind == usb_eject.KIND:
        fields = {"kind", "usb_id"}
    if kind in primary_edit.FIELDS:
        fields = {"kind", *primary_edit.FIELDS[kind]}
    if kind in guest_edit.FIELDS:
        fields = {"kind", *guest_edit.FIELDS[kind]}
    if kind == firewall.DELETE:
        fields = {"kind", "rule_id"}
    if kind == private_export.REPORT:
        fields = {"kind", "report_type", "period"}
    if kind == ipv6_settings.ACTIVE:
        fields = {"kind", "active"}
    if kind in dhcp.ADDRESS_FIELDS:
        fields = {"kind", *dhcp.ADDRESS_FIELDS[kind]}
    if kind in network_options.TIMER_LIMITS:
        fields = {"kind", "timer_seconds"}
    if kind in network_options.PORT_ACTIONS:
        fields = {"kind", "management_port"}
    if set(change) != fields or not isinstance(username, str) or not username.strip():
        raise ValueError("管理者と操作に必要な引数を確認してください。")
    device = identity(about)
    if capture is not None:
        capture["identity"] = snapshot([device, username])
    if kind in dhcp.ADDRESS_FIELDS:
        if capture is not None:
            capture["lan_device"] = device
        return dhcp.preview_address(request, catalog, change, capture)
    if kind == ddns.INITIAL:
        return ddns.preview_initial(request, catalog[ddns.READ]["path"], capture, selected_account)
    if kind == ddns.SWITCH:
        return ddns.preview_switch(request, catalog[ddns.READ]["path"], capture, selected_account)
    if kind == ddns.CREDENTIALS:
        return ddns.preview_credentials(request, catalog[ddns.READ]["path"], capture, selected_account)
    if kind == ddns.TOKEN:
        return ddns.preview_token(request, catalog[ddns.READ]["path"], capture)
    if kind == ddns.HOSTNAME:
        return ddns.preview_hostname(request, catalog[ddns.READ]["path"], capture)
    if kind in parental.ACTIVE_MODES:
        return parental.preview_active_mode(request, catalog[parental.DEVICE_READ]["path"], kind, capture)
    if kind == ipv6_settings.ACTIVE:
        return ipv6_settings.preview_active(request, catalog, change, capture)
    if kind in network_options.TIMER_ACTIONS:
        return network_options.preview_timer(request, catalog, change, capture)
    if kind in (network_options.DISABLE, *network_options.PORT_ACTIONS):
        return network_options.preview_management(request, catalog, change, capture)
    if kind in wifi_schedule.FIELDS:
        return wifi_schedule.preview(request, supplemental_reads.READS[wifi_schedule.READ][1], change, capture)
    if kind in primary_edit.FIELDS:
        return primary_edit.preview(request, catalog, change, capture)
    if kind in primary_edit.SHARED:
        return primary_edit.preview_shared(request, catalog, kind, capture)
    if kind in guest_edit.FIELDS:
        return guest_edit.preview(request, catalog["interface_get"]["path"], change, capture)
    if kind == guest_delete.KIND:
        return guest_delete.preview(request, catalog["interface_get"]["path"], change, capture)
    if kind == usb_eject.KIND:
        return usb_eject.preview(request, catalog[usb_eject.READ]["path"], change, capture)
    if kind == firewall.DELETE:
        return firewall.preview_delete(request, catalog["firewall_ipv4_get"]["path"], change, capture)
    if kind in service_account.ACTIONS:
        return service_account.preview(request, kind, selected_account, username, device, capture)
    if kind in device_upload.PATHS:
        return device_upload.preview(kind, selected_file, device, capture)
    if kind in private_export.PATHS:
        return private_export.preview(request, catalog, change, capture)
    if kind in anonymous_sharing.ACTIONS:
        return anonymous_sharing.preview(request, kind, capture)
    if kind in dlna.ACTIONS:
        return dlna.preview(request, kind, capture)
    if kind in operation_mode.TARGETS:
        if capture is not None:
            capture["mode_device"] = device
        return operation_mode.preview(request, catalog[operation_mode.READ]["path"], kind, capture)
    if kind in wifi_defaults.ACTIONS:
        return wifi_defaults.preview(request, catalog, change, capture, device)
    if capture is not None:
        capture.update(endpoint=FIXED[kind], original=device)
    if kind in wan_connection.ACTIONS:
        if capture is not None:
            capture["wan_device"] = device
        return wan_connection.preview(request, catalog, kind, capture)
    reset = kind == RESET
    warning = ("工場出荷時に初期化します。Wi-Fi・管理者の認証設定や転送・予約などが失われる可能性があります。"
               "現地での再設定手段を確保してください。" if reset else "ルーター本体を再起動します。")
    return dict(kind=kind, status="preview_only", before={"device_identified": True},
                after_proposed={"factory_reset": reset, "service_interruption_expected": True},
                warnings=[warning + "通信と管理接続が切断される可能性があります。"],
                write_attempted=False, changes_applied=False, can_apply=False,
                write_verified_on_device=False, action_verified=False)


def execute(request, catalog, plan, result, captured, fetch=None):
    if result["kind"] in dhcp.ADDRESS_FIELDS:
        return dhcp.execute_address(request, catalog, plan, result, captured,
                                    lambda about: identity(about) == captured["lan_device"])
    if result["kind"] in (ddns.HOSTNAME, ddns.TOKEN, ddns.CREDENTIALS, ddns.SWITCH, ddns.INITIAL):
        return ddns.execute(request, plan, result, captured["ddns_payload"])
    if result["kind"] in parental.ACTIVE_MODES:
        return parental.execute_active_mode(request, plan, result)
    if result["kind"] == ipv6_settings.ACTIVE:
        return ipv6_settings.execute(request, catalog, plan, result)
    if result["kind"] in (*network_options.TIMER_ACTIONS, network_options.DISABLE, *network_options.PORT_ACTIONS):
        return network_options.execute_management(request, catalog, plan, result)
    if result["kind"] in wifi_schedule.FIELDS:
        return wifi_schedule.execute(request, plan, result, captured["schedule_table"])
    if result["kind"] in service_account.ACTIONS:
        return service_account.execute(request, plan, result, captured)
    if result["kind"] in device_upload.PATHS:
        return device_upload.execute(request, plan, result, captured["device_upload_data"], identity)
    if result["kind"] in private_export.PATHS:
        return private_export.execute(request, plan, result, fetch)
    if result["kind"] == usb_eject.KIND:
        return usb_eject.execute(request, plan, result, captured["usb_payload"])
    if result["kind"] == firewall.DELETE:
        return firewall.execute_delete(request, plan, result)
    if result["kind"] in anonymous_sharing.ACTIONS:
        return dlna.execute(request, plan, result, captured["share_payload"])
    if result["kind"] in dlna.ACTIONS:
        return dlna.execute(request, plan, result, captured["dlna_payload"])
    if result["kind"] in (*primary_edit.FIELDS, *primary_edit.SHARED):
        return primary_edit.execute(request, catalog, plan, result, captured["primary_payload"])
    if result["kind"] in guest_edit.FIELDS:
        return guest_edit.execute(request, plan, result, captured["guest_payload"])
    if result["kind"] == guest_delete.KIND:
        return guest_delete.execute(request, plan, result)
    if result["kind"] in operation_mode.TARGETS:
        return operation_mode.execute(request, plan, result, catalog["about"]["path"],
                                      lambda about: identity(about) == captured["mode_device"])
    if result["kind"] in wifi_defaults.ACTIONS:
        return wifi_defaults.execute(request, catalog, plan, result, identity)
    if result["kind"] in wan_connection.ACTIONS:
        return wan_connection.execute(request, catalog, plan, result,
                                      lambda about: identity(about) == captured["wan_device"])
    result.update(status="device_action_uncertain", write_attempted=True, changes_applied=None,
                  write_response_received=False, same_device_reachable=None)
    accepted = False
    try:
        reply = request(plan.path, {}, auth=True, method="POST")
        result["write_response_received"] = True
        accepted = ("error" not in reply and not reply.get("errors") and reply.get("success", True) is True
                    and isinstance(reply.get("location"), str) and bool(reply["location"].strip())
                    and all(type(reply.get(k)) is int and reply[k] > 0 for k in ("retryAfter", "maxRetry")))
    except RuntimeError:
        pass
    # Never follow a response location or reauthenticate after a possible reset.
    try:
        result["same_device_reachable"] = identity(request(plan.read_path, auth=True)) == plan.original
    except (RuntimeError, ValueError):
        pass
    if accepted and result["same_device_reachable"]:
        result["status"] = "device_action_response_received"
    result["warnings"].append("操作の完了・復旧は未確認です。再送せず現地で状態を確認してください。")
    return result
