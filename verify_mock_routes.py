"""Compare HTTP requests constructed by the offline CLI/MCP tests with a saved UI."""
import argparse
import json
from pathlib import Path
import re
import socket
import sys
import unittest
from unittest.mock import patch
import urllib.request

import inventory
import jcom_router
from verify_frontend import HTTP_SITE, WRAPPER, inspect_bundle, verify_http_sites


def routes(source, reads=inventory.CATALOG):
    verify_http_sites(source, reads)
    result = {}
    for wrapper in WRAPPER.finditer(source):
        key = (wrapper[3], wrapper[1])
        call = HTTP_SITE.search(source, wrapper.start())
        while True:
            path = re.escape(call[2].split('"')[1])
            for suffix in re.findall(r'\.concat\(\w+(?:,"([^"]*)")?\)', call[2]):
                path += r"[^/?&#]+" + re.escape(suffix)
            index = result.setdefault(call[1].upper(), [])
            index.append((key, re.compile(path), ".concat(" in call[2]))
            if source[call.end()] != ":":
                break
            call = HTTP_SITE.match(source, call.end() + 1)
    return result


def identify(index, method, path):
    candidates = [(key, dynamic) for key, pattern, dynamic in index.get(method, ()) if pattern.fullmatch(path)]
    matches = [key for key, dynamic in candidates if not dynamic] or [key for key, _ in candidates]
    return matches[0] if len(matches) == 1 else None


def run(index):
    observed = {"cli": set(), "mcp": set()}
    original = urllib.request.Request.__init__
    request_code = jcom_router.Router._request.__code__

    def record(req, *args, **kwargs):
        original(req, *args, **kwargs)
        frame = sys._getframe(1)
        if frame.f_code is not request_code:
            return
        while frame and frame.f_code not in (jcom_router.main.__code__, jcom_router.mcp.__code__):
            frame = frame.f_back
        if frame:
            entry = "mcp" if frame.f_code is jcom_router.mcp.__code__ else "cli"
            key = identify(index, req.get_method(), req.selector.removeprefix("/api/v1"))
            observed[entry].add(key)

    with patch.object(socket.socket, "connect", side_effect=AssertionError("offline only")), \
            patch.object(urllib.request.Request, "__init__", record):
        suite = unittest.defaultTestLoader.discover(str(Path(__file__).resolve().parent))
        result = unittest.TextTestRunner(verbosity=0).run(suite)
    if not result.wasSuccessful():
        raise SystemExit(1)
    return observed


def main():
    parser = argparse.ArgumentParser(description="保存済み管理画面JSとモックテストのHTTP要求を照合")
    parser.add_argument("bundle", type=Path)
    args = parser.parse_args()
    source = args.bundle.read_text(encoding="utf-8")
    inspect_bundle(source, inventory.FRONTEND, {})
    observed = run(routes(source))
    expected = {(r["section"], r["name"]) for r in inventory.coverage()["operations"] if r["status"] != "unverified"}
    report = {}
    for entry, keys in observed.items():
        report[entry] = {
            "matched": len(keys & expected),
            "missing": [".".join(k) for k in sorted(expected - keys)],
            "unverified": [".".join(k) for k in sorted(keys - expected - {None})],
            "unmatched": None in keys,
        }
    print(json.dumps(report, indent=2))
    if report["mcp"]["missing"] or any(row["unverified"] or row["unmatched"] for row in report.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
