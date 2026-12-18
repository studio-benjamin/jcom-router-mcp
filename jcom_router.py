"""Standalone, local diagnostic helper for the J:COM HUMAX HGJ310V4."""
import argparse
import base64
import getpass
import hashlib
import ipaddress
import json
import sys
import subprocess
import urllib.error
import urllib.request
import warnings

VERSION = "0.2.0"
LAN = tuple(ipaddress.ip_network(cidr) for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
READ = (
    ("about", "/gateway/about"), ("wan", "/network/wan"),
    ("port_forward", "/service/portForwarding"), ("reservation", "/service/reservedIP"),
)
JCOM = "https://cs.myjcom.jp/1627_234/articles/%E3%83%A1%E3%83%83%E3%82%B7%E3%83%A5wi-fi/%E3%83%A1%E3%83%83%E3%82%B7%E3%83%A5wi-fi%E3%82%A2%E3%83%97%E3%83%AA%E3%81%94%E5%88%A9%E7%94%A8%E3%82%AC%E3%82%A4%E3%83%89/6790bf1a63f0175c4c0eda06"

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
    return p.stdout.rstrip("\r\n")

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

class Router:
    def __init__(self, address, https=False):
        self.base = ("https" if https else "http") + "://" + local_ip(address) + "/api/v1"
        # Never route LAN credentials via a proxy or redirect.
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        self.token = None

    def _request(self, path, body=None, auth=False):
        payload = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=payload,
                                     headers={"Content-Type": "application/json"})
        if auth:
            req.add_header("Access-Token", self.token)
        try:
            with self.opener.open(req, timeout=8) as response:
                value = json.loads(response.read(262145))
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"ルーターが HTTP {exc.code} を返しました。") from None
        except (OSError, ValueError):
            raise RuntimeError("ルーターの応答を取得できません。接続先・LAN・HTTPS設定を確認してください。") from None
        if not isinstance(value, dict):
            raise RuntimeError("対応していないルーター応答です。")
        return value

    def diagnostics(self, username, password, include_settings=False):
        challenge = self._request("/gateway/users/login/auth").get("web_key")
        if not isinstance(challenge, str) or not 1 <= len(challenge) <= 1024:
            raise RuntimeError("対応するログイン画面が見つかりません。")
        digest = hashlib.pbkdf2_hmac("sha512", password.encode(), challenge.encode(), 2048, 32).hex()
        reply = self._request("/gateway/users/login",
                  {"userName": username, "password": base64.b64encode(
                      ("HS\x0e" + username + "\x0e" + digest).encode()).decode()})
        self.token = reply.get("accessToken")
        if not isinstance(self.token, str) or not self.token:
            raise RuntimeError("ログインできません。管理画面の認証情報を確認してください。")
        try:
            res = {}
            for name, path in READ:
                res[name] = self._request(path, auth=True)
                if name == "about" and res[name].get("modelName") != "HGJ310V4":
                    raise RuntimeError("この版はHUMAX HGJ310V4専用です。")
            return summarize(res, include_settings=include_settings)
        finally:
            try:
                self._request("/gateway/users/logout", {}, auth=True)
            except RuntimeError:
                pass
            self.token = None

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
        rules = res[key].get("rules")
        return len(rules) if isinstance(rules, list) else None
    wan = res["wan"].get("interfaces", [])
    classes = {ipv4_class(i["ipv4"].get("address")) for i in wan if isinstance(i, dict)
               and isinstance(i.get("ipv4"), dict) and i.get("connectivity") == "connected"}
    order = ("global", "shared", "non_global", "unavailable")
    value = {"model": "HGJ310V4", "wan_ipv4": next((c for c in order if c in classes), "unavailable"),
             "port_forward_rules": rule_count("port_forward"),
             "reserved_devices": rule_count("reservation"), "changes_applied": False}
    if include_settings:
        for output, key in (("port_forwarding", "port_forward"), ("ip_reservation", "reservation")):
            config = res[key]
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
PLAN = tool("plan_port_forwarding", "任意のTCP/UDPポート転送の設定案を作成。ルーターは変更しない。",
            {"port": PORT, "internal_port": PORT, "protocol": {"enum": ["TCP", "UDP"]}},
            ["port", "protocol"])
LIVE = (
    tool("get_router_status", "設定済みのLAN内ルーターから機種とWAN接続の概況を取得。"),
    tool("get_router_settings", "設定済みのLAN内ルーターからIP予約とポート転送の有効状態・登録件数・上限を取得。"),
)

def mcp(live=None):
    available = [PLAN] + (list(LIVE) if live is not None else [])
    versions = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
    for line in sys.stdin:
        req = None
        try:
            req = json.loads(line)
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
                        if set(args) - {"port", "protocol", "internal_port"} or not {"port", "protocol"} <= set(args):
                            raise ValueError("portとprotocolを指定してください。")
                        value = plan(**args)
                    elif live is not None and name in {t["name"] for t in LIVE}:
                        if args:
                            raise ValueError("実機の読み取りには引数を指定できません。")
                        value = live(name == "get_router_settings")
                    else:
                        raise ValueError("利用できないツールです。")
                    result = {"content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}]}
                except (ValueError, RuntimeError) as exc:
                    result = {"content": [{"type": "text", "text": str(exc)}], "isError": True}
            else:
                err = {"code": -32601, "message": "Method not found"}
            response = {"jsonrpc": "2.0", "id": req["id"]}
            response.update({"error": err} if err else {"result": result})
        except (ValueError, AttributeError, TypeError):
            response = {"jsonrpc": "2.0", "id": req.get("id") if isinstance(req, dict) else None,
                        "error": {"code": -32600, "message": "Invalid request"}}
        print(json.dumps(response, ensure_ascii=False), flush=True)

def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--version", action="version", version=VERSION)
    sub = cli.add_subparsers(dest="command", required=True)
    p = sub.add_parser("plan", help="接続せず、設定手順を出す")
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--protocol", choices=("TCP","UDP"), required=True)
    p.add_argument("--internal-port", type=int)
    d = sub.add_parser("status", help="LAN内のルーターを診断する。設定変更なし")
    d.add_argument("--router", required=True)
    d.add_argument("--http", action="store_true", help="信頼する自宅LANに限り、暗号化されないHTTPを許可")
    m = sub.add_parser("mcp", help="ローカルのstdio MCPを開始")
    m.add_argument("--router", help="実機読み取りを使う場合のみ、ルーターのLAN IPv4")
    m.add_argument("--http", action="store_true")
    m.add_argument("--keychain-account", help="利用者が作成したキーチェーン項目のアカウント名")
    m.add_argument("--keychain-service", help="利用者が作成したキーチェーン項目のサービス名")
    args = cli.parse_args()
    try:
        if args.command == "mcp":
            if not any((args.router, args.keychain_account, args.keychain_service, args.http)):
                return mcp()
            if not all((args.router, args.keychain_account, args.keychain_service)):
                raise ValueError("実機MCPでは --router, --keychain-account, --keychain-service をすべて指定してください。")
            router = Router(args.router, https=not args.http)
            def live(include_settings):
                return router.diagnostics(args.keychain_account,
                    keychain_password(args.keychain_account, args.keychain_service),
                    include_settings=include_settings)
            return mcp(live)
        if args.command == "plan":
            value = plan(args.port, args.protocol, args.internal_port)
        else:
            router = Router(args.router, https=not args.http)
            if not sys.stdin.isatty():
                raise ValueError("statusはパスワードを非表示で入力できる端末から実行してください。")
            username = input("管理ユーザー名: ").strip()
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                password = getpass.getpass("管理パスワード: ")
            if not username or not password:
                raise ValueError("管理ユーザー名とパスワードを入力してください。")
            value = router.diagnostics(username, password)
        print(json.dumps(value, indent=2, ensure_ascii=False))
    except (ValueError, RuntimeError, EOFError, getpass.GetPassWarning) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    sys.exit(main())
