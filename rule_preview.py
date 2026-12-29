"""Describe changes to one existing rule. No network transport or public rule IDs."""
import re

import connected_devices
import dmz
import forward_presets
from change_plan import _reservation_target
from port_trigger import PROTOCOLS

from audit import ip_address, ports
from change_contract import FIRMWARE, _check_lan, _mac, _table, prepare

BASE = ("kind", "lan_ipv4")
FORWARD = (*BASE, "external_port", "protocol")
ALIGN = "align_reservation_to_current_ip"
RESERVATION_EDITS = ("edit_reservation", ALIGN, "delete_reservation")
TOGGLES = {"enable_forward": True, "disable_forward": False}
RULE_FIELDS = {
    **dict.fromkeys(TOGGLES, FORWARD),
    "preset_forward": (*FORWARD, "service_preset"),
    "change_protocol_forward": (*FORWARD, "new_protocol"),
    "rename_forward": (*FORWARD, "new_rule_label"),
    "change_external_forward": (*FORWARD, "new_external_port"),
    "edit_forward": (*FORWARD, "new_internal_port"),
    "retarget_forward": (*FORWARD, "new_lan_ipv4"),
    "resize_forward": (*FORWARD, "external_port_end", "new_range_start", "new_range_end"),
    "delete_forward": FORWARD,
    "edit_reservation": (*BASE, "new_lan_ipv4"),
    ALIGN: (*BASE, "new_lan_ipv4"),
    "delete_reservation": BASE,
}

RANGE_OPTIONAL = (*TOGGLES, "preset_forward", "delete_forward", "retarget_forward", "change_protocol_forward", "rename_forward")
FORWARD_EDITS = tuple(k for k in RULE_FIELDS if k.endswith("_forward") and k not in ("delete_forward", "disable_forward"))
METHODS = dict.fromkeys(RULE_FIELDS, "PUT")
METHODS.update(delete_forward="POST", delete_reservation="DELETE")


def preview_rule(snapshot, change, firmware, *, capture=None):
    if firmware != FIRMWARE:
        raise RuntimeError("対象はファームウェア2.1.5のみです。")
    kind = change.get("kind")
    if not isinstance(kind, str) or kind not in METHODS:
        raise ValueError("対応する編集・削除操作を指定してください。")
    forward = kind.endswith("_forward")
    expected = set(RULE_FIELDS[kind])
    if kind in RANGE_OPTIONAL and "external_port_end" in change:
        expected.add("external_port_end")
    if set(change) != expected:
        raise ValueError("操作に必要な引数だけ指定してください。")
    ip = change["lan_ipv4"]
    if not ip_address({"ipAddress": ip}) or not _check_lan(snapshot["lan"], ip):
        raise ValueError("対象LANの端末IPv4を指定してください。")
    result = {"kind": kind, "method": METHODS[kind], "status": "review",
              "changes_applied": False, "write_attempted": False, "can_apply": False,
              "write_verified_on_device": False, "warnings": []}

    def stop(message):
        result["warnings"].append(message)
        return result

    reservations = _table(snapshot, "reservation")
    forwards = _table(snapshot, "forwarded")
    devices = _table(snapshot, "devices")
    mappings = _table(snapshot, "upnp")
    table = forwards if forward else reservations
    ids = [r.get("id") for r in table]
    if any(type(i) is not int or i < 0 for i in ids) or len(set(ids)) != len(ids):
        return stop("ルールIDを一意に確認できません。")
    matches = [r for r in table if r.get("ipAddress") == ip]
    if forward:
        port = change["external_port"]
        protocol = change["protocol"]
        if type(port) is not int or not 1 <= port <= 65535 or protocol not in PROTOCOLS:
            raise ValueError("外部ポートとTCP、UDP、TCP/UDPのいずれかを指定してください。")
        end = change.get("external_port_end", port)
        if type(end) is not int or not port <= end <= 65535:
            raise ValueError("外部終了ポートは開始ポート以上、65535以下で指定してください。")
        if any(not ports(r.get("externalPort")) for r in table):
            return stop("既存の外部ポートを判定できません。")
        matches = [r for r in matches if ports(r["externalPort"]) == [port, end]
                   and str(r.get("protocol")).upper() == protocol]
    if len(matches) != 1:
        return stop("該当するルールを1件に特定できません。")
    row = matches[0]
    before = {"lan_ipv4": ip}
    after = None
    if forward:
        local = ports(row.get("localPort"))
        if not local or type(row.get("active")) is not bool or (local[0] != local[1] and port == end):
            return stop("転送の内部ポートまたは有効状態を確認できません。")
        before.update(external_port=port, internal_port=local[0], protocol=protocol, active=row["active"])
        if end != port:
            if local != [port, end]:
                return stop("管理画面と同じ内部・外部の範囲を確認できません。")
            before.update(external_port_end=end, internal_port_end=local[1])
            if kind == "delete_forward":
                result["warnings"].append("指定範囲全体の転送が削除され、通信が途切れる場合があります。")
        if kind in TOGGLES:
            after = dict(before, active=TOGGLES[kind])
            if not isinstance(row.get("serviceType"), str) or not row["serviceType"].strip():
                return stop("転送ルール名を確認できません。")
            if kind == "enable_forward" and not row["active"]:
                if "triggers" not in snapshot:
                    return stop("ポートトリガーの着信範囲を確認できません。")
                result["warnings"].append("指定したポートへの外部からの着信を再び許可する可能性があります。")
            elif kind == "disable_forward" and row["active"]:
                result["warnings"].append("ルールを残して転送を停止します。通信が途切れる場合があります。")
        if kind in FORWARD_EDITS and not (kind == "enable_forward" and row["active"]):
            if kind in ("preset_forward", "change_protocol_forward", "change_external_forward", "rename_forward") and "triggers" not in snapshot:
                return stop("ポートトリガーの着信範囲を確認できません。")
            new_port = change.get("new_internal_port", local[0])
            destination = change.get("new_lan_ipv4", ip)
            if kind == "retarget_forward":
                if (not ip_address({"ipAddress": destination}) or not _check_lan(snapshot["lan"], destination)
                        or destination.split(".")[:3] != snapshot["lan"]["ipv4"]["ipAddress"].split(".")[:3]
                        or not 1 <= int(destination.split(".")[-1]) <= 254):
                    raise ValueError("管理画面で指定できる同一LAN内の転送先IPv4が必要です。")
                if "triggers" not in snapshot:
                    return stop("ポートトリガーの着信範囲を確認できません。")
                result["warnings"].append("同じ外部ポートへの通信が変更先端末に届きます。公開先を確認してください。")
            candidate = dict(kind="add_static_forward", lan_ipv4=destination, external_port=port,
                             internal_port=new_port, protocol=protocol)
            if kind == "change_protocol_forward":
                candidate["protocol"] = change["new_protocol"]
                result["warnings"].append("元のプロトコルの転送が停止し、別のサービスが外部から利用できる場合があります。")
            elif kind == "change_external_forward":
                candidate["external_port"] = change["new_external_port"]
                result["warnings"].append("元の外部ポートでの転送が停止し、新しい外部ポートに切り替わります。")
            elif kind == "rename_forward":
                label = change["new_rule_label"]
                if not isinstance(label, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", label):
                    raise ValueError("ルール名は英数字・ハイフン・下線の1〜32文字で指定してください。")
                if any(not isinstance(r.get("serviceType"), str) or
                       (r is not row and r["serviceType"].strip().casefold() == label.casefold()) for r in forwards):
                    return stop("ルール名が重複しているか、既存の名前を確認できません。")
            if end != port:
                candidate["external_port_end"] = end
            if kind == "resize_forward":
                start, last = change["new_range_start"], change["new_range_end"]
                if (type(start) is not int or type(last) is not int or not 1 <= start <= last <= 65535
                        or (end == port and start == last) or local != [port, end]):
                    raise ValueError("内外が同じ転送で、変更前後の少なくとも一方に複数ポートを指定してください。")
                if "triggers" not in snapshot:
                    return stop("ポートトリガーの着信範囲を確認できません。")
                candidate.update(external_port=start, internal_port=start, external_port_end=last)
                result["warnings"].append("範囲全体を置き換えます。外部から接続できるポートが変わる場合があります。")
            if kind == "preset_forward":
                name = change["service_preset"]
                candidate = forward_presets.expand(dict(kind="add_static_forward", lan_ipv4=ip, service_preset=name))
                forward_presets.ensure_unique(forwards, name, row)
                result["warnings"].append("サービス名・内外ポート・プロトコルをまとめて置き換えます。公開先を確認してください。")
            # Reuse creation checks with only the selected row removed.
            reduced = dict(snapshot, forwarded=dict(snapshot["forwarded"],
                           rules=[r for r in forwards if r is not row]))
            checked = prepare(reduced, candidate, firmware)
            if checked["status"] != "request_draft_only":
                return stop("変更後の転送先、予約、ポート競合を確認してください。")
            after = dict(before, internal_port=new_port, lan_ipv4=destination,
                         external_port=candidate["external_port"], protocol=candidate["protocol"])
            if kind == "enable_forward":
                after["active"] = True
            if kind == "preset_forward":
                before["service_preset"] = (forward_presets.matching_preset(row["serviceType"], row["protocol"], local)
                                            if local == [port, end] else None)
                after = dict(checked["after_proposed"], lan_ipv4=ip, active=row["active"], service_preset=name)
                if end != port:
                    before["port_count"] = end - port + 1
            if kind == "rename_forward":
                before["label_changed"] = False
                after["label_changed"] = row["serviceType"] != label
            if kind == "resize_forward":
                before.update(external_port_end=end, internal_port_end=end, port_count=end - port + 1)
                after.update(checked["after_proposed"], external_port_end=last, internal_port_end=last,
                             port_count=last - start + 1)
    else:
        destination = snapshot.get("dmz")
        try:
            dmz.validate(destination)
        except ValueError:
            return stop("DMZの転送先を照合できません。")
        if destination["active"] and destination["destination"] in (ip, change.get("new_lan_ipv4")):
            return stop("このIPはDMZの転送先です。予約を変更できません。")
        mac = _mac(row.get("macAddress"))
        if not mac or sum(_mac(r.get("macAddress")) == mac for r in reservations) != 1:
            return stop("予約端末を一意に識別できません。")
        if any(not ip_address(r) or not _mac(r.get("macAddress")) for r in reservations):
            return stop("予約一覧に未対応の行があります。")
        if any(r.get("ipAddress") == ip or not ip_address(r) for r in forwards):
            return stop("この予約を参照する可能性のある常設転送があります。")
        if any(r.get("ipAddress") == ip or not ip_address(r) for r in mappings):
            return stop("UPnP転送の依存関係を確認してください。")
        if kind in ("edit_reservation", ALIGN):
            new_ip = change["new_lan_ipv4"]
            if not ip_address({"ipAddress": new_ip}) or not _check_lan(snapshot["lan"], new_ip):
                raise ValueError("変更先に同じLANの端末IPv4を指定してください。")
            live_ip = new_ip if kind == ALIGN else ip
            try:
                device = connected_devices._target(devices, live_ip)
            except ValueError:
                return stop("予約対象の接続端末を一意に特定できません。")
            if kind == ALIGN:
                if type(row.get("deviceId")) is not int or not isinstance(device.get("name"), str):
                    return stop("予約と端末の識別情報を確認できません。")
                result["warnings"].append("同じ端末の現在のIPに予約を合わせます。以前の予約先は再割り当てされる可能性があります。")
            if _mac(device.get("macAddress")) != mac:
                return stop("予約と接続中の端末が一致しません。")
            if not snapshot["reservation"]["active"] or row.get("active", True) is not True:
                return stop("有効な予約を確認できません。")
            if "deviceId" in row and (type(row["deviceId"]) is not int or row["deviceId"] != device["id"]):
                return stop("予約と端末の識別子が一致しません。")
            remaining = dict(snapshot["reservation"], rules=[r for r in reservations if r is not row])
            blocker = _reservation_target(dict(snapshot, reservation=remaining), ip, new_ip, [device])
            if blocker:
                return stop(blocker)
            after = {"lan_ipv4": new_ip}
    if capture is not None:
        capture.update(row)
    result.update(before=before, after_proposed=after,
                  status="already_configured" if before == after else "preview_only")
    return result
