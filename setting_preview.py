"""Whitelisted settings with known UI fields. No mutating requests."""
import re

from change_contract import FIRMWARE
from inventory import CATALOG

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
READS = {"reboot_schedule": "reboot_schedule_get", "upnp": "upnp_get"}


def valid_time(value):
    return isinstance(value, str) and re.fullmatch(r"(?:[01][0-9]|2[0-3]):00", value) is not None


def preview_setting(request, change, firmware, *, capture=None):
    if firmware != FIRMWARE:
        raise RuntimeError("対象はファームウェア2.1.5のみです。")
    kind = change.get("kind")
    scheduled = kind == "reboot_schedule"
    fields = {"kind", "active"} | ({"day", "start_time"} if scheduled else set())
    if not isinstance(kind, str) or kind not in READS or set(change) != fields or type(change["active"]) is not bool:
        raise ValueError("対象設定と有効状態、再起動予定の場合は曜日と時刻を指定してください。")
    if scheduled and (change["day"] not in DAYS or not valid_time(change["start_time"])):
        raise ValueError("曜日と毎正時の時刻を指定してください。")
    data = request(CATALOG[READS[kind]]["path"], auth=True)
    if not isinstance(data, dict) or type(data.get("active")) is not bool:
        raise RuntimeError("有効状態を取得できません。")
    if capture is not None:
        capture.update(data)
    before = {"active": data["active"]}
    if scheduled:
        days = data.get("day")
        if not isinstance(days, list) or len(days) != 1 or days[0] not in DAYS or not valid_time(data.get("startTime")):
            raise RuntimeError("現在の再起動予定を単一の曜日・時刻として確認できません。")
        before.update(day=days[0], start_time=data["startTime"])
    after = {key: change[key] for key in before}
    return {"kind": kind, "before": before, "after_proposed": after,
            "status": "already_configured" if before == after else "preview_only",
            "changes_applied": False, "write_attempted": False, "can_apply": False,
            "warnings": ["予定の再起動中は通信が切断されます。" if scheduled else
                         "UPnPの変更はLAN端末による自動ポート転送に影響します。"]}
