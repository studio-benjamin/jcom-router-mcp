"""HGJ310V4 device information. Return only derived readings, never raw status data."""
import re

PATHS = {"cpu_usage": "/gateway/statuses/cpuUsage", "memory_usage": "/gateway/statuses/memoryUsage"}


def uptime_seconds(about):
    value = about.get("operationTime") if isinstance(about, dict) else None
    if type(value) is int and 0 <= value < 10**13:
        return value // 1000
    if not isinstance(value, str):
        return None
    if re.fullmatch(r"[0-9]{1,13}", value):
        return int(value) // 1000
    match = re.fullmatch(r"([0-9]{1,6}) *days *,? *([01]?[0-9]|2[0-3]):([0-5][0-9]):([0-5][0-9])", value)
    if match:
        days, hours, minutes, seconds = map(int, match.groups())
        return ((days * 24 + hours) * 60 + minutes) * 60 + seconds
    return None


def _percent(operation, data):
    if operation == "cpu_usage":
        if isinstance(data, list) and data and isinstance(data[0], dict):
            percent = data[0].get("percentage")
            if type(percent) in (int, float) and 0 <= percent <= 100:
                return round(percent, 2)
    elif isinstance(data, dict):
        free, total = data.get("free"), data.get("total")
        if (type(free) in (int, float) and type(total) in (int, float)
                and 0 <= free <= total < float("inf") and total > 0):
            return round(100 * (1 - free / total), 2)
    raise ValueError("使用率を計算できません。")


def populate(request, firmware, panels, unavailable):
    for operation, path in PATHS.items():
        if firmware != "2.1.5":
            unavailable.append(operation)
            continue
        try:
            data = request(path, auth=True, allow_list=operation == "cpu_usage")
            panels[operation] = {"used_percent": _percent(operation, data)}
        except (ValueError, RuntimeError):
            unavailable.append(operation)
