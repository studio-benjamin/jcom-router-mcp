"""One approved connectivity check to a single operator-configured address."""
from dataclasses import dataclass, field
import ipaddress
import time

from ipv6_settings import address_state
from state_snapshot import snapshot

WAN = "/network/wan/0"
HOPS = "/service/diagnostics/routehops"
STOP = "diagnostics_stop_ping"
POLL_LIMIT = 5
ACTIONS = {STOP: "/service/diagnostics/ping/stop",
           "diagnostics_ping": "/service/diagnostics/ping",
           "diagnostics_traceroute": "/service/diagnostics/traceroute"}


SOURCES = ("global", "linklocal", "commufa")
LINK_PREFIX = ipaddress.IPv6Network("fe80::/64")


def _link_address(value):
    try:
        if isinstance(value, str) and "%" not in value:
            ip = ipaddress.IPv6Address(value)
            if ip in LINK_PREFIX and ip != LINK_PREFIX.network_address:
                return str(ip)
    except ValueError:
        pass
    raise ValueError("リンクローカルPingにはゾーン指定なしの単一のfe80::/64内の端末アドレスが必要です。")


def target(value):
    try:
        if not isinstance(value, str) or "%" in value:
            raise ValueError
        ip = ipaddress.ip_address(value)
        if (not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback
                or ip.is_link_local or getattr(ip, "ipv4_mapped", None) is not None):
            raise ValueError
        return str(ip)
    except ValueError:
        raise ValueError("管理者が診断を許可した単一のグローバルIPを --diagnostic-target に指定してください。") from None


# Limits and defaults from the HGJ310V4 2.1.5 Diagnostics input controls.
LIMITS = {
    "ping_count": (1, 256, 4, "Ping回数"),
    "ping_size": (64, 1518, 64, "Pingサイズ（バイト）"),
    "ping_interval_ms": (100, 3600000, 1000, "Ping間隔（ミリ秒）"),
    "max_ttl": (1, 30, 20, "経路診断の最大ホップ数"),
}


@dataclass(frozen=True)
class DiagnosticTarget:
    address: str = field(repr=False)
    ping_count: int
    ping_size: int
    ping_interval_ms: int
    max_ttl: int
    ping_ipv6_source: str = "global"

    def __post_init__(self):
        if self.ping_ipv6_source not in SOURCES:
            raise ValueError("IPv6送信元の指定が不正です。")
        if self.ping_ipv6_source == "global":
            target(self.address)
        else:
            _link_address(self.address)
        for name, (low, high, _, label) in LIMITS.items():
            value = getattr(self, name)
            if type(value) is not int or not low <= value <= high:
                raise ValueError(f"{label}は{low}〜{high}の整数で指定してください。")


def configured_target(address, kind=None, **overrides):
    if address is None and not overrides:
        return None
    source = overrides.pop("ping_ipv6_source", None)
    if source is not None and (source not in SOURCES or kind not in (None, "diagnostics_ping")
                               or not isinstance(address, str) or ":" not in address
                               or (source != "global" and "max_ttl" in overrides)):
        raise ValueError("送信元はIPv6 Ping専用です。リンクローカルでは経路診断を指定できません。")
    if kind is not None:
        allowed = {"diagnostics_ping": {"ping_count", "ping_size", "ping_interval_ms"},
                   "diagnostics_traceroute": {"max_ttl"}}
        if kind not in allowed or not overrides.keys() <= allowed[kind]:
            raise ValueError("診断の種類に対応する起動引数だけを指定してください。")
    if not overrides.keys() <= LIMITS.keys():
        raise ValueError("不明な診断オプションです。")
    values = {key: overrides.get(key, spec[2]) for key, spec in LIMITS.items()}
    normalized = target(address) if source in (None, "global") else _link_address(address)
    return DiagnosticTarget(normalized, **values, ping_ipv6_source=source or "global")


def _valid(data):
    return (isinstance(data, dict) and data.get("success", True) is True
            and not {"error", "errors", "failure", "errorCode"}.intersection(data))


def _protocols(state):
    # The UI's checkIPMode chooses no list when both families are off.
    options = ["ipv4"] if state["ipv4"] else []
    if state["ipv6"] or state["ipv6_passthrough"]:
        options.append("ipv6")
    elif state["ipv6_passthrough"] is None:
        return None
    return options or None


def _source(config, key):
    return address_state(config[key]) if isinstance(config, dict) and key in config else None


def _wan(request, *, display=False, source_context=None):
    data = request(WAN, auth=True)
    if not _valid(data) or type(data.get("id")) is not int or data["id"] != 0:
        raise ValueError("WANインターフェースを確認できません。")
    result = {}
    for key in ("ipv4", "ipv6"):
        config = data.get(key)
        if not isinstance(config, dict) or type(config.get("active")) is not bool:
            raise ValueError("WANのIP設定が不明です。")
        result[key] = config["active"]
    if source_context is not None:
        if not _valid(data["ipv6"]):
            raise ValueError("WANのIPv6設定を確認できません。")
        source_context.update(data["ipv6"])
    mode = data["ipv6"].get("mode")
    result["ipv6_passthrough"] = mode == "pass-through" if isinstance(mode, str) else None
    if display:
        result["protocol_options"] = _protocols(result)
        result["commufa_source_state"] = _source(data["ipv6"], "address")
    return result


def _result(data):
    if not _valid(data) or data.get("status") not in ("Complete", "Requested"):
        raise ValueError("診断の応答を確認できません。")
    messages = data.get("msg")
    return {"status": data["status"], "message_count": len(messages) if isinstance(messages, (list, dict)) else None}


def _route_result(request, route_checks):
    for attempt in range(1, route_checks + 1):
        if attempt > 1:
            time.sleep(1)
        result = _result(request(HOPS, {}, auth=True, method="POST"))
        if result["status"] == "Complete":
            break
    if route_checks > 1:
        result["checks"] = attempt
    return result


def screen(request, title, firmware, lan_path, route_checks=1):
    panels, unavailable = {}, []
    try:
        data = request(lan_path, auth=True)
        lan = data.get("ipv6") if _valid(data) else None
        address = lan.get("ipAddress") if isinstance(lan, dict) else None
        panels["lan_get"] = {"ipv6_address_present": bool(address) if isinstance(address, str) else None}
        if firmware == "2.1.5":
            panels["lan_get"].update(global_source_state=_source(lan, "ipAddress"),
                                     linklocal_source_state=_source(lan, "linkLocalAddress"))
        if not isinstance(address, str):
            unavailable.append("lan_get")
    except RuntimeError:
        unavailable.append("lan_get")
    for name, fetch in (("wan_get_one", lambda: _wan(request, display=True)),
                        ("diagnostics_routehops", lambda: _route_result(request, route_checks))):
        if firmware != "2.1.5":
            unavailable.append(name)
            continue
        try:
            panels[name] = fetch()
        except (RuntimeError, ValueError):
            unavailable.append(name)
    return {"screen": "DIAGNOSTICS", "title": title, "panels": panels, "unavailable": unavailable,
            "changes_applied": False,
            "note": "経路結果はルーターで共有され、宛先との対応は未確認です。新規の診断や停止は行いません。"}


def preview(request, change, address, capture, lan_path):
    if set(change) != {"kind"}:
        raise ValueError("診断先は起動時のみ設定できます。")
    if change["kind"] == STOP:
        state = _wan(request)
        if capture is not None:
            capture.update(endpoint=ACTIONS[STOP], original=state, body=None)
        return {"kind": STOP, "status": "preview_only", "before": dict(state, ping_running=None),
                "after_proposed": {"stop_shared_ping": True}, "changes_applied": False,
                "write_attempted": False, "can_apply": False, "write_verified_on_device": False,
                "warnings": ["ルーター共通のPing停止要求です。他の利用者の診断も停止する可能性があります。"
                             "実行中の宛先や停止の成否は確認できません。"]}
    config = address if isinstance(address, DiagnosticTarget) else configured_target(address)
    if config is None:
        raise ValueError("所有者が許可した診断先を --diagnostic-target で指定してください。")
    address = config.address
    family = "ipv6" if ":" in address else "ipv4"
    local = config.ping_ipv6_source != "global"
    if local and change["kind"] != "diagnostics_ping":
        raise ValueError("リンクローカル宛ての経路診断はできません。")
    context = {} if local else None
    state = _wan(request, source_context=context)
    if not state[family] and not (family == "ipv6" and state["ipv6_passthrough"]):
        raise ValueError("診断先に対応するWANのIP設定が無効です。")
    kind = change["kind"]
    original = state
    if local:
        if config.ping_ipv6_source == "linklocal":
            lan = request(lan_path, auth=True)
            if not _valid(lan) or not _valid(lan.get("ipv6")):
                raise ValueError("LANのIPv6設定を確認できません。")
            source_ip = _link_address(lan["ipv6"].get("linkLocalAddress"))
        else:
            source_ip = _link_address(context.get("address"))
        if source_ip == _link_address(address):
            raise ValueError("送信元と同じ診断先は指定できません。")
        original = dict(state, source=snapshot([source_ip, context.get("mode")]))
    options = ({"count": config.ping_count, "size": config.ping_size, "interval": config.ping_interval_ms,
                "ipv6SrcAddress": config.ping_ipv6_source} if kind == "diagnostics_ping" else {"maxTTL": config.max_ttl})
    if capture is not None:
        capture.update(endpoint=ACTIONS[kind], original=original, body=dict(options, target=address, ipVersion=family))
    return {"kind": kind, "status": "preview_only", "before": state,
            "after_proposed": dict(options, ipVersion=family, target="configured_target"),
            "changes_applied": False, "write_attempted": False, "can_apply": False,
            "write_verified_on_device": False, "warnings": ["起動時に指定した宛先にルーターから診断通信が発生します。"]}


def execute(request, plan, result):
    result.update(status="diagnostic_outcome_uncertain", diagnostic_attempted=True, changes_applied=False)
    try:
        data = request(plan.path, plan.body, auth=True, method="POST")
        if result["kind"] == STOP:
            if not _valid(data):
                raise ValueError("停止応答を確認できません。")
            result.update(status="ping_stop_response_received", stop_verified=False)
            return result
        result["diagnostic"] = _result(data)
        result["status"] = "diagnostic_response_received"
    except (RuntimeError, ValueError):
        result["warnings"].append("診断結果は不明です。自動再送しません。")
    return result
