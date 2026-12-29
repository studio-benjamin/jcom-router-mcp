# -*- coding: utf-8 -*-
"""Standalone, local diagnostic helper for the J:COM HUMAX HGJ310V4."""
import argparse
import base64
import getpass
import hashlib
import hmac
import http.client
import ipaddress
import json
import math
import sys
import subprocess
import time
import urllib.error
import urllib.request
import warnings
from igd import IGD
from audit import TARGET_SCREENS, combine, response_ok, validate_options as validate_audit_options
from inventory import (CATALOG, EVIDENCE, OPERATION_NAMES, CATEGORIES, FRONTEND, SCREENS, READABLE_SCREENS,
                       coverage, list_reads, read_panel, read_screen)
from rule_preview import ALIGN, FORWARD_EDITS, METHODS, RANGE_OPTIONAL, RESERVATION_EDITS, RULE_FIELDS, TOGGLES, preview_rule
from existing_change import ChangeSession
import alg
import screen_queries
import network_options
import ipv6_settings
import wan_settings
import wireless
import remote_rules
import supplemental_reads
import scoped_reads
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
import device_upload
import service_account
import device_actions
import connected_devices
import dmz
import firmware_settings
import dhcp
import link_diagnostics
import system_settings
import firewall
import ip_filter
import port_trigger
import forward_presets
from device_rules import OPERATIONS as DEVICE_OPERATIONS
from parental import EDIT_FIELDS, TABLE_FIELDS, ADD_FIELDS, DELETIONS, SCHEDULES, TRUST_ACTIONS
from docsis import FREQUENCY_MAX, FREQUENCY_MIN, read_docsis, read_mta
from setting_preview import DAYS, READS, preview_setting
from change_plan import KINDS, forward_ports, preview
from change_contract import prepare, apply_creation

VERSION = "0.4.0-beta.2"
LAN = tuple(ipaddress.ip_network(cidr) for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
READ = (
    ("about", "/gateway/about"), ("wan", "/network/wan"),
    ("port_forward", "/service/portForwarding"), ("reservation", "/service/reservedIP"),
)
JCOM = "https://cs.myjcom.jp/1627_234/articles/%E3%83%A1%E3%83%83%E3%82%B7%E3%83%A5wi-fi/%E3%83%A1%E3%83%83%E3%82%B7%E3%83%A5wi-fi%E3%82%A2%E3%83%97%E3%83%AA%E3%81%94%E5%88%A9%E7%94%A8%E3%82%AC%E3%82%A4%E3%83%89/6790bf1a63f0175c4c0eda06"

MAX_RESPONSE_BYTES = 256 * 1024


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _finite_number(token):
    value = float(token)
    if not math.isfinite(value):
        raise ValueError("Non-finite JSON number")
    return value


def _load_json(data):
    return json.loads(data, object_pairs_hook=_unique_object,
                      parse_constant=_finite_number, parse_float=_finite_number)


def local_ip(value):
    try:
        ip = ipaddress.IPv4Address(value)
    except (ValueError, TypeError, ipaddress.AddressValueError) as exc:
        raise ValueError("RFC1918のIPv4アドレスを明示してください。") from exc
    if not any(ip in net for net in LAN):
        raise ValueError("RFC1918のIPv4アドレスを明示してください。")
    return str(ip)

def plan(port, protocol="UDP", internal_port=None):
    if internal_port is None:
        internal_port = port
    if any(type(p) is not int or not 1 <= p <= 65535 for p in (port, internal_port)):
        raise ValueError("外部・内部ポートは1〜65535の整数で指定してください。")
    if protocol not in ("TCP", "UDP"):
        raise ValueError("プロトコルはTCPかUDPを1つ選んでください。")
    return _plan_steps(port, protocol, internal_port)


def offline_forward_plan(args):
    if "service_preset" in args:
        name = args["service_preset"]
        if set(args) != {"service_preset"} or not isinstance(name, str) or name not in forward_presets.PRESETS:
            raise ValueError("定義済みサービスは一覧から1件だけ選び、手入力とは併用しないでください。")
        start, end, protocol = forward_presets.PRESETS[name]
        change = dict(external_port=start, internal_port=start, external_port_end=end, protocol=protocol)
    else:
        if not {"port", "protocol"} <= set(args) <= {"port", "protocol", "internal_port", "external_port_end"}:
            raise ValueError("外部ポートとプロトコルを指定してください。")
        change = dict(args)
        change["external_port"] = change.pop("port")
        change.setdefault("internal_port", change["external_port"])
    start, local, protocol, end, local_end = forward_ports(change)
    result = _plan_steps(start, protocol, local)
    result.update(external_port_end=end, internal_port_end=local_end, port_count=end - start + 1,
                  conflicts_checked=False)
    if "service_preset" in args:
        result["service_preset"] = args["service_preset"]
    if end > start:
        result["cautions"].append("開始から終了までの全ポートが転送対象です。")
    if protocol == "TCP/UDP":
        result["cautions"].append("TCPとUDPの両方が対象です。期限付きUPnPには使えません。")
    result["cautions"].append("接続不要の設定案です。既存ルールとの競合や端末の予約状態は未確認です。")
    return result


def _plan_steps(port, protocol, internal_port):
    return {"changes_applied": False, "protocol": protocol, "external_port": port,
            "internal_port": internal_port,
            "steps": ["J:COMメッシュWi-Fiアプリで対象端末をIP予約",
                      "外部ポート・内部ポート・プロトコルを選び対象端末にルールを追加",
                      "外部ネットワークから対象サービスへの接続を確認"],
            "cautions": ["初回のIP予約で機器が再起動する場合があります。",
                         "対象サービスとアクセス制御を確認し、必要なポートだけを開放してください。"],
            "source": JCOM}

def keychain_password(account, service):
    if sys.platform != "darwin":
        raise RuntimeError("MCPの実機読み取りにはmacOSのキーチェーンが必要です。")
    try:
        p = subprocess.run(["/usr/bin/security", "find-generic-password", "-a", account,
                            "-s", service, "-w"], capture_output=True, text=True, timeout=8)
    except (OSError, subprocess.TimeoutExpired):
        raise RuntimeError("キーチェーンを参照できません。") from None
    if p.returncode or not p.stdout.strip():
        raise RuntimeError("指定のキーチェーン項目を読み取れません。")
    if service == "jcom-router-admin-candidate":
        # Remove only the security CLI terminator. Reject embedded extra lines.
        return p.stdout.removesuffix("\n")
    return p.stdout.rstrip("\r\n")

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

class Router:
    def __init__(self, address, https=False, *, diagnostic_target=None, selected_file=None, selected_account=None):
        self.selected_file = selected_file
        self.selected_account = selected_account
        self.diagnostic_target = diagnostic_target
        self.gateway = local_ip(address)
        self.base = ("https" if https else "http") + "://" + self.gateway + "/api/v1"
        # Never route LAN credentials via a proxy or redirect.
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        self.token = None

    def _request(self, path, body=None, auth=False, allow_list=False, *, method=None, require_ok=False, device_upload_data=None):
        payload = None if body is None else json.dumps(body).encode()
        content_type = "application/json"
        if device_upload_data is not None:
            kind, suffix, content = device_upload_data
            if (path != device_upload.PATHS.get(kind) or body is not None or method != "POST"
                    or not auth or not self.base.startswith("https://")):
                raise ValueError("ファイルの送信先が不正です。")
            if (not self.selected_file or self.selected_file[0] != kind or self.selected_file[2] != suffix
                    or self.selected_file[3] != hashlib.sha256(content).hexdigest()):
                raise ValueError("対象ファイルは未指定または送信済みです。")
            payload, content_type = device_upload.multipart(device_upload_data)
            self.selected_file = None  # Consume the selection even on transport failure.
        req = urllib.request.Request(self.base + path, data=payload, method=method,
                                     headers={"Content-Type": content_type})
        if auth:
            req.add_header("Access-Token", self.token)
        try:
            with self.opener.open(req, timeout=8) as response:
                if require_ok and response.status != 200:
                    raise RuntimeError("測定結果が未取得です。")
                data = response.read(MAX_RESPONSE_BYTES + 1)
                if len(data) > MAX_RESPONSE_BYTES:
                    raise ValueError("Response too large")
                value = _load_json(data)
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"ルーターが HTTP {exc.code} を返しました。") from None
        except (OSError, ValueError, http.client.HTTPException, RecursionError):
            raise RuntimeError("ルーターの応答を取得できません。接続先・LAN・HTTPS設定を確認してください。") from None
        if not isinstance(value, dict) and not (allow_list and isinstance(value,list)):
            raise RuntimeError("対応していないルーター応答です。")
        return value

    def diagnostics(self, username, password, include_settings=False, extras=False, audit=None, operation=None, change=None, prepare_change=False, apply_change=False, confirm=False, rule_label=None, *, rule_preview=False, setting=None, screen=None, screen_options=None, changes=None, approved=None, line_report=None, account_type=None, lookup_rule_id=None, temporary=False):
        if temporary and not self.base.startswith("https://"):
            raise ValueError("期限付き転送の管理者認証にはHTTPSが必要です。")
        if screen == "LOG_ANALYSIS" and (screen_options or {}).get("named_log"):
            scoped_reads.path_for("log_get_type", https=self.base.startswith("https://"))
        if operation in scoped_reads.READS:
            scoped_reads.path_for(operation, https=self.base.startswith("https://"))
        auth_reply = self._request("/gateway/users/login/auth")
        challenge = auth_reply.get("web_key") if response_ok(auth_reply) else None
        if not isinstance(challenge, str) or not 1 <= len(challenge) <= 1024:
            raise RuntimeError("対応するログイン画面が見つかりません。")
        digest = hashlib.pbkdf2_hmac("sha512", password.encode(), challenge.encode(), 2048, 32).hex()
        reply = self._request("/gateway/users/login",
                  {"userName": username, "password": base64.b64encode(
                      ("HS\x0e" + username + "\x0e" + digest).encode()).decode()})
        self.token = reply.get("accessToken") if response_ok(reply) else None
        if not isinstance(self.token, str) or not self.token:
            raise RuntimeError("ログインできません。管理画面の認証情報を確認してください。")
        try:
            # Approval may start a fresh session with different permissions.
            if (apply_change or approved is not None or temporary) and reply.get("readOnly", False) is not False:
                raise ValueError("読み取り専用または権限が不明なため、変更を送信できません。")
            if temporary or operation is not None or setting is not None or screen is not None or line_report is not None:
                about = self._request("/gateway/about", auth=True)
                model = about.get("modelName")
                if not response_ok(about) or model != "HGJ310V4":
                    raise RuntimeError("この版はHUMAX HGJ310V4専用です。")
                if line_report is not None:
                    if line_report not in ("docsis", "mta"):
                        raise ValueError("未対応の回線照会です。")
                    return read_docsis(self._request) if line_report == "docsis" else read_mta(self._request)
                software = about.get("software")
                version = software.get("version") if response_ok(software) else None
                if temporary:
                    if version != "2.1.5":
                        raise ValueError("期限付き転送には2.1.5の管理者とHTTPSが必要です。")
                    return True
                if screen is not None:
                    return read_screen(self._request, screen, firmware=version, username=username,
                                       cached_about=about, **(screen_options or {}))
                if setting is not None:
                    if setting.get("kind") in (ipv6_settings.ENABLE_POOL, *dhcp.PREFIXES, *device_actions.ACTIONS) and not self.base.startswith("https://"):
                        raise ValueError("この操作にはHTTPSが必要です。")
                    if setting.get("kind") == ddns.KIND and not self.base.startswith("https://"):
                        raise ValueError("DDNSの設定変更にはHTTPSが必要です。")
                    if setting.get("kind") in (admin_language.CHANGE, ddns.KIND, ipv6_settings.ENABLE_POOL, *dhcp.PREFIXES, *wifi_restart.ACTIONS, *device_actions.ACTIONS) and reply.get("readOnly", False) is not False:
                        raise ValueError("読み取り専用アカウントではこの設定を変更できません。")
                    selected_account = self.selected_account
                    if setting.get("kind") in ddns.KEYCHAIN_ACCOUNTS:
                        def lookup_ddns(index):
                            account = ddns.KEYCHAIN_ACCOUNTS[setting["kind"]]
                            secret = keychain_password(account, f"jcom-router-ddns-{index}")
                            if secret == password:
                                raise ValueError("ルーター管理用とは異なるDDNS専用の認証情報が必要です。")
                            return secret
                        selected_account = lookup_ddns
                    if setting.get("kind") in service_account.CREATE:
                        if version != "2.1.5":
                            raise ValueError("利用者の追加は2.1.5専用です。")
                        selected_account = service_account.prepare_create(
                            setting["kind"], selected_account, username, password, keychain_password)
                    if changes is not None:
                        return changes.evaluate(self._request, setting, version, approved=approved,
                                                diagnostic_target=self.diagnostic_target, username=username, about=about, selected_file=self.selected_file, selected_account=selected_account,
                                                fetch=lambda kind, path: private_export.download(self, kind, path))
                    return preview_setting(self._request, setting, version, diagnostic_target=self.diagnostic_target, username=username, about=about, selected_file=self.selected_file, selected_account=selected_account)
                return read_panel(self._request, operation, firmware=version, username=username, account_type=account_type, rule_id=lookup_rule_id, cached_about=about)
            if rule_preview and isinstance(change, dict) and change.get("kind") in (*TOGGLES, ALIGN):
                if not self.base.startswith("https://") or reply.get("readOnly", False) is not False:
                    raise ValueError("転送の切替と予約の現在IPへの変更にはHTTPSと書き込み可能な管理者が必要です。")
            res = {}
            for name, path in READ:
                res[name] = self._request(path, auth=True)
                if name == "about" and (not response_ok(res[name]) or res[name].get("modelName") != "HGJ310V4"):
                    raise RuntimeError("この版はHUMAX HGJ310V4専用です。")
            if audit is not None or change is not None:
                datasets={}
                unavailable=[]
                for name,path in (("devices","/gateway/devices"),("upnp","/service/upnp/portmapping")):
                    try:
                        raw=self._request(path,auth=True,allow_list=True)
                        if not isinstance(raw,list) or not all(isinstance(row, dict) for row in raw):
                            raise RuntimeError("Unexpected list format")
                        datasets[name]=raw
                    except RuntimeError:
                        datasets[name]=[]
                        unavailable.append(name)
                if change is not None:
                    if unavailable:
                        raise RuntimeError("照合用の一覧を取得できないため、差分を判定できません。")
                    snapshot={"devices":datasets["devices"],"upnp":datasets["upnp"],
                              "reservation":res["reservation"],"forwarded":res["port_forward"]}
                    if isinstance(change, dict) and change.get("kind") in ("add_static_forward", *FORWARD_EDITS):
                        snapshot["triggers"] = self._request(CATALOG[port_trigger.READ]["path"], auth=True)
                    explicit_reservation = (isinstance(change, dict) and change.get("kind") == "reserve_ip"
                                            and "reserved_ipv4" in change)
                    if explicit_reservation or (rule_preview and change.get("kind") in RESERVATION_EDITS):
                        snapshot["dmz"] = self._request(CATALOG["dmz_get"]["path"], auth=True)
                    if prepare_change or apply_change or rule_preview or change.get("kind") == "reserve_ip":
                        snapshot["lan"]=self._request("/network/lan",auth=True)
                    if prepare_change or apply_change or rule_preview:
                        software=res["about"].get("software")
                        firmware=software.get("version") if response_ok(software) else None
                        if rule_preview and changes is not None:
                            return changes.evaluate(self._request, change, firmware, snapshot, approved)
                        if rule_preview:
                            return preview_rule(snapshot, change, firmware)
                        if apply_change:
                            return apply_creation(snapshot,change,firmware,self._request,confirm=confirm,rule_label=rule_label)
                        return prepare(snapshot,change,firmware)
                    return preview(snapshot,change)
                try:
                    config = self._request(CATALOG["upnp_get"]["path"], auth=True)
                    if not response_ok(config) or type(config.get("active")) is not bool:
                        raise RuntimeError("UPnPの有効状態が不明です。")
                    upnp_active = config["active"]
                except RuntimeError:
                    upnp_active = None
                    unavailable.append("upnp_get")
                result=combine(datasets["devices"],res["reservation"],res["port_forward"],datasets["upnp"],
                               upnp_active=upnp_active, **audit)
                if "upnp" in unavailable or upnp_active is None:
                    result["totals"]["enabled_upnp_rules"] = None
                result["unavailable_tables"]=unavailable
                return result
            value = summarize(res, include_settings=include_settings)
            if extras:
                for name,path in EXTRA:
                    try:
                        v=self._request(path,auth=True,allow_list=True)
                        if isinstance(v,list):
                            value[name]={"available":True,"items":len(v)}
                            continue
                        if not response_ok(v):
                            raise RuntimeError("機能の応答が不明です。")
                        value[name] = {"available":True,
                                       "active":v.get("active") if type(v.get("active")) is bool else None,
                                       "list_counts":{k:len(v[k]) for k in ("rules", "interfaces", "devices",
                                                           "channels", "radios", "ssids", "day")
                                                      if isinstance(v.get(k),list)}}
                    except RuntimeError:
                        value[name] = {"available":False}
            return value
        finally:
            try:
                self._request("/gateway/users/logout", {}, auth=True)
            except RuntimeError:
                pass
            self.token = None

EXTRA = (("connected_devices","/gateway/devices"),("wifi","/wifi"),("mesh","/gateway/meshDevices"),("docsis","/network/docsis/channel"),
         ("firewall","/security/firewall"),("ddns","/service/ddns"),("upnp","/service/upnp"),
         ("parental_controls","/security/parentalControl"),("led","/gateway/led"),
         ("reboot_schedule","/gateway/reboot"))

def ipv4_class(value):
    try:
        addr = ipaddress.IPv4Address(value)
    except (ValueError, TypeError):
        return "unavailable"
    if addr in ipaddress.ip_network("100.64.0.0/10"):
        return "shared"
    return "global" if addr.is_global else "non_global"

def summarize(res, include_settings=False):
    def rule_count(key):
        rules = res[key].get("rules") if response_ok(res[key]) else None
        return len(rules) if isinstance(rules, list) and all(response_ok(r) for r in rules) else None
    wan = res["wan"].get("interfaces") if response_ok(res["wan"]) else None
    if not isinstance(wan, list):
        wan = []
    classes = {ipv4_class(i["ipv4"].get("address")) for i in wan if response_ok(i)
               and response_ok(i.get("ipv4")) and i.get("connectivity") == "connected"}
    order = ("global", "shared", "non_global", "unavailable")
    value = {"model": "HGJ310V4", "wan_ipv4": next((c for c in order if c in classes), "unavailable"),
             "port_forward_rules": rule_count("port_forward"),
             "reserved_devices": rule_count("reservation"), "changes_applied": False}
    if include_settings:
        for output, key in (("port_forwarding", "port_forward"), ("ip_reservation", "reservation")):
            config = res[key] if response_ok(res[key]) else {}
            value[output] = {
                "active": config.get("active") if type(config.get("active")) is bool else None,
                "rules_count": rule_count(key),
                "max_rules": config.get("maxRules") if type(config.get("maxRules")) is int else None,
            }
    return value

def tool(name, description, properties=None, required=None):
    schema = {"type": "object", "additionalProperties": False, "properties": properties or {}}
    if required:
        schema["required"] = required
    return {"name": name, "description": description, "inputSchema": schema,
            "annotations": {"readOnlyHint": True, "destructiveHint": False}}

PORT = {"type": "integer", "minimum": 1, "maximum": 65535}
PLAN = tool("plan_port_forwarding", "常設転送の単一・範囲・定義済みサービスの設定案を接続せず作成。競合未確認。",
            {"port": PORT, "internal_port": PORT, "external_port_end": PORT,
             "protocol": {"enum": list(port_trigger.PROTOCOLS)}, "service_preset": {"enum": list(forward_presets.PRESETS)}})
PLAN["inputSchema"]["oneOf"] = [
    {"required": ["port", "protocol"], "not": {"required": ["service_preset"]}},
    {"required": ["service_preset"], "maxProperties": 1},
]
CANDIDATE = tool("check_admin_password_candidate", "起動時にローカルで判定した管理パスワード候補の画面上の強度区分と、指定時のみ再入力との一致を返します。引数・ルーター通信なし。")
TIME_ZONES = tool("list_router_time_zones", "HGJ310V4 2.1.5の地域番号・代表都市・夏時間対応をオフラインで検索。",
                  {"query": {"type": "string", "maxLength": 80, "description": "都市名・GMT表記の一部または地域番号"}})
CATALOG_TOOL=tool("list_router_operations","確認済みと実験的な読み取り操作をカテゴリごとに表示。ネットワーク接続なし。",
                   {"category":{"enum":list(CATEGORIES)}})
COVERAGE = tool("get_router_coverage", "オフラインで管理画面のAPI候補と対応状況を確認。未対応の理由はreasonに表示。",
                {"section": {"enum": list(FRONTEND)}, "screen": {"enum": ["all", *SCREENS]},
                 "kind": {"type": "string", "description": "changes=trueで操作名（UPnPはmcp_apply名）を指定し、比較用の入力形式を表示。"},
                 "reads": {"type": "boolean", "description": "画面別の照会方法を表示。screen指定で入力形式も表示。"},
                 "changes": {"type": "boolean", "description": "実装済み操作と許可条件を表示。screenで絞り込み可。"},
                 "evidence": {"enum": list(EVIDENCE), "description": "unverified_only=true のとき保存済み画面コードの確認範囲で絞り込み。"},
                 "unverified_only": {"type": "boolean", "description": "未対応APIをsectionまたはscreenで絞り込み。screenでは画面別の残作業も表示。"}})
RULE_PREVIEW = tool("preview_existing_rule", "単一転送の内外ポート変更、単一・範囲転送の有効切替・転送先・プロトコル・名前・定義済みサービス変更、範囲の変更、単一・範囲転送の削除、IP予約の移動・同じ端末の現在IPへの変更・削除を照合。送信不可。",
                    {"kind": {"enum": list(METHODS)}, "lan_ipv4": {"type": "string"},
                     "external_port": PORT, "protocol": {"enum": list(port_trigger.PROTOCOLS)},
                     "service_preset": {"enum": list(forward_presets.PRESETS)},
                     "external_port_end": PORT, "new_range_start": PORT, "new_range_end": PORT,
                     "new_external_port": PORT, "new_protocol": {"enum": list(port_trigger.PROTOCOLS)},
                     "new_rule_label": {"type": "string", "pattern": "^[A-Za-z0-9_-]{1,32}$"},
                     "new_internal_port": PORT, "new_lan_ipv4": {"type": "string"}},
                    ["kind", "lan_ipv4"])
RULE_PREVIEW["inputSchema"]["oneOf"] = [
    {"properties": {"kind": {"const": kind}}, "required": list(fields), "maxProperties": len(fields)}
    for kind, fields in [*RULE_FIELDS.items(),
                         *((k, (*RULE_FIELDS[k], "external_port_end")) for k in RANGE_OPTIONAL)]
]
SETTING_PREVIEW = tool("preview_router_setting", "WAN側IPv4・DNS・MACクローン・IPv6有効切替・LAN側IPv6・DHCP・LANサブネット縮小と拡大・疎通診断・共有Ping停止・ネットワーク詳細・リモート管理の停止・ポート変更・許可元・DMZ・動的DNS・日時・ログ抽出・手動ファームウェア更新・設定復元・OpenVPN設定の保存・設定やログと保護者向けレポートの保存・USB取り外し・共有用とVPN用の利用者追加・削除・匿名共有切替・DLNA共有切替と再スキャン・認証なしのメインSSID編集・ゲストWi-Fi切替・名前変更・非表示・端末間分離・インターネット専用設定・削除・SSID別ルール削除・静的経路・アクセス制御・Wi-Fi停止予定・保護者設定の共通ルールの削除・管理画面の表示言語・ログイン画像認証・WPSボタン・無線詳細・Wi-Fi停止予定の追加と編集・Wi-Fi再起動・無線設定の初期化・Wi-Fi復元要求・動作モード切替・WAN接続・切断・ブリッジ切替・本体再起動・工場出荷時への初期化・チャネル測定・ファームウェア更新確認と自動更新設定・ファイアウォール設定とIPv4ルール削除・IPフィルター・ALG・ポートトリガー・端末名・端末ルール・起動要求・保護者制限・初期周波数・再起動予定・UPnPの変更前後を比較。再起動や設定送信はしません。",
                       {"kind": {"enum": list(READS)}, "active": {"type": "boolean"},
                        "lan_ipv4": {"type": "string", "description": "対象端末のIPv4。trust操作ではactive=trueで除外"},
                        "always": {"type": "boolean", "const": True, "description": "制限の新規登録・時間帯変更で常時適用"},
                        "effect": {"enum": ["allow", "block"]},
                        "device_name": {"type": "string", "minLength": 1, "maxLength": 32, "description": "新しい表示名。秘密情報を含めないでください"},
                        "rule_name": {"type": "string", "description": "サイトのURL・キーワード・サービス名・トリガー名・IPフィルター名。秘密の値は入力禁止"},
                        "timer_seconds": {"type": "integer", "description": "NAT保持時間（秒）。TCPは30〜432000、UDPは30〜3600"},
                        "management_port": {"type": "integer", "minimum": network_options.MIN_PORT,
                                            "maximum": network_options.MAX_PORT},
                        "vpn": {"enum": list(network_options.VPN)},
                        **{k: {"type": "string", "format": "ipv4"} for k in wan_settings.PARAMS},
                        "lan_mode": {"enum": list(ipv6_settings.MODES)},
                        "start_byte": {"type": "string", "pattern": "^[0-9a-fA-F]{2}$"},
                        "end_byte": {"type": "string", "pattern": "^[0-9a-fA-F]{2}$"},
                        "pool_start": {"type": "string", "format": "ipv4"},
                        "pool_end": {"type": "string", "format": "ipv4"},
                        "router_ipv4": {"type": "string", "format": "ipv4", "description": "変更後のルーターIPv4"},
                        "lan_prefix": {"type": "integer", "enum": [8, 16, 24]},
                        "lease_minutes": {"type": "integer", "minimum": 5, "maximum": 1440},
                        "facility": {"enum": list(system_settings.FACILITIES)},
                        "period": {"enum": list(system_settings.PERIODS)},
                        "report_type": {"enum": list(screen_queries.TYPES)},
                        "zone_index": {"type": "integer", "minimum": 0, "maximum": system_settings.ZONE_COUNT - 1},
                        "ntp_host": {"type": "string", "minLength": 1, "maxLength": 32},
                        "usb_id": {"type": "integer", "minimum": 0, "maximum": usb_eject.MAX_ID},
                        "server_number": {"type": "integer", "minimum": 1, "maximum": 3},
                        "interface_id": {"type": "integer", "enum": [0, 1, 2]},
                        **{k: {"enum": list(v)} for k, v in wireless.BASIC_OPTIONS.items()},
                        **{k: {"type": "integer", "minimum": lo, "maximum": hi}
                           for k, (_, lo, hi) in wireless.INTERVALS.items()},
                        "ssid_index": {"type": "integer", "minimum": 0},
                        "service": {"enum": list(alg.SERVICES)},
                        "site_type": {"enum": ["site", "keyword"]},
                        "protocol": {"enum": ["TCP", "UDP", "TCP/UDP"]},
                        "start_port": PORT, "end_port": PORT,
                        "clear_rule_count": {"type": "integer", "minimum": 0, "description": "全削除またはモード切替で消去するルール件数"},
                        "new_filter_mode": {"enum": ["blacklist", "whitelist"]},
                        "filter_mode": {"enum": ["blacklist", "whitelist"]},
                        "language": {"enum": list(admin_language.LOCALES)},
                        "remote_start": {"type": "string", "description": "許可元の単一IPまたは開始IP"},
                        "remote_end": {"type": "string", "description": "許可範囲の終了IP"},
                        "rule_id": {"type": "integer", "minimum": 0},
                        "days": {"type": "array", "items": {"enum": list(DAYS)},
                                 "minItems": 1, "maxItems": 7, "uniqueItems": True},
                        "end_time": {"type": "string", "description": "終了時刻 HH:00。24:00まで"},
                        "frequency_mhz": {"type": "integer", "minimum": FREQUENCY_MIN, "maximum": FREQUENCY_MAX},
                        "day": {"enum": list(DAYS)}, "start_time": {"type": "string", "description": "毎正時 HH:00"}},
                       ["kind"])
SETTING_PREVIEW["inputSchema"]["oneOf"] = [
    {"properties": {"kind": {"enum": list(TRUST_ACTIONS)}}, "required": ["active", "lan_ipv4"], "maxProperties": 3},
    {"properties": {"kind": {"enum": SCHEDULES}}, "required": ["rule_id"], "minProperties": 3,
     "propertyNames": {"enum": ["kind", "rule_id", "days", "start_time", "end_time"]}},
    {"properties": {"kind": {"enum": SCHEDULES}}, "required": ["rule_id", "always"], "maxProperties": 3},
    {"properties": {"kind": {"enum": [*DELETIONS, *supplemental_reads.DELETIONS, firewall.DELETE]}}, "required": ["rule_id"], "maxProperties": 2},
    {"properties": {"kind": {"enum": list(link_diagnostics.ACTIONS)}}, "maxProperties": 1},
    {"properties": {"kind": {"const": ddns.KIND}}, "required": ["active"], "maxProperties": 2},
    {"properties": {"kind": {"const": admin_language.CHANGE}}, "required": ["language"], "maxProperties": 2},
    {"properties": {"kind": {"const": screen_queries.CAPTCHA_CHANGE}}, "required": ["active"], "maxProperties": 2},
    {"properties": {"kind": {"const": connected_devices.RENAME}}, "required": ["lan_ipv4", "device_name"], "maxProperties": 3},
    {"properties": {"kind": {"enum": list(wps.ACTIONS)}}, "maxProperties": 1},
    {"properties": {"kind": {"enum": [wifi_restart.ONE, wifi_defaults.ONE]}}, "required": ["interface_id"], "maxProperties": 2},
    {"properties": {"kind": {"const": private_export.REPORT}}, "required": ["report_type", "period"], "maxProperties": 3},
    {"properties": {"kind": {"enum": list(network_options.PORT_ACTIONS)}},
     "required": ["management_port"], "maxProperties": 2},
    *[{"properties": {"kind": {"const": kind}, "timer_seconds": {"minimum": low, "maximum": high}},
       "required": ["timer_seconds"], "maxProperties": 2}
      for kind, (low, high) in network_options.TIMER_LIMITS.items()],
    {"properties": {"kind": {"enum": list(device_actions.NO_ARGUMENTS)}}, "maxProperties": 1},
    {"properties": {"kind": {"const": wifi_restart.ALL}}, "maxProperties": 1},
    {"properties": {"kind": {"const": channel_usage.ACTION}}, "required": ["interface_id"], "maxProperties": 2},
    {"properties": {"kind": {"const": usb_eject.KIND}}, "required": ["usb_id"], "maxProperties": 2},
    {"properties": {"kind": {"const": guest_delete.KIND}, "interface_id": {"enum": [0, 1]}, "ssid_index": {"minimum": 1}},
     "required": ["interface_id", "ssid_index"], "maxProperties": 3},
    {"properties": {"kind": {"const": "set_guest_wifi"}, "interface_id": {"enum": [0, 1]}, "ssid_index": {"minimum": 1}},
     "required": ["interface_id", "ssid_index", "active"], "maxProperties": 4},
    {"properties": {"kind": {"const": ipv6_settings.ACTIVE}}, "required": ["active"], "maxProperties": 2},
    {"properties": {"kind": {"enum": list(network_options.SWITCHES)}}, "required": ["active"], "maxProperties": 2},
    {"properties": {"kind": {"const": dmz.KIND}, "active": {"const": True}},
     "required": ["active", "lan_ipv4"], "maxProperties": 3},
    {"properties": {"kind": {"const": dmz.KIND}, "active": {"const": False}},
     "required": ["active"], "maxProperties": 2},
    {"properties": {"kind": {"const": "set_vpn_passthrough"}}, "required": ["vpn", "active"], "maxProperties": 3},
    {"properties": {"kind": {"const": "set_alg"}}, "required": ["service", "active"], "maxProperties": 3},
    {"properties": {"kind": {"const": "upnp"}}, "required": ["active"], "maxProperties": 2},
    {"properties": {"kind": {"const": "initial_frequency"}}, "required": ["frequency_mhz"], "maxProperties": 2},
    {"properties": {"kind": {"const": "reboot_schedule"},
                    "start_time": {"pattern": "^(?:[01][0-9]|2[0-3]):00$"}},
     "required": ["kind"], "minProperties": 2,
     "propertyNames": {"enum": ["kind", "active", "day", "start_time"]}},
]
FIREWALL_LEVELS = sorted(set().union(*firewall.LEVELS.values()))
SETTING_PREVIEW["inputSchema"]["properties"].update(
    level={"enum": FIREWALL_LEVELS}, block={"enum": list(firewall.BLOCKS)}, blocked={"type": "boolean"})
for _family, _levels in firewall.LEVELS.items():
    for _required in (["active"], ["level"], ["block", "blocked"]):
        SETTING_PREVIEW["inputSchema"]["oneOf"].append({
            "properties": {"kind": {"const": "set_firewall_" + _family}, "level": {"enum": list(_levels)},
                           "block": {"enum": list(firewall.FAMILY_BLOCKS[_family])}},
            "required": _required, "maxProperties": 1 + len(_required),
        })
for _field in port_trigger.FIELDS:
    SETTING_PREVIEW["inputSchema"]["properties"][_field] = (
        {"enum": list(port_trigger.PROTOCOLS)} if _field.endswith("_protocol") else PORT)
for _field in ip_filter.FIELDS:
    SETTING_PREVIEW["inputSchema"]["properties"][_field] = (
        {"type": "string", "format": "ipv4"} if _field.endswith("_ipv4") else
        {"type": "integer", "minimum": 0, "maximum": 65535})
for _kind, _fields in guest_edit.FIELDS.items():
    SETTING_PREVIEW["inputSchema"]["oneOf"].append({
        "properties": {"kind": {"const": _kind}, "interface_id": {"enum": [0, 1]}, "ssid_index": {"minimum": 1}},
        "required": list(_fields), "maxProperties": len(_fields) + 1,
    })
for _kind, _fields in {**primary_edit.FIELDS, **wifi_schedule.FIELDS, **port_trigger.OPERATIONS, **ip_filter.OPERATIONS, **system_settings.FIELDS, **dhcp.FIELDS, **dhcp.ADDRESS_FIELDS,
                       **ipv6_settings.FIELDS, **wan_settings.FIELDS, **TABLE_FIELDS, **EDIT_FIELDS, **wireless.RADIO_FIELDS, **firmware_settings.FIELDS}.items():
    SETTING_PREVIEW["inputSchema"]["oneOf"].append({
        "properties": {"kind": {"const": _kind}}, "required": list(_fields), "maxProperties": len(_fields) + 1,
    })
    if _kind == "set_time_zone_and_dst":
        SETTING_PREVIEW["inputSchema"]["oneOf"][-1]["properties"]["active"] = {
            "type": "boolean", "description": "変更先の地域で夏時間を使用するか。非対応地域はfalseのみ"}
    if _kind in (wifi_schedule.EDIT, "edit_managed_service", "edit_port_trigger", "edit_ip_filter"):
        SETTING_PREVIEW["inputSchema"]["oneOf"][-1].update(
            required=["kind", "rule_id"], minProperties=3, propertyNames={"enum": ["kind", *_fields]})
    if _kind in ("set_log_filter", "set_dhcp_pool", ipv6_settings.EDIT_POOL, *wan_settings.PARTIAL):
        SETTING_PREVIEW["inputSchema"]["oneOf"][-1].update(
            required=["kind"], minProperties=2, propertyNames={"enum": ["kind", *_fields]})
    if _kind == "set_log_filter":
        SETTING_PREVIEW["inputSchema"]["oneOf"][-1]["anyOf"] = [
            {"required": ["period"]}, {"properties": {"facility": {"enum": list(system_settings.ADMIN_FACILITIES)}}}]
    if _kind in dhcp.PREFIXES:
        SETTING_PREVIEW["inputSchema"]["oneOf"][-1]["properties"]["lan_prefix"] = {"enum": list(dhcp.PREFIXES[_kind])}
for _kind, (_, _, _fields) in DEVICE_OPERATIONS.items():
    SETTING_PREVIEW["inputSchema"]["oneOf"].append({
        "properties": {"kind": {"const": _kind}}, "required": list(_fields), "maxProperties": len(_fields) + 1,
    })
for _kind, _fields in ADD_FIELDS.items():
    SETTING_PREVIEW["inputSchema"]["oneOf"].append({
        "properties": {"kind": {"const": _kind}},
        "required": [*_fields, "always"], "maxProperties": len(_fields) + 2,
    })
    SETTING_PREVIEW["inputSchema"]["oneOf"].append({
        "properties": {"kind": {"const": _kind}},
        "required": [*_fields, "days", "start_time", "end_time"], "maxProperties": len(_fields) + 4,
    })

for _kind, _fields in remote_rules.FIELDS.items():
    _allowed = {"kind", *_fields}
    if _kind in (remote_rules.ADD, remote_rules.EDIT):
        _allowed.add("remote_end")
    SETTING_PREVIEW["inputSchema"]["oneOf"].append({
        "properties": {"kind": {"const": _kind}}, "required": ["kind", *sorted(_fields)],
        "propertyNames": {"enum": sorted(_allowed)}})

for operation, field in ssid_access.FIELDS.items():
    SETTING_PREVIEW["inputSchema"]["oneOf"].append({
        "properties": {"kind": {"const": operation}, field: {"minimum": int(operation == ssid_access.CLEAR)}},
        "required": ["interface_id", "ssid_index", field], "maxProperties": 4,
        "anyOf": [{"properties": {"ssid_index": {"const": 0}}},
                  {"properties": {"interface_id": {"enum": [0, 1]}}}]})

SCREEN_TOOL = tool("read_router_screen", "画面別に匿名化した要約を取得。HOMEPAGEはCPU・メモリ使用率と稼働時間を含みます。FIRMWARE_UPDATE・DIAGNOSTICS・CHECK・CHANGE_PASSWORD・CAPTCHA・REPORTSは照会用POSTを含みます。種類と期間はREPORTS専用です。",
         {"screen": {"enum": list(READABLE_SCREENS)},
          "lan_ipv4": {"type": "string", "format": "ipv4", "description": "HOMEPAGE、IPV6、DMZ、PORT_FORWARDING、UPNP、RESERVED_IP、MANAGED_DEVICES、MANAGED_SITES、MANAGED_SERVICES、WOL、MAC_FILTERING、MAC_PASSTHROUGHで対象を照合"},
          "interface_id": {"type": "integer", "enum": [0, 1, 2], "description": "無線詳細で共有測定結果を照会。メイン・ゲストではSSID番号と併用"},
          "ssid_index": {"type": "integer", "minimum": 0, "description": "メインは0、ゲストは一覧の正の番号"},
          "named_log": {"type": "boolean", "const": True, "description": "LOG_ANALYSISのみ。ローカル指定のログと通常の抽出条件を比較"},
          "rule_name": {"type": "string", "description": "サイト・キーワードまたはサービスの登録名を手元で照合"},
          "site_type": {"enum": ["site", "keyword"]},
          "port": PORT, "protocol": {"enum": ["TCP", "UDP"]},
          "restart_interfaces": {"type": "array", "items": {"type": "integer", "enum": [0, 1, 2]},
                                 "minItems": 1, "maxItems": 3, "uniqueItems": True,
                                 "description": "ADVANCED_SETTINGの選択帯域・SSIDの設定と帯域別の接続行数を照会。再起動なし"},
          "remote_source": {"type": "string", "description": "REMOTE_ACCESSの許可元と照合する単一IPv4またはIPv6。外部接続なし"},
          "current_destination": {"type": "boolean", "const": True, "description": "DMZの現在の有効な転送先と接続端末・予約を照合"},
          "wps_readiness": {"type": "boolean", "const": True, "description": "PRIMARYWIRELESSでWPSボタン開始条件を帯域別に照合"},
          "route_checks": {"type": "integer", "minimum": 1, "maximum": link_diagnostics.POLL_LIMIT,
                           "description": "DIAGNOSTICSのみ。経路共有結果の最大照会回数。既定1回"},
          "report_type": {"enum": list(screen_queries.TYPES), "description": "REPORTSのみ。省略時はall"},
          "period": {"enum": list(screen_queries.PERIODS), "description": "REPORTSのみ。省略時はtoday"}}, ["screen"])
SCREEN_TOOL["inputSchema"]["oneOf"] = [
    {"properties": {"screen": {"const": "LOG_ANALYSIS"}}, "required": ["named_log"], "maxProperties": 2},
    {"properties": {"screen": {"const": "PRIMARYWIRELESS"}}, "required": ["wps_readiness"], "maxProperties": 2},
    {"properties": {"screen": {"const": "PRIMARYWIRELESS"}, "ssid_index": {"const": 0}},
     "required": ["interface_id", "ssid_index"], "maxProperties": 3},
    {"properties": {"screen": {"const": "GUESTWIRELESS"}, "interface_id": {"enum": [0, 1]},
                    "ssid_index": {"minimum": 1}}, "required": ["interface_id", "ssid_index"], "maxProperties": 3},
    {"properties": {"screen": {"const": "DIAGNOSTICS"}}, "required": ["route_checks"], "maxProperties": 2},
    {"properties": {"screen": {"const": "REPORTS"}},
     "propertyNames": {"enum": ["screen", "report_type", "period"]}},
    {"properties": {"screen": {"const": "MANAGED_SITES"}}, "required": ["site_type", "rule_name"], "maxProperties": 3},
    {"properties": {"screen": {"const": "MANAGED_SERVICES"}}, "required": ["rule_name"], "maxProperties": 2},
    {"properties": {"screen": {"const": "FIREWALL"}}, "required": ["port", "protocol"], "maxProperties": 3},
    {"properties": {"screen": {"const": "PORT_TRIGGERING"}}, "required": ["port", "protocol"], "maxProperties": 3},
    {"properties": {"screen": {"const": "PORT_FORWARDING"}}, "required": ["port", "protocol"], "maxProperties": 3},
    {"properties": {"screen": {"const": "MANAGED_SERVICES"}}, "required": ["port", "protocol"], "maxProperties": 3},
    {"properties": {"screen": {"enum": list(TARGET_SCREENS)}}, "required": ["lan_ipv4"], "maxProperties": 2},
    {"properties": {"screen": {"const": "REMOTE_ACCESS"}}, "required": ["remote_source"], "maxProperties": 2},
    {"properties": {"screen": {"const": "DMZ"}}, "required": ["current_destination"], "maxProperties": 2},
    {"properties": {"screen": {"const": "DMZ"}}, "required": ["lan_ipv4"], "maxProperties": 2},
    {"properties": {"screen": {"const": "IPV6"}}, "required": ["lan_ipv4"], "maxProperties": 2},
    {"properties": {"screen": {"const": "HOMEPAGE"}}, "required": ["lan_ipv4"], "maxProperties": 2},
    {"properties": {"screen": {"const": "ADVANCED_SETTING"}}, "required": ["restart_interfaces"], "maxProperties": 2},
    {"properties": {"screen": {"const": "ADVANCED_SETTING"}}, "required": ["interface_id"], "maxProperties": 2},
    {"properties": {"screen": {"enum": [s for s in READABLE_SCREENS if s != "REPORTS"]}}, "maxProperties": 1},
]

CONFIGURATION_READ = tool("read_router_configuration", "指定した設定の概要を照会。user_listは共有用かVPN用の登録件数のみ。",
                          {"operation": {"enum": list(OPERATION_NAMES)},
                           "rule_id": {"type": "integer", "minimum": 0},
                           "account_type": {"enum": list(supplemental_reads.ACCOUNT_PATHS)}}, ["operation"])
CONFIGURATION_READ["inputSchema"]["oneOf"] = [
    {"properties": {"operation": {"const": supplemental_reads.USER_LIST}}, "required": ["account_type"], "maxProperties": 2},
    {"properties": {"operation": {"enum": sorted(supplemental_reads.LOOKUP_TABLES)}},
     "required": ["rule_id"], "maxProperties": 2},
    {"properties": {"operation": {"enum": [op for op in OPERATION_NAMES if op != supplemental_reads.USER_LIST]}},
     "maxProperties": 1},
]

UPNP_PORT = dict(PORT, minimum=1024)
UPNP_PREVIEW = tool("preview_upnp_change", "期限付きUPnP転送の追加・削除を比較。送信せず、変更許可時のみ使い切りIDを発行。",
                    {"operation": {"enum": ["add", "remove"]}, "port": UPNP_PORT,
                     "protocol": {"enum": ["TCP", "UDP"]}, "internal_port": UPNP_PORT,
                     "seconds": {"type": "integer", "minimum": 60, "maximum": 3600}},
                    ["operation", "port", "protocol"])
UPNP_PREVIEW["inputSchema"]["oneOf"] = [
    {"properties": {"operation": {"const": "add"}}, "required": ["internal_port", "seconds"]},
    {"properties": {"operation": {"const": "remove"}}, "maxProperties": 3},
]

LIVE = (
    UPNP_PREVIEW,
    tool("read_upnp_mapping", "UPnP転送を外部ポートとプロトコルで1件照会。期限と自端末宛かを表示。",
         {"port": PORT, "protocol": {"enum": ["TCP", "UDP"]}}, ["port", "protocol"]),
    tool("read_mta_status", "電話回線ごとの受話器状態と起動手順を照会。番号や接続先は返しません。"),
    tool("read_docsis_signal", "DOCSIS上下りチャネル、信号レベル、下りSNR・エラー件数、接続手順、初期周波数を確認。"),
    SCREEN_TOOL,
    SETTING_PREVIEW,
    RULE_PREVIEW,
    tool("prepare_router_change","実機のLAN・端末識別・重複・上限を厳格に確認し、2.1.5の書込リクエスト形式を匿名化して提示。書込みません。",
         {"kind":{"enum":list(KINDS)},"lan_ipv4":{"type":"string"},"reserved_ipv4":{"type":"string","format":"ipv4"},"external_port":PORT,
          "internal_port":PORT,"external_port_end":PORT,"protocol":{"enum":list(port_trigger.PROTOCOLS)},
          "service_preset":{"enum":list(forward_presets.PRESETS)}},["kind","lan_ipv4"]),
    tool("preview_router_change","IP予約または常設転送の差分を実機と照合。既存・重複を判定し、設定変更は行わない。",
         {"kind":{"enum":list(KINDS)},"lan_ipv4":{"type":"string"},"reserved_ipv4":{"type":"string","format":"ipv4"},"external_port":PORT,
          "internal_port":PORT,"external_port_end":PORT,"protocol":{"enum":list(port_trigger.PROTOCOLS)},
          "service_preset":{"enum":list(forward_presets.PRESETS)}},["kind","lan_ipv4"]),
    CONFIGURATION_READ,
    tool("get_router_status", "設定済みのLAN内ルーターから機種とWAN接続の概況を取得。"),
    tool("get_router_settings", "設定済みのLAN内ルーターからIP予約とポート転送の有効状態・登録件数・上限を取得。"),
    tool("audit_router_inventory", "接続端末・IP予約・静的転送・UPnP転送を照合。公開到達性は調べない。LAN IP・端末名は明示時のみ。",
         {"include_local_details":{"type":"boolean","default":False},
          "max_devices":{"type":"integer","minimum":1,"maximum":100,"default":40}}),
    tool("get_router_capabilities", "Wi-Fi、メッシュ、DOCSIS、ファイアウォール、DDNS、UPnP等の応答と設定状況を要約。"),
)

for _preview in LIVE:
    if _preview["name"] in ("prepare_router_change", "preview_router_change"):
        _preview["inputSchema"]["oneOf"] = [
            {"properties": {"kind": {"const": "reserve_ip"}},
             "propertyNames": {"enum": ["kind", "lan_ipv4", "reserved_ipv4"]}},
            {"properties": {"kind": {"const": "add_static_forward"}},
             "required": ["external_port", "internal_port", "protocol"],
             "propertyNames": {"enum": ["kind", "lan_ipv4", "external_port", "internal_port",
                                        "external_port_end", "protocol"]}},
            {"properties": {"kind": {"const": "add_static_forward"}},
             "required": ["service_preset"], "maxProperties": 3},
        ]

STATIC_WRITE = {"name":"apply_router_creation",
    "description":"実験的・本番利用不可。所有者の明示承認後、2.1.5のIP予約/常設転送の新規1件だけ追加。再照合し、1回だけ送信後に読み戻す。実機書込未検証。",
    "inputSchema":{"type":"object","additionalProperties":False,
       "properties":{"kind":{"enum":list(KINDS)},"lan_ipv4":{"type":"string"},"reserved_ipv4":{"type":"string","format":"ipv4"},
                     "external_port":PORT,"internal_port":PORT,"external_port_end":PORT,"protocol":{"enum":list(port_trigger.PROTOCOLS)},
          "service_preset":{"enum":list(forward_presets.PRESETS)},
                     "rule_label":{"type":"string","pattern":"^[A-Za-z0-9_-]{1,32}$"},
                     "confirm":{"type":"boolean","const":True}},
       "required":["kind","lan_ipv4","confirm"],
       "oneOf":[
           {"properties":{"kind":{"const":"reserve_ip"}}, "maxProperties":3},
           {"properties":{"kind":{"const":"reserve_ip"}}, "required":["reserved_ipv4"], "maxProperties":4},
           {"properties":{"kind":{"const":"add_static_forward"}},
            "not":{"anyOf":[{"required":["service_preset"]},{"required":["reserved_ipv4"]}]},
            "required":["external_port","internal_port","protocol","rule_label"]},
           {"properties":{"kind":{"const":"add_static_forward"}}, "required":["service_preset"], "maxProperties":4}]},
    "annotations":{"readOnlyHint":False,"destructiveHint":True,"idempotentHint":False,"openWorldHint":False}}

EXISTING_WRITE = {
    "name": "apply_existing_change",
    "description": "実機書込未検証。所有者が直近の差分を承認した場合のみ、手動ファームウェア更新・設定復元・OpenVPN設定の保存・設定やログと保護者向けレポートの保存・USB取り外し・共有用とVPN用の利用者追加・削除・匿名共有切替・DLNA操作・WPSボタン操作・ファームウェア更新確認・Wi-Fi停止予定の追加と編集・Wi-Fi再起動・無線設定の初期化・Wi-Fi復元要求・動作モード切替・WAN接続・切断・ブリッジ切替・本体再起動・工場出荷時への初期化・無線チャネル測定・疎通診断・共有Ping停止・端末起動要求・登録・設定変更のいずれか1件を再照合して送信。結果不明時は再送禁止。",
    "inputSchema": {"type": "object", "additionalProperties": False,
                    "properties": {"preview_id": {"type": "string", "pattern": "^[0-9a-f]{32}$"},
                                   "confirm": {"type": "boolean", "const": True}},
                    "required": ["preview_id", "confirm"]},
    "annotations": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": False,
                    "openWorldHint": True}}


WRITE = dict(EXISTING_WRITE, name="apply_temporary_port_forward",
             description="preview_upnp_change の追加案を所有者が承認した場合だけ、実行端末宛ての転送を追加します。")
REMOVE = dict(EXISTING_WRITE, name="remove_own_port_forward",
              description="preview_upnp_change の削除案を所有者が承認した場合だけ、再照合して転送を削除します。")


def apply_existing(router, session, username, password, **approval):
    change, plan, deadline = session.consume(**approval)
    kwargs = ({"setting": change} if change["kind"] in READS
              else {"rule_preview": True, "change": change})
    return router.diagnostics(username, password, changes=session, approved=(plan, deadline), **kwargs)


def _preview_schema(tool_name, kind, operation):
    schema = next(t["inputSchema"] for t in LIVE if t["name"] == tool_name)
    key, value = ("operation", operation) if operation else ("kind", kind)
    return _selected_schema(schema, key, value)


def _selected_schema(schema, key, value):
    fields = set(schema["required"])
    branches = []
    for branch in schema["oneOf"]:
        selector = branch["properties"][key]
        if value not in selector.get("enum", [selector.get("const")]):
            continue
        branches.append(dict(branch, properties={**branch["properties"], key: {"const": value}}))
        fields.update(branch.get("required", []))
        fields.update(branch.get("propertyNames", {}).get("enum", []))
    properties = {k: v for k, v in schema["properties"].items() if k in fields}
    properties[key] = {"const": value}
    return dict(schema, properties=properties, oneOf=branches)


def _screen_reads(screen):
    if screen not in (None, "all") and screen not in READABLE_SCREENS:
        raise ValueError("照会できる画面名を指定してください。")
    entries = []
    for name in READABLE_SCREENS:
        if screen not in (None, "all", name):
            continue
        schema = _selected_schema(SCREEN_TOOL["inputSchema"], "screen", name)
        flags = {key: "--target" if key == "lan_ipv4" else "--" + key.replace("_", "-")
                 for key in schema["properties"] if key != "screen"}
        page = SCREENS[name]
        entry = dict(screen=name, title=page["title"], cli_options=flags,
                     related_reads=page["related_reads"], experimental_reads=page.get("experimental_reads", []),
                     remaining=page["remaining"])
        if screen == name:
            entry["input_schema"] = schema
        entries.append(entry)
    return dict(cli="screen", mcp=SCREEN_TOOL["name"], count=len(entries), entries=entries,
                router_contacted=False, changes_applied=False,
                note="照会方法の一覧です。各画面の引数の組み合わせは画面名を指定して確認してください。実機での利用可否は未確認です。")


def router_coverage(section=None, screen=None, *, unverified_only=False, changes=False, kind=None, reads=False, evidence=None):
    if evidence is not None and unverified_only is not True:
        raise ValueError("evidenceにはunverified_only=trueが必要です。")
    if type(reads) is not bool:
        raise ValueError("readsには真偽値を指定してください。")
    if reads:
        if changes is not False or section is not None or unverified_only is not False or kind is not None:
            raise ValueError("画面別の照会方法はscreenだけで絞り込めます。")
        return _screen_reads(screen)
    selected = kind
    if selected is not None and (not changes or not isinstance(selected, str) or not selected):
        raise ValueError("kindはchanges=trueで操作名を指定してください。")
    if type(changes) is not bool:
        raise ValueError("changesには真偽値を指定してください。")
    if not changes:
        return coverage(section, screen, unverified_only=unverified_only, evidence=evidence)
    if section is not None or unverified_only is not False:
        raise ValueError("操作一覧はsectionやunverified_onlyと併用できません。")
    pages = coverage(screen="all" if screen is None else screen)["screens"]
    by_kind = {}
    for page, details in pages.items():
        for key in ("experimental_action", "experimental_change", "experimental_creation", "experimental_mcp"):
            entries = details.get(key, [])
            for kind in ([entries] if isinstance(entries, str) else entries):
                by_kind.setdefault(kind, []).append(page)

    groups = []
    for kinds, cli_preview, cli_apply, mcp_preview, mcp_apply, flag in (
        (READS, "preview-setting", "apply-setting", SETTING_PREVIEW["name"],
         EXISTING_WRITE["name"], "--enable-experimental-changes"),
        (METHODS, "preview-rule", "apply-rule", RULE_PREVIEW["name"],
         EXISTING_WRITE["name"], "--enable-experimental-changes"),
        (KINDS, "prepare", "apply", "prepare_router_change",
         STATIC_WRITE["name"], "--enable-experimental-creation"),
        ((WRITE["name"], REMOVE["name"]), "preview-upnp", "apply-upnp", UPNP_PREVIEW["name"], None, "--enable-temporary-forwarding"),
    ):
        entries = []
        for kind in sorted(kinds):
            if selected is not None and selected != kind:
                continue
            if screen not in (None, "all") and kind not in by_kind:
                continue
            entry = {"screens": by_kind.get(kind, [])}
            if mcp_apply is None:
                entry["mcp_apply"] = kind
                entry["cli_operation"] = "add" if kind == WRITE["name"] else "remove"
            else:
                entry["kind"] = kind
                if kind in device_actions.ACTIONS:
                    entry["device_action"] = kind
            if selected is not None:
                entry["preview_input_schema"] = _preview_schema(mcp_preview, kind, entry.get("cli_operation"))
            entries.append(entry)
        if entries:
            groups.append(dict(cli_preview=cli_preview, cli_apply=cli_apply, mcp_preview=mcp_preview,
                               mcp_apply=mcp_apply, opt_in=flag, entries=entries))
    if selected is not None and not groups:
        raise ValueError("指定条件に一致する操作がありません。")
    rows = [entry for group in groups for entry in group["entries"]]
    return {"groups": groups, "count": len(rows), "without_screen": sum(not row["screens"] for row in rows),
            "changes_applied": False, "explicit_confirmation_required": True,
            "note": "実装一覧です。実機対応は保証しません。screensが空の操作は画面未割当です。"
                    "device_actionは追加の--enable-device-action指定値です。機能別の前提条件も確認してください。"}


def candidate_report(candidate, confirmation=None):
    """Mirror the 2.1.5 ChangePassword level display for printable ASCII only."""
    entries = (candidate,) if confirmation is None else (candidate, confirmation)
    for value in entries:
        if not isinstance(value, str) or not 1 <= len(value) <= 32 or not value.isascii() or not value.isprintable():
            raise ValueError("管理画面の判定対象は1〜32文字の印字可能な半角英数字・記号・空白です。")
    if len(candidate) <= 4:
        level = "weak"
    elif len(candidate) <= 7 or candidate.isalpha() or candidate.isdigit() or len(set(candidate)) == 1:
        level = "medium"
    else:
        level = "strong"
    report = {"screen": "CHANGE_PASSWORD", "ui_level": level, "weak_warning": level == "weak",
              "changes_applied": False, "router_contacted": False,
              "note": "画面の表示区分です。安全性、現在値との一致、機器での受理は判定しません。"}
    if confirmation is not None:
        report["confirmation_matches"] = hmac.compare_digest(candidate, confirmation)
    return report


def offline_candidate(compare_entry, *, keychain):
    if keychain:
        candidate = keychain_password("candidate", "jcom-router-admin-candidate")
        confirmation = keychain_password("confirmation", "jcom-router-admin-candidate") if compare_entry else None
    else:
        candidate = getpass.getpass("新しい管理パスワード候補（端末内で判定）: ")
        confirmation = getpass.getpass("候補を再入力してください: ") if compare_entry else None
    return candidate_report(candidate, confirmation)


def mcp(live=None, writers=None, candidate_summary=None):
    writers = writers or {}
    available=[PLAN,CATALOG_TOOL,COVERAGE,TIME_ZONES]+(list(LIVE) if live else [])+[x for x in (WRITE,REMOVE,STATIC_WRITE,EXISTING_WRITE) if x["name"] in writers]
    if candidate_summary is not None:
        available.append(CANDIDATE)
    versions = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
    for line in sys.stdin:
        req = None
        try:
            req = _load_json(line)
            if not isinstance(req, dict) or req.get("jsonrpc") != "2.0":
                raise ValueError()
            if "id" not in req:
                continue
            method = req.get("method")
            params = req.get("params", {})
            err = None
            if method == "initialize":
                protocol = params.get("protocolVersion")
                result = {"protocolVersion": protocol if protocol in versions else versions[-1],
                          "capabilities": {"tools": {}},
                          "serverInfo": {"name": "jcom-router-mcp", "version": VERSION}}
            elif method == "tools/list":
                result = {"tools": available}
            elif method == "ping":
                result = {}
            elif method == "tools/call":
                args = params.get("arguments", {})
                name = params.get("name")
                try:
                    if not isinstance(args, dict):
                        raise ValueError("無効な引数です。")
                    if name == PLAN["name"]:
                        value = offline_forward_plan(args)
                    elif name == TIME_ZONES["name"]:
                        if set(args) - {"query"}:
                            raise ValueError("検索語 query のみ指定できます。")
                        value = system_settings.list_time_zones(**args)
                    elif name == CATALOG_TOOL["name"]:
                        if set(args)-{"category"}:
                            raise ValueError("categoryのみ指定できます。")
                        value=list_reads(**args)
                    elif name == COVERAGE["name"]:
                        if set(args) - COVERAGE["inputSchema"]["properties"].keys():
                            raise ValueError("section、screen、unverified_only、evidence、reads、changes、kind以外は指定できません。")
                        value = router_coverage(**args)
                    elif name == CANDIDATE["name"] and candidate_summary is not None:
                        if args:
                            raise ValueError("引数は不要です。候補を送らないでください。")
                        value = candidate_summary
                    elif name in writers:
                        value = writers[name](**args)
                    elif live is not None and name in {t["name"] for t in LIVE}:
                        if name == UPNP_PREVIEW["name"]:
                            value = live(name, args)
                        elif name == "read_upnp_mapping":
                            if set(args) != {"port", "protocol"}:
                                raise ValueError("portとprotocolだけを指定してください。")
                            plan(**args)
                            value = live(name, args)
                        elif name == "audit_router_inventory":
                            if set(args)-{"include_local_details","max_devices"}:
                                raise ValueError("対応するオプションのみ指定してください。")
                            validate_audit_options(**args)
                            value = live(name,args)
                        elif name in ("preview_router_change","prepare_router_change",RULE_PREVIEW["name"],SETTING_PREVIEW["name"]):
                            value=live(name,args)
                        elif name == "read_router_screen":
                            if args.get("screen") not in READABLE_SCREENS:
                                raise ValueError("読み取りに対応した画面を1件指定してください。")
                            screen_queries.validate(args["screen"], {k: v for k, v in args.items() if k != "screen"})
                            value = live(name, args)
                        elif name=="read_router_configuration":
                            fields = {"operation", "account_type"} if args.get("operation") == supplemental_reads.USER_LIST else {"operation"}
                            if "rule_id" in args:
                                if args["rule_id"] is None or args.get("operation") not in OPERATION_NAMES:
                                    raise ValueError("対象の操作とルール番号を指定してください。")
                                supplemental_reads.validate_lookup(args["operation"], args["rule_id"])
                                fields.add("rule_id")
                            if set(args) != fields or args["operation"] not in OPERATION_NAMES:
                                raise ValueError("operationを1件指定してください。")
                            supplemental_reads.validate_scope(args["operation"], args.get("account_type"))
                            value=live(name,args)
                        else:
                            if args:
                                raise ValueError("この読み取りには引数を指定できません。")
                            value = live(name)
                    else:
                        raise ValueError("利用できないツールです。")
                    result = {"content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}]}
                except (ValueError, RuntimeError) as exc:
                    result = {"content": [{"type": "text", "text": str(exc)}], "isError": True}
            else:
                err = {"code": -32601, "message": "Method not found"}
            response = {"jsonrpc": "2.0", "id": req["id"]}
            response.update({"error": err} if err else {"result": result})
        except (ValueError, AttributeError, TypeError, RecursionError):
            response = {"jsonrpc": "2.0", "id": req.get("id") if isinstance(req, dict) else None,
                        "error": {"code": -32600, "message": "Invalid request"}}
        print(json.dumps(response, ensure_ascii=False), flush=True)

def prompt_credentials():
    if not sys.stdin.isatty():
        raise ValueError("実機操作はパスワードを非表示で入力できる端末から実行してください。")
    username = input("管理ユーザー名: ").strip()
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        password = getpass.getpass("管理パスワード: ")
    if not username or not password:
        raise ValueError("管理ユーザー名とパスワードを入力してください。")
    return username, password


def temporary_preview(router, change):
    if change.get("operation") not in ("add", "remove"):
        raise ValueError("転送の追加または削除を指定してください。")
    fields = {"operation", "port", "protocol"}
    if change["operation"] == "add":
        fields.update(("internal_port", "seconds"))
    if set(change) != fields:
        raise ValueError("期限付き転送の引数を確認してください。")
    adding = change["operation"] == "add"
    port, protocol = change["port"], change["protocol"]
    internal, seconds = change.get("internal_port"), change.get("seconds")
    plan(port, protocol, internal)
    if port < 1024:
        raise ValueError("外部ポートは1024以上を指定してください。")
    if adding and (internal is None or internal < 1024 or type(seconds) is not int or not 60 <= seconds <= 3600):
        raise ValueError("内部ポートは1024〜65535、期限は60〜3600秒で指定してください。")
    igd = IGD(router.gateway, router.opener)
    before = igd.inspect_mapping(port, protocol)
    if adding and before["mapping_exists"]:
        raise ValueError("既存の転送を上書きできません。")
    if not adding:
        igd.check_removal(before)
    preview = dict(operation=change["operation"], before=before, status="preview_only",
                   changes_applied=False, write_attempted=False, write_verified_on_device=False,
                   after_proposed=dict(mapping_exists=adding, external_port=port, protocol=protocol))
    if adding:
        preview["after_proposed"].update(internal_port=internal, seconds=seconds,
                                         targets_this_host=True)
        preview["warnings"] = ["実行端末のサービスを外部に公開します。期限が0または指定を超えた場合は対象を再照合して取り消します。確認できないと無期限に残る可能性があります。"]
    else:
        preview["warnings"] = ["転送先と識別名の一致だけでは作成者を証明できません。転送中の通信が切れる可能性があります。"]
    return preview, igd


def recheck_igd(router, identity):
    igd = IGD(router.gateway, router.opener)
    if identity != (igd.local, igd.service, igd.control):
        raise ValueError("UPnPの接続先が変わったため、変更を中止しました。")
    return igd


def apply_temporary(igd, change, before, deadline, *, confirm=False):
    if confirm is not True:
        raise ValueError("期限付き転送の変更には明示承認が必要です。")
    if change["operation"] == "add":
        return igd.add_mapping(change["port"], change["protocol"], change["internal_port"],
                               change["seconds"], deadline=deadline)
    return igd.remove_own_mapping(change["port"], change["protocol"], expected=before, deadline=deadline)


def temporary_cli(args):
    router = Router(args.router, https=True)
    change = {key: getattr(args, key) for key in ("operation", "port", "protocol", "internal_port", "seconds")
              if getattr(args, key) is not None}
    preview, igd = temporary_preview(router, change)
    if not (args.command == "apply-upnp" and args.enable_temporary_forwarding and args.confirm):
        return preview
    deadline = time.monotonic() + 60
    identity = (igd.local, igd.service, igd.control)
    username, password = prompt_credentials()
    router.diagnostics(username, password, temporary=True)
    IGD.check_deadline(deadline)
    print("初回照合から60秒以内に送信できない場合は中止します。", file=sys.stderr)
    print(json.dumps(preview, indent=2, ensure_ascii=False), file=sys.stderr)
    print("この差分を送信する場合のみ APPLY と入力してください。", file=sys.stderr)
    if input().strip() != "APPLY":
        raise ValueError("期限付き転送の変更を中止しました。")
    IGD.check_deadline(deadline)
    return apply_temporary(recheck_igd(router, identity), change, preview["before"], deadline, confirm=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--version", action="version", version=VERSION)
    sub = cli.add_subparsers(dest="command", required=True)
    p = sub.add_parser("plan", help="接続せず、常設転送の設定案を出す", allow_abbrev=False)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--port", type=int)
    source.add_argument("--service-preset", choices=forward_presets.PRESETS)
    p.add_argument("--protocol", choices=port_trigger.PROTOCOLS)
    p.add_argument("--internal-port", type=int)
    p.add_argument("--external-port-end", type=int)
    mapping = sub.add_parser("upnp-mapping", allow_abbrev=False, help="指定したUPnP転送の期限を照会")
    mapping.add_argument("--router", required=True)
    mapping.add_argument("--port", type=int, required=True)
    mapping.add_argument("--protocol", choices=("TCP", "UDP"), required=True)
    for command in ("preview-upnp", "apply-upnp"):
        up = sub.add_parser(command, allow_abbrev=False, help="期限付きUPnP転送の比較。apply-upnpのみ承認後に変更")
        up.add_argument("operation", choices=("add", "remove"))
        up.add_argument("--router", required=True)
        up.add_argument("--protocol", choices=("TCP", "UDP"), required=True)
        up.add_argument("--port", type=int, required=True)
        up.add_argument("--internal-port", type=int)
        up.add_argument("--seconds", type=int)
        up.add_argument("--enable-temporary-forwarding", action="store_true")
        up.add_argument("--confirm", action="store_true")
    d = sub.add_parser("status", help="LAN内のルーターを診断する。設定変更なし")
    d.add_argument("--router", required=True)
    d.add_argument("--http", action="store_true", help="信頼する自宅LANに限り、暗号化されないHTTPを許可")
    l=sub.add_parser("catalog",help="対応する操作の一覧。接続しない")
    l.add_argument("--category",choices=CATEGORIES)
    for command, hint in (("settings", "IP予約と常設転送の設定概要を確認"),
                          ("capabilities", "各機能の応答と有効状態を確認"),
                          ("audit", "接続端末・IP予約・常設転送・UPnP転送を照合"),
                          ("docsis", "DOCSISの信号レベル・接続手順を確認"),
                          ("mta", "電話回線の受話器状態・起動手順を確認")):
        ds = sub.add_parser(command, help=hint, allow_abbrev=False)
        ds.add_argument("--router", required=True)
        ds.add_argument("--http", action="store_true")
        if command == "audit":
            ds.add_argument("--include-local-details", action="store_true", help="LAN内IPv4と端末名を表示")
            ds.add_argument("--max-devices", type=int, default=40, help="表示端末数の上限（1〜100、既定40）")
    sp = sub.add_parser("preview-setting", aliases=["apply-setting"], help="WAN側IPv4・DNS・MACクローン・IPv6有効切替・LAN側IPv6・DHCP・LANサブネット縮小と拡大・疎通診断・共有Ping停止・ネットワーク詳細・リモート管理の停止・ポート変更・許可元・DMZ・動的DNS・日時・ログ抽出・手動ファームウェア更新・設定復元・OpenVPN設定の保存・設定やログと保護者向けレポートの保存・USB取り外し・共有用とVPN用の利用者追加・削除・匿名共有切替・DLNA共有切替と再スキャン・認証なしのメインSSID編集・ゲストWi-Fi切替・名前変更・非表示・端末間分離・インターネット専用設定・削除・SSID別ルール削除・静的経路・アクセス制御・Wi-Fi停止予定・保護者設定の共通ルールの削除・管理画面の表示言語・ログイン画像認証・WPSボタン・無線詳細・Wi-Fi停止予定の追加と編集・Wi-Fi再起動・無線設定の初期化・Wi-Fi復元要求・動作モード切替・WAN接続・切断・ブリッジ切替・本体再起動・工場出荷時への初期化・チャネル測定・ファームウェア更新確認と自動更新設定・ファイアウォール設定とIPv4ルール削除・IPフィルター・ALG・ポートトリガー・端末名・端末ルール・起動要求・保護者制限・初期周波数・再起動予定・UPnPの差分確認。apply-settingのみ明示承認で変更", allow_abbrev=False)
    sp.add_argument("kind", choices=READS)
    sp.add_argument("--router", required=True)
    sp.add_argument("--http", action="store_true")
    sp.add_argument("--target", dest="lan_ipv4", help="対象端末のIPv4。trust操作では--active onで除外")
    sp.add_argument("--always", action="store_true", default=None, help="制限ルールの新規登録・時間帯変更で常時適用")
    sp.add_argument("--timer-seconds", type=int, help="NAT保持時間（秒）。TCPは30〜432000、UDPは30〜3600")
    sp.add_argument("--management-port", type=int, help="有効なリモート管理の変更先ポート（1025〜49151）")
    sp.add_argument("--vpn", choices=network_options.VPN)
    for field in wan_settings.PARAMS:
        sp.add_argument("--" + field.replace("_", "-"))
    sp.add_argument("--lan-mode", choices=ipv6_settings.MODES)
    sp.add_argument("--start-byte")
    sp.add_argument("--end-byte")
    sp.add_argument("--pool-start")
    sp.add_argument("--pool-end")
    sp.add_argument("--lease-minutes", type=int)
    sp.add_argument("--router-ipv4", help="変更後のルーターIPv4")
    sp.add_argument("--lan-prefix", type=int, choices=(8, 16, 24), help="LAN縮小は16か24、拡大は8か16、移行は8・16・24")
    sp.add_argument("--facility", choices=system_settings.FACILITIES)
    sp.add_argument("--report-type", choices=screen_queries.TYPES)
    sp.add_argument("--period", choices=system_settings.PERIODS)
    sp.add_argument("--zone-index", type=int)
    sp.add_argument("--ntp-host")
    sp.add_argument("--usb-id", type=int, help="usb_getで照合したUSB機器番号")
    sp.add_argument("--server-number", type=int)
    sp.add_argument("--interface-id", type=int, choices=(0, 1, 2))
    for key, options in wireless.BASIC_OPTIONS.items():
        sp.add_argument("--" + key.replace("_", "-"), choices=options)
    sp.add_argument("--beacon-ms", type=int)
    sp.add_argument("--dtim-interval", type=int)
    sp.add_argument("--ssid-index", type=int)
    sp.add_argument("--level", choices=FIREWALL_LEVELS)
    sp.add_argument("--block", choices=firewall.BLOCKS)
    sp.add_argument("--blocked", choices=("on", "off"))
    sp.add_argument("--service", choices=alg.SERVICES)
    sp.add_argument("--effect", choices=("allow", "block"))
    sp.add_argument("--device-name", help="接続端末の新しい表示名")
    sp.add_argument("--rule-name", help="サイト、キーワード、サービス名。秘密情報を含めないでください")
    sp.add_argument("--site-type", choices=("site", "keyword"))
    sp.add_argument("--protocol", choices=("TCP", "UDP", "TCP/UDP"))
    for field in ip_filter.FIELDS:
        sp.add_argument("--" + field.replace("_", "-"), type=str if field.endswith("_ipv4") else int)
    for field in port_trigger.FIELDS:
        option = "--" + field.replace("_", "-")
        if field.endswith("_protocol"):
            sp.add_argument(option, choices=port_trigger.PROTOCOLS)
        else:
            sp.add_argument(option, type=int)
    sp.add_argument("--start-port", type=int)
    sp.add_argument("--end-port", type=int)
    sp.add_argument("--new-filter-mode", choices=("blacklist", "whitelist"))
    sp.add_argument("--clear-rule-count", type=int, help="全削除またはモード変更で消去するルール件数")
    sp.add_argument("--filter-mode", choices=("blacklist", "whitelist"))
    sp.add_argument("--language", choices=admin_language.LOCALES, help="本人の管理画面表示言語")
    sp.add_argument("--remote-start", help="許可元の単一IPまたは開始IP")
    sp.add_argument("--remote-end", help="許可範囲の終了IP")
    sp.add_argument("--rule-id", type=int)
    sp.add_argument("--days", nargs="+", choices=DAYS)
    sp.add_argument("--end-time")
    sp.add_argument("--frequency-mhz", type=int)
    sp.add_argument("--active", choices=("on", "off"))
    sp.add_argument("--day", choices=DAYS)
    sp.add_argument("--start-time")
    screen = sub.add_parser("screen", help="管理画面別に関連設定の要約を取得")
    screen.add_argument("screen", choices=READABLE_SCREENS)
    screen.add_argument("--target", dest="lan_ipv4", help="ホーム・IPv6・DMZ・常設転送・UPnP・IP予約・保護者制限・WOL・MACフィルター・MACパススルーで照合する端末のIPv4")
    screen.add_argument("--interface-id", type=int, choices=(0, 1, 2), help="無線詳細の測定結果またはSSID別照会の対象")
    screen.add_argument("--ssid-index", type=int, help="メインは0、ゲストは一覧の正の番号")
    screen.add_argument("--named-log", action="store_true", default=None, help="LOG_ANALYSISでローカル指定のログを比較")
    screen.add_argument("--rule-name", help="サイト・キーワードまたはサービスの登録名を照合")
    screen.add_argument("--site-type", choices=("site", "keyword"))
    screen.add_argument("--port", type=int, help="サービス制限、ファイアウォール、常設転送、ポートトリガーの照合対象ポート")
    screen.add_argument("--protocol", choices=("TCP", "UDP"))
    screen.add_argument("--remote-source", help="REMOTE_ACCESSで許可一覧と照合する接続元の単一IPv4またはIPv6")
    screen.add_argument("--current-destination", action="store_true", default=None,
                        help="DMZの現在の有効な転送先と接続端末・予約を照合（--targetと併用不可）")
    screen.add_argument("--wps-readiness", action="store_true", default=None, help="メインWi-FiのWPS開始条件を確認")
    screen.add_argument("--restart-interfaces", type=int, nargs="+", choices=(0, 1, 2),
                        help="無線詳細で指定帯域の再起動の影響だけを確認。再起動は行わない")
    screen.add_argument("--route-checks", type=int, choices=range(1, link_diagnostics.POLL_LIMIT + 1),
                        help="診断の共有経路結果を照会する最大回数（既定1）")
    screen.add_argument("--report-type", choices=screen_queries.TYPES)
    screen.add_argument("--period", choices=screen_queries.PERIODS)
    screen.add_argument("--router", required=True)
    screen.add_argument("--http", action="store_true")
    candidate_cli = sub.add_parser("check-admin-candidate", allow_abbrev=False, help="管理パスワード候補の画面上の強度を非表示入力で確認（オフライン）")
    zones = sub.add_parser("time-zones", help="地域番号と夏時間対応を検索（オフライン）", allow_abbrev=False)
    zones.add_argument("--query", default="", help="都市名・GMT表記の一部または地域番号")
    cov = sub.add_parser("coverage", help="管理画面のAPI候補と対応状況（オフライン）")
    cov.add_argument("--kind", help="--changesの操作名で比較用MCP入力形式を表示（UPnPはmcp_apply名）")
    cov.add_argument("--reads", action="store_true", help="画面別の照会方法を表示（--screenで入力形式も表示）")
    cov.add_argument("--changes", action="store_true", help="実装済み操作、比較方法と許可条件を表示（--screenで絞り込み可）")
    cov.add_argument("--evidence", choices=EVIDENCE, help="--unverified-onlyで保存済みコードの確認範囲を指定")
    cov.add_argument("--unverified-only", action="store_true", help="未対応APIと確認事項を表示（--sectionまたは--screenで絞り込み可）")
    filters = cov.add_mutually_exclusive_group()
    filters.add_argument("--section", choices=FRONTEND)
    filters.add_argument("--screen", choices=["all", *SCREENS])
    rp = sub.add_parser("preview-rule", aliases=["apply-rule"], help="転送・予約の差分確認。apply-ruleのみ明示承認で変更", allow_abbrev=False)
    rp.add_argument("kind", choices=METHODS)
    rp.add_argument("--router", required=True)
    rp.add_argument("--http", action="store_true")
    rp.add_argument("--target", required=True)
    rp.add_argument("--external-port", type=int)
    rp.add_argument("--external-port-end", type=int, help="既存の範囲転送の終了ポート")
    rp.add_argument("--protocol", choices=port_trigger.PROTOCOLS)
    rp.add_argument("--service-preset", choices=forward_presets.PRESETS)
    rp.add_argument("--new-internal-port", type=int)
    rp.add_argument("--new-external-port", type=int)
    rp.add_argument("--new-protocol", choices=port_trigger.PROTOCOLS)
    rp.add_argument("--new-rule-label")
    rp.add_argument("--new-range-start", type=int)
    rp.add_argument("--new-range-end", type=int)
    rp.add_argument("--new-lan-ipv4")
    g=sub.add_parser("get",help="名前を指定してルーターの設定を読み取り")
    g.add_argument("operation",choices=OPERATION_NAMES)
    g.add_argument("--rule-id", type=int, dest="lookup_rule_id", help="静的経路・アクセス制御・Wi-Fi停止予定のルール番号")
    g.add_argument("--account-type", choices=tuple(supplemental_reads.ACCOUNT_PATHS), help="user_listの利用者種別")
    g.add_argument("--router",required=True)
    g.add_argument("--http",action="store_true")
    for name,hint in (("preview","IP予約または常設転送の差分を実機で確認"),
                      ("prepare","実機の書込形式・差分を照合。送信しない"),
                      ("apply","実験的な新規1件追加。既定は下書きのみ")):
        ch=sub.add_parser(name, help=hint, allow_abbrev=False)
        ch.add_argument("kind",choices=KINDS)
        ch.add_argument("--target",required=True)
        ch.add_argument("--router",required=True)
        ch.add_argument("--http",action="store_true")
        ch.add_argument("--reserved-ipv4", help="新規予約先のIPv4。省略時は現在のIP")
        ch.add_argument("--external-port",type=int)
        ch.add_argument("--internal-port",type=int)
        ch.add_argument("--external-port-end",type=int,help="範囲転送の内外共通の終了ポート")
        ch.add_argument("--protocol",choices=port_trigger.PROTOCOLS)
        ch.add_argument("--service-preset", choices=forward_presets.PRESETS)
        if name == "apply":
            ch.add_argument("--enable-experimental-creation", action="store_true", help="--confirm 併用時のみ設定を送信（実機書込未検証）")
            ch.add_argument("--confirm", action="store_true", help="指定した1件の追加を承認")
            ch.add_argument("--rule-label", help="常設転送の送信時に必須。英数字・ハイフン・下線1〜32文字")
    m = sub.add_parser("mcp", allow_abbrev=False, help="ローカルのstdio MCPを開始")
    m.add_argument("--router", help="実機読み取りを使う場合のみ、ルーターのLAN IPv4")
    m.add_argument("--http", action="store_true")
    for parser in (candidate_cli, m):
        parser.add_argument("--compare-entry", action="store_true", help="管理パスワード候補と再入力の一致をオフラインで照合")
    m.add_argument("--check-admin-candidate", action="store_true", help="専用キーチェーン項目の候補を起動時に判定（オフライン専用）")
    m.add_argument("--keychain-account", help="利用者が作成したキーチェーン項目のアカウント名")
    m.add_argument("--keychain-service", help="利用者が作成したキーチェーン項目のサービス名")
    for parser in (sp, m):
        parser.add_argument("--firmware-file", help="手動更新専用。所有者が選択したbinまたはimgファイル")
        parser.add_argument("--firmware-sha256", help="配布元が公表した更新ファイルのSHA-256")
        parser.add_argument("--restore-file", help="設定復元専用。所有者が選択したbinまたはconfファイル")
        parser.add_argument("--enable-device-action", choices=device_actions.ACTIONS,
                            help="本体操作・リモート管理停止とポート変更・動作モード切替・WAN接続操作・WANブリッジ切替・Wi-Fi停止予定の追加と編集・無線初期化・Wi-Fi復元要求・認証なしのメインSSID編集・ゲストSSIDの名前変更・非表示・端末間分離・インターネット専用設定・削除・共有用とVPN用の利用者追加・削除・匿名共有切替・DLNA操作・USB取り外し・IPv4ファイアウォールルール削除・手動ファームウェア更新・設定復元・OpenVPN設定の保存・設定やログと保護者向けレポートの保存のうち1種類だけ許可。実験的変更の許可と個別承認も必要")
        parser.add_argument("--diagnostic-target", help="疎通診断専用。所有者が許可した単一IP。既定はグローバルIPのみ")
        parser.add_argument("--ping-ipv6-source", choices=link_diagnostics.SOURCES,
                            help="IPv6 Pingの送信元。既定global、linklocalとcommufaはfe80::/64宛て専用")
        for name, (low, high, default, label) in link_diagnostics.LIMITS.items():
            parser.add_argument("--" + name.replace("_", "-"), type=int,
                                help=f"{label}（{low}〜{high}、既定{default}）")
    for parser in (sp, rp, m):
        parser.add_argument("--enable-experimental-changes", action="store_true",
                            help="疎通診断・共有Ping停止・端末起動要求・登録・設定変更の実験機能を許可。プレビューコマンドは常に読み取りのみ")
    for parser in (sp, rp):
        parser.add_argument("--confirm", action="store_true", help="apply-* のみ。差分表示後に端末で再確認")
    m.add_argument("--enable-experimental-creation", action="store_true",
                   help="検証環境のみ：実機未検証の常設設定追加ツールを公開")
    m.add_argument("--enable-temporary-forwarding", action="store_true",
                   help="所有者向け：この端末への期限付きUPnPルール追加を許可")
    k = sub.add_parser("setup-keychain", help="macOSでログイン用パスワードを非表示入力して登録")
    k.add_argument("--account",required=True)
    k.add_argument("--service",default="local-router")
    args = cli.parse_args()
    try:
        if args.command == "check-admin-candidate":
            if not sys.stdin.isatty():
                raise ValueError("非表示入力できる端末で実行してください。")
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                summary = offline_candidate(args.compare_entry, keychain=False)
            print(json.dumps(summary, ensure_ascii=False))
            return 0
        if args.command == "setup-keychain":
            if sys.platform!="darwin" or not sys.stdin.isatty():
                raise ValueError("Macのターミナルで実行してください。")
            return subprocess.call(["/usr/bin/security","add-generic-password","-a",args.account,
                                    "-s",args.service,"-U","-w"])
        action = args.enable_device_action if args.command == "mcp" else getattr(args, "kind", None)
        if action == private_export.NAMED_LOG:
            scoped_reads.path_for("log_get_type", https=not args.http)
        selected_account = service_account.select(action)
        selected_file = None
        if any(getattr(args, flag, None) is not None for flag in ("restore_file", "firmware_file", "firmware_sha256")):
            target = args.enable_device_action if args.command == "mcp" else args.kind
            if args.http or target not in device_upload.PATHS:
                raise ValueError("ファイル指定はHTTPSの設定復元または手動更新専用です。")
            if target == device_upload.UPGRADE and args.restore_file is None:
                selected_file = device_upload.select(args.firmware_file, target, args.firmware_sha256)
            elif target == device_upload.KIND and args.firmware_file is None and args.firmware_sha256 is None:
                selected_file = device_upload.select(args.restore_file)
            else:
                raise ValueError("操作とファイル指定が一致しません。")
        diagnostic_target = None
        if hasattr(args, "diagnostic_target"):
            options = {name: getattr(args, name) for name in link_diagnostics.LIMITS if getattr(args, name) is not None}
            if args.ping_ipv6_source is not None:
                options["ping_ipv6_source"] = args.ping_ipv6_source
            diagnostic_target = link_diagnostics.configured_target(
                args.diagnostic_target, None if args.command == "mcp" else args.kind, **options)
        if args.command == "mcp":
            if args.compare_entry and not args.check_admin_candidate:
                raise ValueError("再入力との照合には --check-admin-candidate が必要です。")
            if not any((diagnostic_target, args.router, args.keychain_account, args.keychain_service, args.http,args.enable_device_action,args.enable_temporary_forwarding,args.enable_experimental_creation,args.enable_experimental_changes)):
                if args.check_admin_candidate:
                    summary = offline_candidate(args.compare_entry, keychain=True)
                    return mcp(candidate_summary=summary)
                return mcp()
            if args.check_admin_candidate:
                raise ValueError("候補の判定はオフラインMCP専用です。")
            if not all((args.router, args.keychain_account, args.keychain_service)):
                raise ValueError("実機MCPでは --router, --keychain-account, --keychain-service をすべて指定してください。")
            router = Router(args.router, https=not args.http, diagnostic_target=diagnostic_target, selected_file=selected_file, selected_account=selected_account)
            changes = ChangeSession(device_action=getattr(args, "enable_device_action", None)) if args.enable_experimental_changes else None
            temporary = ChangeSession() if args.enable_temporary_forwarding and not args.http else None

            def live(name, audit=None):
                if name == UPNP_PREVIEW["name"]:
                    if temporary:
                        temporary.pending = None
                    preview, igd = temporary_preview(router, audit)
                    if not temporary:
                        return preview
                    identity = (igd.local, igd.service, igd.control)
                    return temporary.remember(preview, audit, (identity, preview["before"]), 60)
                if name == "read_upnp_mapping":
                    return IGD(router.gateway, router.opener).inspect_mapping(**audit)
                if name == "read_router_screen" and audit.get("named_log"):
                    scoped_reads.path_for("log_get_type", https=not args.http)
                if name == "read_router_configuration" and audit["operation"] in scoped_reads.READS:
                    scoped_reads.path_for(audit["operation"], https=not args.http)
                if name == "read_router_configuration" and audit["operation"] == supplemental_reads.USER_LIST and args.http:
                    raise ValueError("利用者件数の照会にはHTTPSが必要です。")
                if changes is not None and name in (RULE_PREVIEW["name"], SETTING_PREVIEW["name"]):
                    changes.pending = None
                return router.diagnostics(args.keychain_account,
                    keychain_password(args.keychain_account, args.keychain_service),
                    include_settings=name=="get_router_settings",extras=name=="get_router_capabilities",
                    audit=(audit or {}) if name=="audit_router_inventory" else None,
                    line_report={"read_docsis_signal": "docsis", "read_mta_status": "mta"}.get(name),
                    screen=audit["screen"] if name == "read_router_screen" else None,
                    screen_options={k: v for k, v in audit.items() if k != "screen"} if name == "read_router_screen" else None,
                    changes=changes,
                    setting=audit if name == SETTING_PREVIEW["name"] else None,
                    lookup_rule_id=audit.get("rule_id") if name=="read_router_configuration" else None,
                    account_type=audit.get("account_type") if name=="read_router_configuration" else None,
                    operation=audit.get("operation") if name=="read_router_configuration" else None,
                    change=audit if name in ("preview_router_change","prepare_router_change",RULE_PREVIEW["name"]) else None,
                    prepare_change=name=="prepare_router_change", rule_preview=name==RULE_PREVIEW["name"])
            def approve_temporary(operation, /, **approval):
                change, (identity, before), deadline = temporary.consume(**approval)
                if change["operation"] != operation:
                    raise ValueError("期限付き転送の操作がプレビューと一致しません。")
                router.diagnostics(args.keychain_account, keychain_password(args.keychain_account, args.keychain_service),
                                   temporary=True)
                return apply_temporary(recheck_igd(router, identity), change, before, deadline, confirm=True)

            writers={}
            if temporary:
                writers[WRITE["name"]] = lambda **kw: approve_temporary("add", **kw)
                writers[REMOVE["name"]] = lambda **kw: approve_temporary("remove", **kw)
            if args.enable_experimental_creation:
                def create(confirm=False, **change):
                    if confirm is not True:
                        raise ValueError("設定追加の明示承認が必要です。")
                    if "rule_label" in change and change.get("kind") != "add_static_forward":
                        raise ValueError("IP予約にはルール名を指定できません。")
                    rule_label = change.pop("rule_label", None)
                    return router.diagnostics(args.keychain_account,
                        keychain_password(args.keychain_account,args.keychain_service),
                        change=change,apply_change=True,confirm=confirm,rule_label=rule_label)
                writers[STATIC_WRITE["name"]]=create
            if changes is not None:
                def update(**approval):
                    if set(approval) != {"confirm", "preview_id"} or approval["confirm"] is not True:
                        raise ValueError("プレビューIDと明示承認が必要です。")
                    return apply_existing(router, changes, args.keychain_account,
                                          keychain_password(args.keychain_account, args.keychain_service),
                                          **approval)
                writers[EXISTING_WRITE["name"]] = update
            return mcp(live,writers)
        inventory_options = None
        if args.command == "audit":
            inventory_options = dict(include_local_details=args.include_local_details, max_devices=args.max_devices)
            validate_audit_options(**inventory_options)
        screen_options = {}
        if args.command == "screen":
            screen_options = {k: getattr(args, k) for k in ("report_type", "period", "interface_id", "ssid_index", "lan_ipv4", "route_checks", "wps_readiness", "named_log", "current_destination", "remote_source", "rule_name", "site_type", "port", "protocol", "restart_interfaces") if getattr(args, k) is not None}
            screen_queries.validate(args.screen, screen_options)
            if screen_options.get("named_log"):
                scoped_reads.path_for("log_get_type", https=not args.http)
        apply = args.command == "apply" and args.enable_experimental_creation and args.confirm
        update_enabled = (args.command in ("apply-rule", "apply-setting")
                          and args.enable_experimental_changes and args.confirm)
        if args.command == "plan":
            fields = ("port", "protocol", "internal_port", "external_port_end", "service_preset")
            value = offline_forward_plan({k: getattr(args, k) for k in fields if getattr(args, k) is not None})
        elif args.command in ("preview-upnp", "apply-upnp"):
            value = temporary_cli(args)
        elif args.command == "upnp-mapping":
            plan(args.port, args.protocol)
            router = Router(args.router)
            value = IGD(router.gateway, router.opener).inspect_mapping(args.port, args.protocol)
        elif args.command == "time-zones":
            value = system_settings.list_time_zones(args.query)
        elif args.command == "coverage":
            value = router_coverage(args.section, args.screen, unverified_only=args.unverified_only, changes=args.changes, kind=args.kind, reads=args.reads, evidence=args.evidence)
        elif args.command=="catalog":
            value=list_reads(args.category)
        else:
            if args.command == "get":
                supplemental_reads.validate_lookup(args.operation, args.lookup_rule_id)
                supplemental_reads.validate_scope(args.operation, args.account_type)
                if args.operation in scoped_reads.READS:
                    scoped_reads.path_for(args.operation, https=not args.http)
                if args.operation == supplemental_reads.USER_LIST and args.http:
                    raise ValueError("利用者件数の照会にはHTTPSが必要です。")
            if args.command in ("preview", "prepare", "apply") and args.kind == "reserve_ip" and any(
                    value is not None for value in (args.external_port, args.external_port_end, args.internal_port, args.protocol, args.service_preset, getattr(args, "rule_label", None))):
                raise ValueError("IP予約には転送用の引数を指定できません。")
            router = Router(args.router, https=not args.http, diagnostic_target=diagnostic_target, selected_file=selected_file, selected_account=selected_account)
            username, password = prompt_credentials()
            setting = None
            if args.command in ("preview-setting", "apply-setting"):
                setting = {"kind": args.kind}
                if args.blocked is not None:
                    setting["blocked"] = args.blocked == "on"
                if args.active is not None:
                    setting["active"] = args.active == "on"
                for key in ("day", "start_time", "frequency_mhz", "rule_id", "language", "remote_start", "remote_end", "days", "end_time", "lan_ipv4",
                            "filter_mode", "new_filter_mode", "clear_rule_count", "always", "effect", "service", "level", "block", "device_name", "rule_name", "site_type", "protocol", "start_port", "end_port",
                            *wan_settings.PARAMS, "lan_mode", "start_byte", "end_byte", "pool_start", "pool_end", "lease_minutes", "lan_prefix", "router_ipv4",
                            "timer_seconds", "management_port", "vpn", "facility", "period", "report_type", "zone_index", "ntp_host", "server_number", "usb_id",
                            "interface_id", "ssid_index", *wireless.INTERVALS, *wireless.BASIC_OPTIONS, *port_trigger.FIELDS, *ip_filter.FIELDS):
                    if getattr(args, key) is not None:
                        setting[key] = getattr(args, key)
            change=None
            if args.command in ("preview-rule", "apply-rule"):
                change = {"kind": args.kind, "lan_ipv4": args.target}
                for key in ("service_preset", "external_port", "external_port_end", "new_range_start", "new_range_end", "protocol",
                            "new_protocol", "new_external_port", "new_rule_label", "new_internal_port", "new_lan_ipv4"):
                    if getattr(args, key) is not None:
                        change[key] = getattr(args, key)
            if args.command in ("preview","prepare","apply"):
                change={"kind":args.kind,"lan_ipv4":args.target}
                if args.reserved_ipv4 is not None:
                    if args.kind != "reserve_ip":
                        raise ValueError("予約先IPv4はIP予約専用です。")
                    change["reserved_ipv4"] = args.reserved_ipv4
                if args.service_preset is not None:
                    if any(v is not None for v in (args.external_port, args.internal_port, args.external_port_end,
                                                   args.protocol, getattr(args, "rule_label", None))):
                        raise ValueError("定義済みサービスと手入力の設定は併用できません。")
                    change["service_preset"] = args.service_preset
                elif args.kind=="add_static_forward":
                    change.update(external_port=args.external_port,internal_port=args.internal_port,protocol=args.protocol)
                    if args.external_port_end is not None:
                        change["external_port_end"] = args.external_port_end
            changes = ChangeSession(device_action=getattr(args, "enable_device_action", None)) if update_enabled else None
            value = router.diagnostics(username, password, changes=changes,
                                       audit=inventory_options, include_settings=args.command == "settings",
                                       extras=args.command == "capabilities",
                                       line_report=args.command if args.command in ("docsis", "mta") else None,
                                       operation=getattr(args,"operation",None),change=change,
                                       lookup_rule_id=getattr(args,"lookup_rule_id",None),
                                       account_type=getattr(args,"account_type",None),
                                       screen=getattr(args, "screen", None), screen_options=screen_options, setting=setting, rule_preview=args.command in ("preview-rule", "apply-rule"),
                                       prepare_change=args.command in ("prepare","apply"),apply_change=apply,confirm=apply,
                                       rule_label=getattr(args,"rule_label",None))
            if update_enabled and value["status"] == "preview_only":
                ticket = value.pop("preview_id")
                print(json.dumps(value, indent=2, ensure_ascii=False), file=sys.stderr)
                print("この差分を送信する場合のみ APPLY と入力してください。", file=sys.stderr)
                if input().strip() != "APPLY":
                    raise ValueError("設定変更を中止しました。")
                value = apply_existing(router, changes, username, password, preview_id=ticket, confirm=True)
        print(json.dumps(value, indent=2, ensure_ascii=False))
        if (apply or update_enabled) and value["status"] in ("review", "report_scope_unconfirmed", "write_outcome_uncertain", "diagnostic_outcome_uncertain", "measurement_uncertain", "measurement_rejected", "firmware_check_uncertain", "wps_outcome_uncertain", "wifi_restart_uncertain", "device_action_uncertain", "wan_connection_uncertain", "wifi_defaults_uncertain", "wifi_restore_uncertain", "operation_mode_uncertain"):
            return 1
    except (ValueError, RuntimeError, EOFError, getpass.GetPassWarning) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    if sys.argv[1:2] == ["mcp"]:
        # MCP stdio uses UTF-8 independently of the launching client's locale.
        sys.stdin.reconfigure(encoding="utf-8", errors="strict")
        sys.stdout.reconfigure(encoding="utf-8", errors="strict")
    sys.exit(main())
