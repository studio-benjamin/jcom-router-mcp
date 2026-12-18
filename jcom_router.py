"""Standalone, local diagnostic helper for the J:COM HUMAX HGJ310V4."""
import argparse
import base64
import getpass
import hashlib
import ipaddress
import json
import sys
import urllib.error
import urllib.request
import warnings

VERSION = "0.1.0"
LAN = tuple(ipaddress.ip_network(cidr) for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
READ = (
    ("about", "/gateway/about"), ("wan", "/network/wan"),
    ("port_forward", "/service/portForwarding"), ("reservation", "/service/reservedIP"),
)
JCOM = "https://cs.myjcom.jp/1627_234/articles/%E3%83%A1%E3%83%83%E3%82%B7%E3%83%A5wi-fi/%E3%83%A1%E3%83%83%E3%82%B7%E3%83%A5wi-fi%E3%82%A2%E3%83%97%E3%83%AA%E3%81%94%E5%88%A9%E7%94%A8%E3%82%AC%E3%82%A4%E3%83%89/6790bf1a63f0175c4c0eda06"
REMIO = "https://remio.net/ja/docs/port-forwarding"

def local_ip(value):
    try:
        ip = ipaddress.IPv4Address(value)
    except (ValueError, TypeError, ipaddress.AddressValueError) as exc:
        raise ValueError("RFC1918のIPv4アドレスを明示してください。") from exc
    if not any(ip in net for net in LAN):
        raise ValueError("RFC1918のIPv4アドレスを明示してください。")
    return str(ip)

def plan(port=50000):
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError("ポートは1024〜65535の整数で指定してください。")
    return {"changes_applied": False, "protocol": "UDP", "external_port": port,
            "internal_port": port, "direct_connection_port": port,
            "steps": ["J:COMメッシュWi-FiアプリでRemio Hostの端末をIP予約",
                      "同じ端末に指定のUDPポート1件だけ追加",
                      "接続元のRemioに直接接続ポートを入力",
                      "モバイル通信で再接続し、接続情報の「直接」表示を確認"],
            "cautions": ["IP予約の初回は機器が再起動する場合があります。",
                         "すでに直接接続なら変更は不要です。共有IPv4ではこの転送だけでは届きません。"],
            "sources": [JCOM, REMIO]}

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

    def diagnostics(self, username, password):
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
            return summarize(res)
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

def summarize(res):
    def rule_count(key):
        rules = res[key].get("rules")
        return len(rules) if isinstance(rules, list) else None
    wan = res["wan"].get("interfaces", [])
    classes = {ipv4_class(i["ipv4"].get("address")) for i in wan if isinstance(i, dict)
               and isinstance(i.get("ipv4"), dict) and i.get("connectivity") == "connected"}
    order = ("global", "shared", "non_global", "unavailable")
    return {"model": "HGJ310V4", "wan_ipv4": next((c for c in order if c in classes), "unavailable"),
            "port_forward_rules": rule_count("port_forward"),
            "reserved_devices": rule_count("reservation"), "changes_applied": False}

TOOL = {"name": "plan_remio_port_forward",
        "description": "Remio用UDPポート転送の手順を生成。ルーターへの接続・変更は行いません。",
        "inputSchema": {"type": "object", "additionalProperties": False,
                        "properties": {"port": {"type": "integer", "minimum": 1024,
                                               "maximum": 65535, "default": 50000}}}}

def mcp():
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
                result = {"tools": [TOOL]}
            elif method == "ping":
                result = {}
            elif method == "tools/call" and params.get("name") == TOOL["name"]:
                args = params.get("arguments", {})
                try:
                    if not isinstance(args, dict) or set(args) - {"port"}:
                        raise ValueError("portのみ指定できます。")
                    value = plan(args.get("port", 50000))
                    result = {"content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}]}
                except ValueError as exc:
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
    p.add_argument("--port", type=int, default=50000)
    d = sub.add_parser("status", help="LAN内のルーターを診断する。設定変更なし")
    d.add_argument("--router", required=True)
    d.add_argument("--http", action="store_true", help="信頼する自宅LANに限り、暗号化されないHTTPを許可")
    sub.add_parser("mcp", help="ローカルのstdio MCPを開始（計画専用）")
    args = cli.parse_args()
    try:
        if args.command == "mcp":
            return mcp()
        if args.command == "plan":
            value = plan(args.port)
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
