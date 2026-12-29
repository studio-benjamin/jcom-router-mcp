"""Explicit DOCSIS measurements from confirmed read endpoints."""
import re

from inventory import CATALOG

STAGES = ("ds", "us", "dhcp", "tod", "configuration", "registration")
STATUSES = ("Completed", "In Progress", "Not Started")
FREQUENCY_MIN = 85
FREQUENCY_MAX = 1002


def _number(value, *, integer=False, limit=10**10):
    pattern = r"[0-9]{1,20}" if integer else r"-?[0-9]{1,12}(?:\.[0-9]{1,8})?"
    if isinstance(value, str) and re.fullmatch(pattern, value):
        value = int(value) if integer else float(value)
    if integer:
        return value if type(value) is int and 0 <= value <= limit else None
    return value if type(value) in (int, float) and -limit <= value <= limit else None


def frequency_mhz(data):
    raw = data.get("initialFrequency") if isinstance(data, dict) else None
    value = _number(raw, integer=True, limit=FREQUENCY_MAX)
    return value if value is not None and value >= FREQUENCY_MIN else None


def _channel(row, downstream, errors):
    # Keep the frontend's frequency and bandwidth units as supplied, never infer units.
    row = row if isinstance(row, dict) else {}
    result = {"channel": _number(row.get("channel"), integer=True, limit=65535),
              "power_dbmv": _number(row.get("powerLevel"), limit=200)}
    for key in ("frequency", "bandwidth"):
        raw = row.get(key)
        if isinstance(raw, str) and re.fullmatch(r"[0-9]{1,11}(?:\.[0-9]{1,6})? ?(?:GHz|MHz|kHz|Hz)", raw, re.I):
            result[key] = raw
        else:
            result[key] = _number(raw)
    modulation = row.get("modulation")
    if isinstance(modulation, str) and re.fullmatch(r"(?:[0-9]{1,4}[- ]?QAM|QAM[- ]?[0-9]{1,4}|QPSK|OFDM[A]?)", modulation, re.I):
        result["modulation"] = modulation
    else:
        result["modulation"] = _number(modulation, integer=True, limit=65535)
    if downstream:
        result["snr_db"] = _number(row.get("snrLevel"), limit=200)
        for key in ("correctable", "uncorrectable"):
            result[key] = _number(errors.get(key), integer=True, limit=2**64 - 1)
    return result


def read_docsis(request):
    report = {"changes_applied": False, "unavailable": [], "procedure": {},
              "downstream": [], "upstream": [], "initial_frequency_mhz": None,
              "note": "未取得・未対応の値はnull。エラーは機器の表示件数で、発生率や障害原因は判定しません。"}

    def get(operation):
        try:
            value = request(CATALOG[operation]["path"], auth=True)
            if isinstance(value, dict):
                return value
        except RuntimeError:
            pass
        report["unavailable"].append(operation)
        return {}

    data = get("docsis_channel_get")
    for direction in ("downstream", "upstream"):
        rows = data.get(direction)
        if not isinstance(rows, list) or len(rows) > 256:
            report["unavailable"].append(direction)
            continue
        downstream = direction == "downstream"
        errors = data.get("errorCodewords")
        # The UI joins by array index. Never shift a later row onto a missing one.
        aligned = downstream and isinstance(errors, list) and len(errors) == len(rows)
        if downstream and rows and not aligned:
            report["unavailable"].append("errorCodewords")
        for index, row in enumerate(rows):
            counters = errors[index] if aligned and isinstance(errors[index], dict) and isinstance(row, dict) else {}
            report[direction].append(_channel(row, downstream, counters))
    stages = get("docsis_initial_procedure_get")
    report["procedure"] = {key: stages[key] if stages.get(key) in STATUSES else None for key in STAGES}
    if not any(report["procedure"].values()) and "docsis_initial_procedure_get" not in report["unavailable"]:
        report["unavailable"].append("docsis_initial_procedure_get")
    report["initial_frequency_mhz"] = frequency_mhz(get("frequency_get"))
    if report["initial_frequency_mhz"] is None and "frequency_get" not in report["unavailable"]:
        report["unavailable"].append("frequency_get")
    return report


def read_mta(request):
    """Expose only hook states and known startup states. Never return subscriber fields."""
    result = {"changes_applied": False, "lines": {"1": None, "2": None}, "unavailable": [],
              "note": "on_hookは受話器を置いた状態、off_hookは受話器を上げた状態です。通話成立は判定しません。"}
    line_op = "network_docsis_mta_line_get"
    try:
        rows = request(CATALOG[line_op]["path"], auth=True, allow_list=True)
    except RuntimeError:
        rows = None
    if isinstance(rows, list):
        for index in (0, 1):
            matches = [r for r in rows if isinstance(r, dict) and type(r.get("lineno")) is int
                       and r["lineno"] == index]
            if len(matches) == 1 and type(matches[0].get("hookState")) is bool:
                result["lines"][str(index + 1)] = "on_hook" if matches[0]["hookState"] else "off_hook"
    if not any(result["lines"].values()):
        result["unavailable"].append(line_op)
    startup_op = "network_docsis_mta_proceduce_get"
    try:
        stages = request(CATALOG[startup_op]["path"], auth=True)
    except RuntimeError:
        stages = None
    keys = ("dhcp", "security", "tftp", "callServer", "registration")
    result["procedure"] = {k: stages[k] if isinstance(stages, dict) and stages.get(k) in STATUSES else None
                           for k in keys}
    if not any(result["procedure"].values()):
        result["unavailable"].append(startup_op)
    return result
