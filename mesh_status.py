"""Redacted mesh station associations from the HGJ310V4 home screen."""
from collections import Counter
import re

from change_contract import _mac

READ = "mesh_devices_list"
INTERFACES = {"lan": "wired", "eth": "wired", "Wired": "wired",
              "2g": "2.4g", "2.4g": "2.4g", "5g": "5g"}


def _valid(row):
    return (isinstance(row, dict) and row.get("success", True) is True
            and not {"error", "errors", "errorCode", "failure"}.intersection(row))


def _key(value):
    key = _mac(value)
    if not key or key == "00:00:00:00:00:00" or int(key[:2], 16) & 1:
        return None
    return key


def _number(value, low, high):
    if isinstance(value, str) and re.fullmatch(r"-?[0-9]{1,5}", value):
        value = int(value)
    return value if type(value) is int and low <= value <= high else None


def _link(row):
    raw = row.get("interface")
    interface = INTERFACES.get(raw) if isinstance(raw, str) else None
    result = {"interface": interface}
    if interface in ("2.4g", "5g"):
        rssi = _number(row.get("rssi"), -100, 0)
        result["rssi"] = rssi
        result["signal"] = (None if rssi is None else "very_good" if rssi >= -55
                            else "good" if rssi >= -75 else "weak")
        result["link_mbps"] = _number(row.get("linkrate"), 1, 65535)
    return result


def describe(data, target=None):
    if not _valid(data):
        return {"format_unavailable": True}
    agents, stations = data.get("slave"), data.get("station")
    if any(not isinstance(rows, list) or not all(map(_valid, rows)) for rows in (agents, stations)):
        return {"format_unavailable": True}
    parents = [_key(data.get("almac"))] + [_key(agent.get("almac")) for agent in agents]
    counts = Counter(parents)
    index = {key: i for i, key in enumerate(parents) if key and counts[key] == 1}
    nodes = [{"node": 0, "role": "router", "stations": []}]
    nodes.extend(dict(node=i, role="agent", stations=[], **_link(agent))
                 for i, agent in enumerate(agents, 1))
    ids = Counter(_key(row.get("macAddress")) for row in stations)
    unknown = 0
    for row in stations:
        key = _key(row.get("macAddress"))
        parent = index.get(_key(row.get("palmac")))
        if parent is None or not key or ids[key] != 1:
            unknown += 1
            continue
        link = _link(row)
        if key == target:
            link["selected"] = True
        nodes[parent]["stations"].append(link)
    return {"nodes": nodes, "station_rows": len(stations), "unresolved_rows": unknown}
