"""Existing DDNS profile only. Never accept credentials from CLI or MCP."""
from state_snapshot import snapshot

READ = "ddns_get"
KIND = "set_ddns_active"
STATUS = ("disconnected", "normal", "failed", "error", "duplicate_host", "unknown_host",
          "incorrect_user", "other")
FIELDS = {"currentProvider", "hostname", "password", "token", "username"}


def describe(data):
    if (not isinstance(data, dict) or type(data.get("active")) is not bool
            or data.get("error") or data.get("success", True) is not True):
        raise ValueError("DDNSの状態を確認できません。")
    result = data.get("result")
    code = result.get("returnCode") if isinstance(result, dict) else None
    return {"active": data["active"],
            "connection_status": STATUS[code] if type(code) is int and 0 <= code < len(STATUS) else None}


def _present(value):
    return (isinstance(value, str) and bool(value.strip())
            and value.strip().lower().strip("<>[]") not in {"masked", "hidden", "redacted", "null", "undefined"}
            and not any(c in value for c in "*●•＊") and set(value.strip().lower()) != {"x"})


def _state(data):
    describe(data)
    profile, providers = data.get("configuration"), data.get("supportingProvider")
    if (set(data) - {"active", "configuration", "supportingProvider", "result"}
            or not isinstance(profile, dict) or set(profile) != FIELDS or not isinstance(providers, list)):
        raise ValueError("DDNS設定を維持できる形式ではありません。")
    index = profile["currentProvider"]
    if (type(index) is not int or index not in range(4) or index >= len(providers)
            or not isinstance(providers[index], dict) or not _present(providers[index].get("name"))
            or not _present(profile["hostname"])):
        raise ValueError("登録済みのDDNSサービスとホストを確認できません。")
    required = {"username", "password"} if index in (0, 1) else {"token"} if index == 2 else set()
    for key in ("token", "username", "password"):
        value = profile[key]
        if (key in required or value not in (None, "")) and not _present(value):
            raise ValueError("DDNSの認証項目が不明またはマスクされているため中止しました。")
    # Only connection status may change independently of the configuration.
    return {k: data[k] for k in ("active", "configuration", "supportingProvider")}


def preview(request, path, change, capture):
    if set(change) != {"kind", "active"} or type(change["active"]) is not bool:
        raise ValueError("既存DDNS設定の有効・無効だけを指定してください。")
    data = request(path, auth=True)
    state = _state(data)
    active = change["active"]
    if capture is not None:
        capture.update(original=snapshot(state), expected=snapshot(dict(state, active=active)),
                       body={"active": active, "configuration": state["configuration"]})
    warning = ("有効化するとルーターが登録済みの外部DDNSサービスに接続し、IPアドレスを通知する場合があります。"
               if active else "無効化するとDDNSの更新が停止し、ホスト名で接続できなくなる場合があります。")
    return {"kind": KIND, "before": describe(data), "after_proposed": {"active": active},
            "status": "already_configured" if state["active"] == active else "preview_only",
            "changes_applied": False, "can_apply": False, "write_attempted": False,
            "write_verified_on_device": False,
            "warnings": [warning, "既存の認証項目を含む設定をルーターに再送信します。登録先を管理画面で確認してください。"]}


def verify(data, expected):
    return snapshot(_state(data)) == expected
