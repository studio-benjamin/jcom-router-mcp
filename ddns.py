"""DDNS profile setup and updates. Never accept credentials from CLI or MCP."""
import os
import re

from state_snapshot import snapshot

READ = "ddns_get"
KIND = "set_ddns_active"
HOSTNAME = "set_ddns_hostname"
TOKEN = "replace_ddns_token"
CREDENTIALS = "replace_ddns_credentials"
SWITCH = "switch_ddns_provider"
INITIAL = "setup_ddns"
KEYCHAIN_ACCOUNTS = {INITIAL: "setup", SWITCH: "switch", CREDENTIALS: "replacement"}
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


def _form(data):
    describe(data)
    profile, providers = data.get("configuration"), data.get("supportingProvider")
    if (set(data) - {"active", "configuration", "supportingProvider", "result"}
            or not isinstance(profile, dict) or set(profile) != FIELDS or not isinstance(providers, list)):
        raise ValueError("DDNS設定を維持できる形式ではありません。")
    return {k: data[k] for k in ("active", "configuration", "supportingProvider")}


def _state(data):
    state = _form(data)
    profile, providers = state["configuration"], state["supportingProvider"]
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
    return state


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


def _hostname(provider):
    value = os.environ.get("JCOM_DDNS_HOSTNAME", "")
    labels = value.split(".")
    if (not 1 <= len(value) <= 32 or not re.search("[A-Za-z]", value)
            or any(not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?", label)
                   for label in labels)
            or (provider in (2, 3) and len(labels) != 1)):
        raise ValueError("JCOM_DDNS_HOSTNAME にサービスに対応するホスト名を設定してください。")
    return value


def preview_hostname(request, path, capture):
    data = request(path, auth=True)
    state = _state(data)
    if not state["active"]:
        raise ValueError("有効な既存DDNS設定だけが対象です。")
    profile = state["configuration"]
    name = _hostname(profile["currentProvider"])
    changed = name.casefold() != profile["hostname"].casefold()
    proposed = dict(profile, hostname=name)
    return _preview_profile(HOSTNAME, data, state, path, capture, proposed, {"hostname_changed": changed},
                            ["登録済みの外部DDNSサービスにIPアドレスが通知され、旧ホスト名での接続が切れる場合があります。",
                             "登録先と新しい名前をローカルで確認してください。既存の認証項目もルーターに送信します。"])


def preview_token(request, path, capture):
    data = request(path, auth=True)
    state = _state(data)
    profile = state["configuration"]
    if (not state["active"] or profile["currentProvider"] != 2
            or any(profile[k] not in ("", None) for k in ("username", "password"))):
        raise ValueError("トークン専用の有効な既存DDNS設定だけが対象です。")
    provider = state["supportingProvider"][2]
    domains = provider.get("domainName")
    host = profile["hostname"]
    target = os.environ.get("JCOM_DDNS_TARGET", "")
    if ("error" in provider or provider.get("errors") or provider.get("success", True) is not True
            or not isinstance(domains, list) or not domains or not isinstance(domains[0], str)
            or not 1 <= len(host) <= 32 or "." in host or not 1 <= len(target) <= 253
            or not domains[0].isascii() or not host.isascii()
            or any(not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
                   for label in target.split("."))
            or target.lower() != (host + "." + domains[0]).lower()):
        raise ValueError("JCOM_DDNS_TARGET と登録済みの完全なホスト名を照合できません。")
    token = os.environ.get("JCOM_DDNS_NEW_TOKEN", "")
    if any(not _present(v) or not re.fullmatch(r"[A-Za-z0-9_-]{1,36}", v)
           for v in (token, profile["token"])):
        raise ValueError("既存または新しいDDNSトークンの形式を確認できません。")
    return _preview_profile(TOKEN, data, state, path, capture, dict(profile, token=token),
                            {"token_changed": token != profile["token"]},
                            ["登録先にIPアドレスが通知される場合があります。認証に失敗するとDNS更新が停止します。",
                             "登録先と新しいトークンはローカルで確認してください。"])


def preview_credentials(request, path, capture, lookup):
    """Only existing password providers. Never reuse a password for a different account."""
    state_data = request(path, auth=True)
    state = _state(state_data)
    profile = state["configuration"]
    index = profile["currentProvider"]
    provider = state["supportingProvider"][index]
    target = os.environ.get("JCOM_DDNS_TARGET", "")
    current = os.environ.get("JCOM_DDNS_CURRENT_USER", "")
    name = os.environ.get("JCOM_DDNS_NEW_USER", current)
    if (not state["active"] or index not in (0, 1) or profile["token"] not in ("", None)
            or os.environ.get("JCOM_DDNS_PROVIDER") != str(index)
            or "error" in provider or provider.get("errors") or provider.get("success", True) is not True
            or not 1 <= len(target) <= 32 or "." not in target or not profile["hostname"].isascii()
            or any(not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?", label)
                   for label in target.split("."))
            or profile["hostname"].lower() != target.lower() or current != profile["username"]
            or any(not _present(v) or not re.fullmatch(r"[A-Za-z0-9_.@+-]{1,32}", v)
                   for v in (name, current)) or not callable(lookup)):
        raise ValueError("有効なDDNSのサービス番号、登録先、利用者名を照合できません。")
    password = lookup(index)
    if (not _present(password) or not re.fullmatch(r"[!-~]{12,32}", password)
            or password in (current, name) or len(profile["password"]) > 32):
        raise ValueError("DDNS専用パスワードの形式を確認してください。")
    changed = password != profile["password"]
    if name != current and not changed:
        raise ValueError("別の利用者に既存パスワードを引き継ぐことはできません。")
    return _preview_profile(CREDENTIALS, state_data, state, path, capture,
                            dict(profile, username=name, password=password),
                            {"username_changed": name != current, "password_changed": changed},
                            ["登録先にIPアドレスが通知される場合があります。認証に失敗するとDNS更新が停止します。",
                             "サービス側の認証情報は変更しません。ルーターの登録内容だけを更新します。"])


def _provider_host(provider, index, target):
    if (not isinstance(provider, dict) or "error" in provider or provider.get("errors")
            or provider.get("success", True) is not True or not _present(provider.get("name"))
            or not 1 <= len(target) <= 253 or "." not in target
            or any(not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", part)
                   for part in target.split("."))):
        raise ValueError("DDNSのサービスと完全なホスト名を確認してください。")
    host = target
    if index in (2, 3):
        domains = provider.get("domainName")
        host, _, suffix = target.partition(".")
        if (not isinstance(domains, list) or not domains or not isinstance(domains[0], str)
                or not domains[0].isascii() or suffix.lower() != domains[0].lower()):
            raise ValueError("DDNSサービスのドメインが一致しません。")
    if len(host) > 32 or not re.search("[A-Za-z]", host):
        raise ValueError("DDNSホスト名の形式を確認してください。")
    return host


def _new_profile(state, index, lookup):
    profile, providers = state["configuration"], state["supportingProvider"]
    host = _provider_host(providers[index], index, os.environ.get("JCOM_DDNS_NEW_TARGET", ""))
    name = os.environ.get("JCOM_DDNS_NEW_PROVIDER_NAME")
    if (providers[index]["name"] != name
            or sum(isinstance(row, dict) and row.get("name") == name for row in providers) != 1):
        raise ValueError("指定したサービス名を照合できません。")

    # The provider selector resets every field. Do not clone old credentials.
    proposed = dict(currentProvider=index, hostname=host, username="", password="", token=None)
    if index in (0, 1):
        user = os.environ.get("JCOM_DDNS_NEW_USER")
        if not _present(user) or not re.fullmatch(r"[A-Za-z0-9_.@+-]{1,32}", user):
            raise ValueError("登録先のDDNS利用者名を確認してください。")
        proposed["username"] = user
    if index != 3:
        secret = lookup(index) if callable(lookup) else None
        pattern = r"[A-Za-z0-9_-]{1,36}" if index == 2 else r"[!-~]{12,32}"
        if (not _present(secret) or not re.fullmatch(pattern, secret)
                or secret in (profile["password"], profile["token"], proposed["username"])):
            raise ValueError("登録先専用の新しい認証情報を確認してください。")
        proposed["token" if index == 2 else "password"] = secret
    return proposed


def preview_initial(request, path, capture, lookup):
    data = request(path, auth=True)
    state = _form(data)
    profile = state["configuration"]
    # The frontend defaults a negative provider to 3. Never infer a destination.
    destination = os.environ.get("JCOM_DDNS_NEW_PROVIDER")
    if (state["active"] or type(profile["currentProvider"]) is not int or profile["currentProvider"] >= 0
            or any(profile[k] not in (None, "") for k in FIELDS - {"currentProvider"})
            or destination not in ("0", "1", "2", "3") or int(destination) >= len(state["supportingProvider"])):
        raise ValueError("無効で登録内容が空のDDNS設定と登録先の番号を確認してください。")
    proposed = _new_profile(state, int(destination), lookup)
    result = _preview_profile(INITIAL, data, state, path, capture, proposed,
                              {"initial_setup": True},
                              ["DDNSを有効にし、登録先へIPアドレスが通知される場合があります。",
                               "事業者側のアカウント作成やDNS更新の成功は確認できません。"])
    result["after_proposed"]["provider_index"] = proposed["currentProvider"]
    return result


def preview_switch(request, path, capture, lookup):
    data = request(path, auth=True)
    state = _state(data)
    profile, providers = state["configuration"], state["supportingProvider"]
    old = profile["currentProvider"]
    destination = os.environ.get("JCOM_DDNS_NEW_PROVIDER")
    if (not state["active"] or os.environ.get("JCOM_DDNS_PROVIDER") != str(old)
            or destination not in ("0", "1", "2", "3") or int(destination) == old
            or int(destination) >= len(providers)):
        raise ValueError("有効なDDNSの現在と切替先のサービス番号を確認してください。")
    index = int(destination)
    current = _provider_host(providers[old], old, os.environ.get("JCOM_DDNS_TARGET", ""))
    if not profile["hostname"].isascii() or current.lower() != profile["hostname"].lower():
        raise ValueError("現在のホスト名を照合できません。")
    proposed = _new_profile(state, index, lookup)
    result = _preview_profile(SWITCH, data, state, path, capture, proposed,
                              {"provider_changed": True},
                              ["旧サービスの更新は停止します。切替先にIPアドレスが通知される場合があります。",
                               "管理画面で切替先とホスト名を確認し、旧設定の復旧手段を確保してください。"])
    result["before"]["provider_index"] = old
    result["after_proposed"]["provider_index"] = index
    return result


def _preview_profile(kind, data, state, path, capture, proposed, changes, warnings):
    if capture is not None:
        capture.update(endpoint=path, method="PUT", read_path=path, original=snapshot(state),
                       expected=snapshot(dict(state, active=True, configuration=proposed)),
                       ddns_payload={"active": True, "configuration": proposed})
    return dict(kind=kind, before=describe(data), after_proposed=dict(active=True, **changes),
                status="preview_only" if any(changes.values()) else "already_configured",
                changes_applied=False, can_apply=False, write_attempted=False, write_verified_on_device=False,
                warnings=warnings)


def execute(request, plan, result, body):
    result.update(status="write_outcome_uncertain", write_attempted=True, changes_applied=None,
                  write_response_received=False, settings_match=None)
    accepted = False
    try:
        reply = request(plan.path, body, auth=True, method="PUT")
        result["write_response_received"] = True
        accepted = (isinstance(reply, dict) and "error" not in reply and not reply.get("errors")
                    and reply.get("success", True) is True)
    except RuntimeError:
        pass
    try:
        actual = request(plan.read_path, auth=True)
        result["settings_match"] = verify(actual, plan.expected)
        result["connection_status_after"] = describe(actual)["connection_status"]
    except (RuntimeError, ValueError, RecursionError):
        pass
    if accepted and result["settings_match"]:
        result.update(status="applied_readback_verified", changes_applied=True)
    else:
        result["warnings"].append("結果不明です。再送せず管理画面で確認してください。")
    result["warnings"].append("設定の照合結果は、外部サービスへの接続やDNS更新の成功を保証しません。")
    return result
