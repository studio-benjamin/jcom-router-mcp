"""Process-local, single-use approval for an existing rule or setting."""
from copy import deepcopy
from dataclasses import dataclass
import secrets
import time
from typing import Optional, Union

from change_contract import _mac, _same, response_ok, verify_forward_context, verify_forward_destination
from inventory import CATALOG
from state_snapshot import snapshot as state_snapshot
import ipv6_settings
import wan_settings
import wireless
import remote_rules
import supplemental_reads
import admin_language
import ddns
import ssid_access
import wps
import channel_usage
import wifi_restart
import device_actions
import connected_devices
import dmz
import network_options
import screen_queries
import firmware_settings
import dhcp
import link_diagnostics
import system_settings
import firewall
import forward_presets
import ip_filter
import port_trigger
from device_rules import DEVICE_READS, connection
from parental import EDIT_READS, TABLE_READS, ACTIONS, CREATIONS, TABLES, TRUST_ACTIONS, managed_payload, trust_identity, verify_add
from rule_preview import ALIGN, FORWARD_EDITS, METHODS, RESERVATION_EDITS, TOGGLES, preview_rule
from setting_preview import READS, preview_setting


@dataclass(repr=False)
class Plan:
    path: str
    method: str
    body: Optional[Union[dict, list]]
    read_path: str
    original: Union[dict, list]
    expected: Union[dict, list]
    identity: list


def _rule_plan(snapshot, change, row):
    kind = change["kind"]
    forward = kind.endswith("_forward")
    table = snapshot["forwarded" if forward else "reservation"]
    path = CATALOG["portforwarding_list" if forward else "reservedip_list"]["path"]
    expected = deepcopy(table)
    target = next(r for r in expected["rules"] if r["id"] == row["id"])
    ip = change["lan_ipv4"]
    identity = [[d.get("id"), d.get("macAddress")] for d in snapshot["devices"]
                if d.get("ipAddress") == ip and d.get("connected") is True]
    identity.extend([[r.get("id"), r.get("macAddress")] for r in snapshot["reservation"]["rules"]
                     if r.get("ipAddress") == ip])
    if kind in RESERVATION_EDITS:
        identity.append(state_snapshot(snapshot["dmz"]))
    body = {}
    if kind.startswith("delete_"):
        expected["rules"].remove(target)
    elif forward:
        fields = {"id", "active", "serviceType", "localPort", "externalPort", "ipAddress", "protocol"}
        if (set(row) != fields or not isinstance(row["serviceType"], str)
                or any(not isinstance(row[k], dict) or set(row[k]) != {"start", "end"}
                       for k in ("localPort", "externalPort"))):
            raise ValueError("転送ルールの編集形式を確認できません。")
        if kind in TOGGLES:
            target["active"] = TOGGLES[kind]
        elif kind == "preset_forward":
            name = change["service_preset"]
            start, end, protocol = forward_presets.PRESETS[name]
            target.update(serviceType=name, protocol=protocol, localPort=dict(start=start, end=end),
                          externalPort=dict(start=start, end=end))
        elif kind == "change_protocol_forward":
            target["protocol"] = change["new_protocol"]
        elif kind == "change_external_forward":
            target["externalPort"] = dict.fromkeys(("start", "end"), change["new_external_port"])
        elif kind == "rename_forward":
            target["serviceType"] = change["new_rule_label"]
        elif kind == "resize_forward":
            for field in ("localPort", "externalPort"):
                target[field] = {"start": change["new_range_start"], "end": change["new_range_end"]}
        elif kind == "retarget_forward":
            destination = change["new_lan_ipv4"]
            target["ipAddress"] = destination
            identity.append(state_snapshot([
                [d.get("id"), d.get("macAddress")] for d in snapshot["devices"]
                if d.get("ipAddress") == destination and d.get("connected") is True]))
        else:
            target["localPort"] = dict.fromkeys(("start", "end"), change["new_internal_port"])
        body = deepcopy(target)
        if kind in TOGGLES:
            # The UI rebuilds switch requests from displayed "start-end" strings.
            del body["id"]
            body["protocol"] = body["protocol"].lower()
            for key in ("externalPort", "localPort"):
                body[key] = {field: str(port) for field, port in body[key].items()}
    else:
        live_ip = change["new_lan_ipv4"] if kind == ALIGN else ip
        device = connected_devices._target(snapshot["devices"], live_ip)
        if (type(device.get("id")) is not int or not isinstance(device.get("name"), str)
                or ("deviceId" in row and not _same(row["deviceId"], device["id"]))
                or sum(_mac(d.get("macAddress")) == _mac(row["macAddress"])
                       for d in snapshot["devices"]) != 1):
            raise ValueError("予約の端末識別情報を確認できません。")
        body = {"ipAddress": change["new_lan_ipv4"], "macAddress": row["macAddress"],
                "deviceId": device["id"], "deviceName": device["name"]}
        target.update({k: v for k, v in body.items() if k in target})
    if kind in FORWARD_EDITS:
        # Only the plan digest is retained between preview and approval.
        if "triggers" not in snapshot:
            raise ValueError("ポートトリガー一覧の照合が必要です。")
        identity.extend(snapshot[key] for key in ("reservation", "lan", "upnp", "triggers"))
    return Plan(f"{path}/{row['id']}", METHODS[kind], body, path, table, expected, identity)


def _setting_plan(change, data):
    kind = change["kind"]
    if kind in device_actions.ACTIONS:
        return Plan(data["endpoint"], data.get("method", "POST"), data.get("body", {}),
                    data.get("read_path", CATALOG["about"]["path"]),
                    data["original"], data.get("expected", {}), [data["identity"]])
    if kind in wps.ACTIONS:
        return Plan(data["endpoint"], "POST", {}, CATALOG["wps_get"]["path"], data["original"], {}, data["identity"])
    if kind == channel_usage.ACTION or kind in wifi_restart.ACTIONS:
        # Compare client counts and membership at approval only. A restart can disconnect clients.
        identity = [data["connection_summary"]] if kind in wifi_restart.ACTIONS else []
        return Plan(data["endpoint"], "POST", {}, CATALOG["interface_get"]["path"], data["original"], {}, identity)
    if kind in link_diagnostics.ACTIONS:
        return Plan(data["endpoint"], "POST", data["body"], link_diagnostics.WAN, data["original"], {}, [])
    if kind in wan_settings.FIELDS:
        return Plan(data["endpoint"], "PUT", data["body"], wan_settings.WAN,
                    data["original"], data["expected"], data.get("identity", []))
    if kind == admin_language.CHANGE:
        return Plan(admin_language.PATH, "PUT", data["body"], admin_language.PATH,
                    data["original"], data["expected"], data["identity"])
    if kind == screen_queries.CAPTCHA_CHANGE:
        return Plan(screen_queries.CAPTCHA_PATH, "PUT", {"captcha_use": change["active"]},
                    screen_queries.CAPTCHA_PATH, data["original"], data["expected"], [])
    if kind in supplemental_reads.DELETIONS:
        return Plan(data["endpoint"], "DELETE", {}, data["read_path"], data["original"], data["expected"], [])
    path = CATALOG[READS[kind]]["path"]
    if kind == ddns.KIND:
        # Bind the full configuration via digests. Never retain the DDNS form in the ticket.
        return Plan(path, "PUT", {"active": change["active"]}, path, data["original"], data["expected"], [])
    if kind == connected_devices.RENAME:
        return Plan(data["endpoint"], "PUT", data["body"], path, data["original"], data["expected"], [])
    if kind in firmware_settings.FIELDS:
        check = kind == firmware_settings.CHECK
        return Plan(firmware_settings.CHECK_PATH if check else path, "POST" if check else "PUT",
                    data["body"], path, data["original"], data["expected"], [])
    if kind in ipv6_settings.FIELDS:
        return Plan(data["endpoint"], "PUT", data["body"], path, data["original"], data["expected"], [])
    if kind in wireless.RADIO_FIELDS:
        return Plan(data["endpoint"], data["method"], data["body"], data["read_path"],
                    data["original"], data["expected"], data["identity"])
    if kind in ssid_access.FIELDS:
        return Plan(data["endpoint"], data["method"], {}, data["read_path"], data["original"], data["expected"], [])
    if kind == "set_guest_wifi":
        return Plan(data["endpoint"], "POST", data["body"], data["read_path"],
                    data["original"], data["expected"], data["identity"])
    if kind in remote_rules.FIELDS:
        return Plan(data["endpoint"], data["method"], data["body"], path, data["original"],
                    data["expected"], data["identity"])
    if kind == dmz.KIND:
        return Plan(path, "PUT", deepcopy(data["expected"]), path, data["original"], data["expected"], data["identity"])
    if kind in ("set_alg", "set_vpn_passthrough", *network_options.SWITCHES) or kind in system_settings.READS:
        return Plan(path, "PUT", deepcopy(data["expected"]), path, data["original"], data["expected"], [])
    if (kind in DEVICE_READS or kind in port_trigger.OPERATIONS
            or kind in ip_filter.OPERATIONS or kind in firewall.READS or kind in dhcp.FIELDS):
        read_path = CATALOG["devices_list"]["path"] if kind == "wake_device" else path
        return Plan(data["endpoint"], data["method"], data["body"], read_path, data["original"],
                    data["expected"], data["identity"])
    if kind in CREATIONS:
        return Plan(path, "POST", data["body"], path, data["table"], {}, data["identity"])
    if kind in EDIT_READS:
        return Plan(f"{path}/{change['rule_id']}", "PUT", data["body"], path,
                    data["table"], data["expected"], data["identity"])
    if kind in TABLE_READS:
        return Plan(path, "PUT", data["body"], path, data["table"], data["expected"], [])
    if kind in TRUST_ACTIONS:
        # The frontend PUTs the original table, changing just one trust entry.
        expected = deepcopy(data["table"])
        target = next(t for t in expected["trust"] if t["deviceId"] == data["device_id"])
        target["active"] = change["active"]
        return Plan(path, "PUT", deepcopy(expected), path, data["table"], expected,
                    [data["device_id"], data["mac"]])
    if kind in ACTIONS:
        method, body, expected = managed_payload(change, data)
        return Plan(f"{path}/{change['rule_id']}", method, body, path, data, expected, [])
    if kind == "initial_frequency":
        value = change["frequency_mhz"]
        if isinstance(data["initialFrequency"], str):
            value = str(value)
        expected = {"initialFrequency": value}
        return Plan(path, "PUT", dict(expected), path, data, expected, [])
    if kind == "reboot_schedule":
        expected = dict(data, active=change.get("active", data["active"]),
                        day=[change.get("day", data["day"][0])],
                        startTime=change.get("start_time", data["startTime"]))
        body = {"active": expected["active"], "day": expected["day"][0], "startTime": expected["startTime"]}
    else:
        expected = dict(data, active=change["active"])
        # The UI sends a copy of the current UPnP settings with only active changed.
        body = deepcopy(expected)
    return Plan(path, "PUT", body, path, data, expected, [])


def _verify(expected, actual):
    if "rules" not in expected:
        return _same(expected, actual)
    if not isinstance(actual, dict) or not isinstance(actual.get("rules"), list):
        return False
    def ordered(table):
        rows = table["rules"]
        if any(not isinstance(r, dict) or type(r.get("id")) is not int for r in rows):
            return None
        return dict(table, rules=sorted(rows, key=lambda r: r["id"]))
    wanted = ordered(expected)
    return wanted is not None and _same(wanted, ordered(actual))


class ChangeSession:
    """One outstanding preview per router process, retained for at most five minutes."""
    def __init__(self, *, device_action=None):
        self.device_action = device_action
        self.pending = None

    def remember(self, result, change, comparison, ttl):
        ticket = secrets.token_hex(16)
        self.pending = (ticket, time.monotonic() + ttl, deepcopy(change), deepcopy(comparison))
        return dict(result, preview_id=ticket, expires_in_seconds=ttl)

    def consume(self, preview_id=None, confirm=False, **extra):
        pending, self.pending = self.pending, None
        if (extra or confirm is not True or not pending or not isinstance(preview_id, str)
                or preview_id != pending[0] or time.monotonic() >= pending[1]):
            raise ValueError("有効な直近のプレビューIDと明示承認が必要です。")
        return pending[2], pending[3], pending[1]

    def evaluate(self, request, change, firmware, snapshot=None, approved=None, *, diagnostic_target=None, username=None, about=None, fetch=None, selected_file=None, selected_account=None):
        self.pending = None
        captured = {}
        if snapshot is None:
            result = preview_setting(request, change, firmware, capture=captured, diagnostic_target=diagnostic_target, username=username, about=about, selected_file=selected_file, selected_account=selected_account)
        else:
            result = preview_rule(snapshot, change, firmware, capture=captured)
        result["write_verified_on_device"] = False
        if result["status"] != "preview_only":
            if approved is not None:
                raise ValueError("変更前の状態が変わったため送信を中止しました。")
            return result
        if change["kind"] in device_actions.ACTIONS and change["kind"] != self.device_action:
            raise ValueError("この操作には起動時の個別許可が必要です。")
        plan = (_setting_plan(change, captured) if snapshot is None
                else _rule_plan(snapshot, change, captured))
        # Rule and WAN plans contain private tables or device identifiers. Rebuild the
        # payload on approval and compare the digest before using that fresh plan.
        digest_only = (snapshot is not None or change["kind"] in ip_filter.OPERATIONS
                       or change["kind"] in wan_settings.FIELDS or change["kind"] in link_diagnostics.ACTIONS)
        comparison = state_snapshot(vars(plan)) if digest_only else plan
        if approved is None:
            ttl = result["before"]["seconds_remaining"] if change["kind"] == wps.CANCEL else 300
            if change["kind"] in (link_diagnostics.STOP, *wifi_restart.ACTIONS, *device_actions.ACTIONS):
                ttl = 30
            return self.remember(result, change, comparison, ttl)
        old, deadline = approved
        unchanged = (_same(old, comparison) if digest_only
                     else _same(vars(old), vars(comparison)))
        if time.monotonic() >= deadline or not unchanged:
            raise ValueError("期限切れまたは設定差分があるため送信を中止しました。")
        if change["kind"] in wps.ACTIONS:
            if change["kind"] == wps.CANCEL and abs(deadline - time.monotonic() - result["before"]["seconds_remaining"]) > 2:
                raise ValueError("WPS受付の残り時間が一致しません。")
            return wps.execute(request, CATALOG, plan, result)
        if change["kind"] == firmware_settings.CHECK:
            return firmware_settings.check(request, plan, result)
        if change["kind"] in device_actions.ACTIONS:
            return device_actions.execute(request, CATALOG, plan, result, captured, fetch)
        if change["kind"] in ipv6_settings.FIELDS:
            return ipv6_settings.execute(request, CATALOG, plan, result)
        if change["kind"] in wifi_restart.ACTIONS:
            return wifi_restart.execute(request, CATALOG, plan, result)
        if change["kind"] == ddns.KIND:
            return ddns.execute(request, plan, result, captured["body"])
        if change["kind"] == channel_usage.ACTION:
            return channel_usage.execute(request, plan, result)
        if change["kind"] in link_diagnostics.ACTIONS:
            return link_diagnostics.execute(request, plan, result)
        result.update(write_attempted=True, changes_applied=None, status="write_outcome_uncertain")
        reply = None
        try:
            body = plan.body
            if change["kind"] == admin_language.CHANGE:
                body = dict(body, id=username)
            reply = request(plan.path, body, auth=True, method=plan.method)
            result["write_response_received"] = True
        except RuntimeError:
            result["write_response_received"] = False
        if change["kind"] == "wake_device":
            try:
                devices = request(plan.read_path, auth=True, allow_list=True)
                connected = connection(devices, plan.body["macAddress"])
            except RuntimeError:
                connected = None
            result.update(connected_after_request=connected, wake_verified=False)
            if response_ok(reply):
                result["status"] = "wake_response_received"
            else:
                result["warnings"].append("送信結果は不明です。再送せず端末の状態を確認してください。")
            return result
        try:
            list_response = change["kind"] in ("set_alg", "set_guest_wifi")
            if change["kind"] in remote_rules.FIELDS:
                actual = remote_rules.read(request, CATALOG)
            elif change["kind"] in ssid_access.FIELDS:
                actual = ssid_access.read(request, CATALOG, change)
            elif change["kind"] == admin_language.CHANGE:
                actual = {"language": admin_language.current(request, username)}
            elif change["kind"] == screen_queries.CAPTCHA_CHANGE:
                actual = screen_queries.captcha_status(request)
            elif change["kind"] == connected_devices.RENAME:
                actual = connected_devices.read(request, CATALOG)
            elif change["kind"] in wireless.RADIO_FIELDS:
                actual = wireless.radio_state(request, CATALOG, change["interface_id"])
            elif change["kind"] in wan_settings.FIELDS:
                actual = wan_settings.read(request, CATALOG)
            elif list_response:
                actual = request(plan.read_path, auth=True, allow_list=True)
            else:
                actual = request(plan.read_path, auth=True)
            if change["kind"] in remote_rules.FIELDS:
                verified = remote_rules.verify(actual, change["kind"], plan)
            elif change["kind"] in system_settings.READS:
                verified = _same(plan.expected, system_settings.settings(READS[change["kind"]], actual))
            elif change["kind"] in ("set_guest_wifi", *supplemental_reads.DELETIONS, *ssid_access.FIELDS,
                                   connected_devices.RENAME, firmware_settings.AUTO,
                                   *wan_settings.FIELDS, *wireless.RADIO_FIELDS):
                verified = _same(plan.expected, state_snapshot(actual))
            elif change["kind"] in RESERVATION_EDITS:
                destination = request(CATALOG["dmz_get"]["path"], auth=True)
                verified = _verify(plan.expected, actual) and state_snapshot(destination) == plan.identity[-1]
                if verified and change["kind"] == ALIGN:
                    devices = request(CATALOG["devices_list"]["path"], auth=True, allow_list=True)
                    ip = change["new_lan_ipv4"]
                    client = connected_devices._target(devices, ip)
                    verified = (_same(client["id"], plan.body["deviceId"])
                                and _mac(client["macAddress"]) == _mac(plan.body["macAddress"])
                                and sum(d.get("ipAddress") == ip for d in devices) == 1
                                and not any(d.get("ipAddress") == change["lan_ipv4"] for d in devices))
            elif change["kind"] in firewall.READS or change["kind"] in METHODS:
                verified = (_verify(plan.expected, actual) if change["kind"] in METHODS
                            else _same(plan.expected, state_snapshot(actual)))
            elif change["kind"] in dhcp.PREFIXES:
                verified = _same(plan.expected, actual)
                if verified:
                    bindings = dhcp.subnet_bindings(request, CATALOG, actual, change["kind"], plan.original)
                    verified = _same(plan.identity, bindings)
            elif change["kind"] in dhcp.FIELDS and plan.identity:
                verified = (_same(plan.expected, actual)
                            and _same(plan.identity, dhcp.pool_bindings(request, CATALOG, plan.original, actual)))
            elif list_response or change["kind"] in dhcp.FIELDS:
                verified = _same(plan.expected, actual)
            elif change["kind"] in ("add_port_trigger", "add_ip_filter") or (change["kind"] in DEVICE_READS and change["kind"].startswith("add_")):
                verified = verify_add(plan.original, actual, "rules", plan.body)
            elif change["kind"] in CREATIONS:
                key = TABLES[CREATIONS[change["kind"]]]
                verified = verify_add(plan.original, actual, key, plan.body)
            else:
                verified = _verify(plan.expected, actual)
                if change["kind"] == dmz.KIND:
                    if verified and change["active"]:
                        verified = _same(plan.identity, dmz.identity(request, CATALOG, change["lan_ipv4"]))
            if verified and change["kind"] in TRUST_ACTIONS:
                verified = _same(plan.identity, trust_identity(
                    request, CATALOG["devices_list"]["path"], change["lan_ipv4"]))
            if verified and change["kind"] == "set_guest_wifi" and change["active"]:
                bands = wireless.interfaces(request(CATALOG["interface_get"]["path"], auth=True))
                verified = _same(plan.identity, wireless.guest_radio_identity(
                    request, bands, change["interface_id"]))
            if verified and change["kind"] in ip_filter.OPERATIONS and plan.identity:
                verified = _same(plan.identity, ip_filter.lan_identity(request, CATALOG))
            if verified and change["kind"] in port_trigger.OPERATIONS and plan.identity:
                verified = _same(plan.identity, port_trigger.external_state(
                    request, CATALOG, result["after_proposed"]["forward"]))
            if verified and change["kind"] in FORWARD_EDITS and response_ok(reply):
                verified = (verify_forward_destination(request, snapshot["reservation"], plan.body["ipAddress"])
                            and verify_forward_context(request, snapshot))
        except (RuntimeError, RecursionError, ValueError):
            verified = False
        result["settings_match"] = verified
        if verified and response_ok(reply):
            result.update(status="applied_readback_verified", changes_applied=True)
        else:
            result["warnings"].append("結果不明です。再送せず管理画面で確認してください。")
        return result
