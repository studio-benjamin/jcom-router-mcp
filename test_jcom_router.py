import os
import json
import subprocess
import sys
import unittest
from unittest.mock import Mock
from jcom_router import Router, local_ip, plan, summarize

class Tests(unittest.TestCase):
    def test_plan(self):
        self.assertEqual(plan(50000)["external_port"], 50000)
        self.assertFalse(plan(1024)["changes_applied"])
        for v in (0, 65536, True, "50000"):
            with self.assertRaises(ValueError):
                plan(v)

    def test_local_only(self):
        self.assertEqual(local_ip("192.168.1.1"), "192.168.1.1")
        for x in ("127.0.0.1", "example.com", "198.51.100.5", "192.168.1.1:81"):
            with self.assertRaises(ValueError):
                local_ip(x)

    def test_diagnostic_does_not_leak_address(self):
        wan = {"interfaces": [{"ipv4": {"address": "100.64.0.2"}, "connectivity": "connected"}]}
        value = summarize({"wan": wan, "reservation": {}, "port_forward": {"rules": [{}]}})
        self.assertEqual(value["wan_ipv4"], "shared")
        self.assertEqual(value["port_forward_rules"], 1)
        self.assertNotIn("100.64.0.2", json.dumps(value))

    def test_error_markers_suppress_status_fields(self):
        wan = {"interfaces": [{"connectivity": "connected", "ipv4": {"address": "100.64.0.2", "error": 1}}]}
        value = summarize({"wan": wan, "reservation": {"active": True, "maxRules": 8, "rules": [], "success": False},
                           "port_forward": {"rules": [{"failure": True}]}}, include_settings=True)
        self.assertEqual(value["wan_ipv4"], "unavailable")
        self.assertIsNone(value["port_forward_rules"])
        self.assertIsNone(value["reserved_devices"])
        self.assertTrue(all(v is None for v in value["ip_reservation"].values()))

    def test_setting_audit_fields(self):
        value = summarize({"wan": {}, "reservation":{"active": False,"maxRules":16,"rules":[]},
                           "port_forward":{"active":True,"maxRules":32,"rules":[{"private":"example"}]}},
                          include_settings=True)
        self.assertEqual(value["port_forwarding"], {"active":True,"max_rules":32,"rules_count":1})
        self.assertFalse(value["ip_reservation"]["active"])
        self.assertNotIn("example", json.dumps(value))

    def test_read_only_router(self):
        r = Router("192.168.1.1")
        r._request = Mock(side_effect=[{"web_key": "test"}, {"accessToken":"test"},
                                       {"modelName": "HGJ310V4"}, {}, {"rules":[]}, {"rules":[]}, {}])
        self.assertEqual(r.diagnostics("user", "example")["port_forward_rules"], 0)
        self.assertIsNone(r.token)
        writes = [c.args[0] for c in r._request.call_args_list if len(c.args) > 1]
        self.assertEqual(writes, ["/gateway/users/login", "/gateway/users/logout"])

    def test_mcp_utf8_under_ascii_launcher(self):
        request = {"jsonrpc": "2.0", "method": "tools/list", "id": "一覧"}
        p = subprocess.run([sys.executable, "jcom_router.py", "mcp"],
                           input=json.dumps(request, ensure_ascii=False) + "\n",
                           encoding="utf-8", env=dict(os.environ, PYTHONIOENCODING="ascii"),
                           capture_output=True, timeout=5, check=True)
        response = json.loads(p.stdout)
        self.assertEqual(response["id"], "一覧")
        self.assertTrue(response["result"]["tools"])

    def test_mcp_handshake_and_no_change(self):
        req = [
            {"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}},
            {"jsonrpc":"2.0","method":"notifications/initialized"},
            {"jsonrpc":"2.0","id":2,"method":"tools/list"},
            {"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"plan_port_forwarding","arguments":{"port":50000,"protocol":"UDP"}}},
            {"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"plan_port_forwarding","arguments":{"port":0,"protocol":"UDP"}}},
        ]
        p = subprocess.run([sys.executable, "jcom_router.py", "mcp"],
                           input="".join(json.dumps(x)+"\n" for x in req), text=True,
                           capture_output=True, timeout=5, check=True)
        rows = [json.loads(x)["result"] for x in p.stdout.splitlines()]
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[0]["protocolVersion"], "2025-06-18")
        self.assertEqual({t["name"] for t in rows[1]["tools"]}, {"plan_port_forwarding", "list_router_operations", "get_router_coverage", "list_router_time_zones"})
        self.assertFalse(json.loads(rows[2]["content"][0]["text"])["changes_applied"])
        self.assertTrue(rows[3]["isError"])

if __name__ == "__main__":
    unittest.main()
