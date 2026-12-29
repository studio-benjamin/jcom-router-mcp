"""Display language for the authenticated account, never a caller-supplied user ID."""
import re
from state_snapshot import snapshot

READ = "language_get"
CHANGE = "set_admin_language"
PATH = "/gateway/language"
LOCALES = {"ja": "日本語", "en": "English"}


def current(request, username):
    # The frontend concatenates the login name as one URL path component.
    if (not isinstance(username, str) or not re.fullmatch(r"[A-Za-z0-9_.@-]{1,128}", username)
            or username in (".", "..")):
        raise ValueError("このログイン名では表示言語を照会できません。")
    data = request(f"{PATH}/{username}", auth=True)
    if (not isinstance(data, dict) or set(data) - {"code", "name", "id"}
            or not isinstance(data.get("code"), str) or data["code"] not in LOCALES
            or data.get("id", username) != username
            or data.get("name", LOCALES[data["code"]]) != LOCALES[data["code"]]):
        raise ValueError("本人の表示言語を確認できません。")
    return data["code"]


def panel(request, username, firmware):
    if firmware != "2.1.5":
        raise ValueError("表示言語の照会は2.1.5専用です。")
    result = {"operation": READ, "category": "system", "status": "experimental_read",
              "device_verified": False, "changes_applied": False, "settings": {}}
    try:
        result["settings"]["language"] = current(request, username)
    except (ValueError, RuntimeError):
        result["unavailable"] = [READ]
    return result


def preview(request, change, username, capture):
    code = change.get("language")
    if set(change) != {"kind", "language"} or not isinstance(code, str) or code not in LOCALES:
        raise ValueError("表示言語はjaまたはenだけを指定してください。")
    original = current(request, username)
    if capture is not None:
        capture.update(identity=[snapshot(username)], original={"language": original},
                       expected={"language": code}, body={"name": LOCALES[code], "code": code})
    return {"kind": CHANGE, "before": {"language": original}, "after_proposed": {"language": code},
            "status": "already_configured" if original == code else "preview_only",
            "write_attempted": False, "changes_applied": False, "can_apply": False,
            "write_verified_on_device": False,
            "warnings": ["ログイン中のアカウントの管理画面表示が変わります。ブラウザの再読み込みが必要な場合があります。"]}
