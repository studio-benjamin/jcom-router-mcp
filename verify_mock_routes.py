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

import igd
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
            # GET has no request body. Only compare writes with a literal UI object.
            literal = source.startswith(",{}", call.end(2))
            contract = "absent" if call[1] == "get" else "empty_object" if literal else None
            index.append((key, re.compile(path), ".concat(" in call[2], contract))
            if source[call.end()] != ":":
                break
            call = HTTP_SITE.match(source, call.end() + 1)
    return result


def match_route(index, method, path):
    candidates = [(key, dynamic, contract) for key, pattern, dynamic, contract
                  in index.get(method, ()) if pattern.fullmatch(path)]
    matches = [row for row in candidates if not row[1]] or candidates
    if len(matches) != 1:
        return None, None
    key, _, contract = matches[0]
    return key, contract


def identify(index, method, path):
    return match_route(index, method, path)[0]


def body_matches(contract, data):
    if contract == "absent":
        return data is None
    if contract == "empty_object":
        return data == b"{}"
    return contract is None


SOAP_WRITES = {"add": "AddPortMapping", "remove": "DeletePortMapping"}


def run(index):
    observed = {"cli": set(), "mcp": set()}
    kinds = {entry: set() for entry in observed}
    soap = {entry: set() for entry in observed}
    write_routes = {(row["section"], row["name"]) for row in inventory.coverage()["operations"]
                    if row["status"] in ("experimental_change", "experimental_create", "experimental_action")}
    checked = {entry: set() for entry in observed}
    mismatches = {entry: set() for entry in observed}
    original = urllib.request.Request.__init__
    soap_code = igd.IGD.send.__code__
    request_code = jcom_router.Router._request.__code__

    def record(req, *args, **kwargs):
        original(req, *args, **kwargs)
        frame = sys._getframe(1)
        is_soap = frame.f_code is soap_code
        if not is_soap and frame.f_code is not request_code:
            return
        kind = None
        while frame and frame.f_code not in (jcom_router.main.__code__, jcom_router.mcp.__code__):
            if is_soap and frame.f_code is jcom_router.apply_temporary.__code__:
                kind = SOAP_WRITES.get(frame.f_locals["change"]["operation"])
            elif frame.f_code is jcom_router.Router.diagnostics.__code__:
                state = frame.f_locals
                if state["approved"] is not None or state["apply_change"]:
                    change = state["setting"] or state["change"]
                    kind = change.get("kind") if isinstance(change, dict) else None
            frame = frame.f_back
        if frame:
            entry = "mcp" if frame.f_code is jcom_router.mcp.__code__ else "cli"
            if is_soap:
                if kind and req.get_method() == "POST" and req.get_header("Soapaction") in {
                        f'"{service}#{kind}"' for service in igd.SERVICES}:
                    soap[entry].add(kind)
                return
            key, contract = match_route(index, req.get_method(), req.selector.removeprefix("/api/v1"))
            observed[entry].add(key)
            if kind and key in write_routes:
                kinds[entry].add(kind)
            if contract:
                checked[entry].add(key)
                if not body_matches(contract, req.data):
                    mismatches[entry].add(key)

    with patch.object(socket.socket, "connect", side_effect=AssertionError("offline only")), \
            patch.object(urllib.request.Request, "__init__", record):
        suite = unittest.defaultTestLoader.discover(str(Path(__file__).resolve().parent))
        result = unittest.TextTestRunner(verbosity=0).run(suite)
    if not result.wasSuccessful():
        raise SystemExit(1)
    return observed, checked, mismatches, kinds, soap


def run_with_schemas(index):
    """Check successful in-process tools/call requests without recording arguments."""
    from jsonschema import Draft202012Validator

    app = jcom_router
    tools = [app.PLAN, app.CATALOG_TOOL, app.COVERAGE, app.TIME_ZONES, *app.LIVE,
             app.WRITE, app.REMOVE, app.STATIC_WRITE, app.EXISTING_WRITE, app.CANDIDATE]
    validators = {}
    for tool in tools:
        schema = tool["inputSchema"]
        Draft202012Validator.check_schema(schema)
        validators[tool["name"]] = Draft202012Validator(schema)
    seen, invalid = set(), set()

    def record_response(*args, **kwargs):
        frame = sys._getframe(1)
        if frame.f_code is app.mcp.__code__:
            state = frame.f_locals
            request = state["req"]
            result = state["response"].get("result")
            if result is not None and request.get("method") == "tools/call" and not result.get("isError"):
                params = request["params"]
                name = params["name"]
                if name in validators:
                    seen.add(name)
                    if not validators[name].is_valid(params.get("arguments", {})):
                        invalid.add(name)
        print(*args, **kwargs)

    with patch.object(app, "print", record_response, create=True):
        results = run(index)
    summary = {"observed_tools": len(seen), "missing_tools": sorted(validators.keys() - seen),
               "invalid_tools": sorted(invalid)}
    return results, summary


def main():
    parser = argparse.ArgumentParser(description="保存済み管理画面JSとモックテストのHTTP要求を照合")
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--check-schemas", action="store_true", help="成功したMCP入力を検査（開発用jsonschemaが必要）")
    args = parser.parse_args()
    source = args.bundle.read_text(encoding="utf-8")
    inspect_bundle(source, inventory.FRONTEND, {})
    index = routes(source)
    if args.check_schemas:
        results, schema_report = run_with_schemas(index)
    else:
        results = run(index)
    observed, checked, mismatches, kinds, soap = results
    expected_kinds = set(jcom_router.READS) | set(jcom_router.METHODS) | set(jcom_router.KINDS)
    expected = {(r["section"], r["name"]) for r in inventory.coverage()["operations"] if r["status"] != "unverified"}
    report = {}
    for entry, keys in observed.items():
        report[entry] = {
            "matched": len(keys & expected),
            "observed_change_kinds": len(kinds[entry] & expected_kinds),
            "missing_change_kinds": sorted(expected_kinds - kinds[entry]),
            "observed_upnp_actions": sorted(soap[entry]),
            "missing_upnp_actions": sorted(set(SOAP_WRITES.values()) - soap[entry]),
            "body_checked": len(checked[entry]),
            "body_mismatches": [".".join(k) for k in sorted(mismatches[entry])],
            "missing": [".".join(k) for k in sorted(expected - keys)],
            "unverified": [".".join(k) for k in sorted(keys - expected - {None})],
            "unmatched": None in keys,
        }
    failed = any(row["missing_change_kinds"] or row["body_mismatches"] or row["missing"]
                 or row["missing_upnp_actions"] or row["unverified"] or row["unmatched"]
                 for row in report.values())
    if args.check_schemas:
        report["schemas"] = schema_report
        failed = failed or schema_report["missing_tools"] or schema_report["invalid_tools"]
    print(json.dumps(report, indent=2))
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
