"""Explicit, local-only selectors for three frontend GETs with unknown device support."""
import os
import re

import system_settings

READS = {
    "log_get_type": ("/service/log?logName=", "JCOM_UI_LOG_NAME"),
    "legaldoc_privacy_get": ("/cpe/legaldoc/privacy/", "JCOM_UI_COUNTRY_CODE"),
    "legaldoc_terms_get": ("/cpe/legaldoc/terms/", "JCOM_UI_COUNTRY_CODE"),
}


def selector(operation, *, https):
    if not https:
        raise ValueError("ログ名・国コードを使う照会にはHTTPSが必要です。")
    _, key = READS[operation]
    value = os.environ.get(key, "")
    pattern = r"[A-Za-z][A-Za-z0-9_-]{0,31}" if operation == "log_get_type" else r"[A-Za-z]{2,3}"
    if not re.fullmatch(pattern, value):
        raise ValueError(f"管理画面で確認した値をローカルの {key} に設定してください。")
    return value


def path_for(operation, *, https):
    return READS[operation][0] + selector(operation, https=https)


def read(request, operation, firmware, *, compare_filters=False):
    if firmware != "2.1.5":
        raise ValueError("この照会は2.1.5専用です。")
    path = path_for(operation, https=True)  # Router checks transport before login.
    result = {"operation": operation, "category": "system", "status": "experimental_read",
              "device_verified": False, "changes_applied": False, "settings": {},
              "note": "指定値と応答形式は実機未検証。件数から文書の内容や同意状態は判断できません。"}
    try:
        data = request(path, auth=True, require_ok=True)
        if (not isinstance(data, dict) or not data or data.get("success", True) is not True
                or any(key in data for key in ("error", "errors", "errorCode", "failure"))):
            raise ValueError
        if operation == "log_get_type":
            if not isinstance(data.get("log"), list):
                raise ValueError
            result["settings"] = {"log_count": len(data["log"]),
                                  "severity_counts": system_settings.severity_counts(data["log"])}
            if compare_filters:
                try:
                    result["settings"]["filters"] = system_settings.summary(system_settings.settings("log_get", data))
                except ValueError:
                    result["settings"]["filters"] = None
        else:
            if not set(data).difference({"success", "status", "message", "code"}):
                raise ValueError
            result["settings"] = {"json_field_count": len(data)}
    except (RuntimeError, ValueError):
        result["unavailable"] = [operation]
    return result
