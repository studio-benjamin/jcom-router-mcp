"""Exercise every fixed read through both public entry points without LAN access."""
import json

from inventory import CATALOG
from test_existing_change import MockRouterCase, MCP, ROUTER, call
from verify_mock_routes import body_matches, identify, match_route, routes


class Tests(MockRouterCase):
    def test_catalog_parity_without_login(self):
        for args, params in (([], {}), (["--category", "system"], {"category": "system"})):
            code, cli = self.launch(["catalog", *args])
            reply, = self.launch(["mcp"], call("list_router_operations", params))
            self.assertEqual(code, 0)
            self.assertEqual(cli, json.loads(reply["content"][0]["text"]))
            self.assertTrue(cli["operations"])
            if params:
                self.assertEqual({row["category"] for row in cli["operations"]}, {"system"})
        self.assertFalse(self.calls)

    def test_status_parity_and_redaction(self):
        wan = {"ipv4": {"address": "100.64.0.2"}, "connectivity": "connected"}
        for payload, expected in (({"interfaces": [wan]}, "shared"),
                                  ({"interfaces": None}, "unavailable"),
                                  ({"interfaces": [wan], "success": False}, "unavailable")):
            self.data["/network/wan"] = payload
            code, cli = self.launch(["status", *ROUTER])
            reply, = self.launch(MCP, call("get_router_status", {}))
            self.assertEqual(code, 0)
            self.assertEqual(cli, json.loads(reply["content"][0]["text"]))
            self.assertEqual(cli["wan_ipv4"], expected)
            self.assertNotIn("100.64.0.2", str(cli))
            self.assertFalse(cli["changes_applied"])
        self.assertFalse(self.writes)

    def test_fixed_get_parity(self):
        for operation, spec in CATALOG.items():
            with self.subTest(operation=operation):
                path = spec["path"]
                self.data.setdefault(path, {"password": "private-label"})
                self.calls.clear()
                code, cli = self.launch(["get", operation, *ROUTER])
                self.assertEqual(code, 0)
                reply, = self.launch(MCP, call("read_router_configuration", {"operation": operation}))
                self.assertEqual(cli, json.loads(reply["content"][0]["text"]))
                self.assertEqual(cli["operation"], operation)
                self.assertFalse(cli["changes_applied"])
                self.assertEqual(self.calls.count(("GET", path)), 2)
                self.assertFalse(self.writes)

    def test_literal_route_wins_and_unknown_is_not_a_match(self):
        source = ('restart:function(e){return Object(G["a"])("post","/wifi/".concat(e,"/restart"),{})},'
                  'restartAll:function(){return Object(G["a"])("post","/wifi/all/restart",{})}')
        index = routes(source, {})
        self.assertEqual(identify(index, "POST", "/wifi/all/restart"), ("wifi", "restartAll"))
        self.assertEqual(identify(index, "POST", "/wifi/1/restart"), ("wifi", "restart"))
        self.assertIsNone(identify(index, "GET", "/wifi/1/restart"))
        self.assertIsNone(identify(index, "POST", "/wifi/1/2/restart"))

    def test_body_contract_follows_selected_route(self):
        source = ('read:function(e){return Object(G["a"])("get","/wifi/list",{},e)},'
                  'update:function(e,t){return Object(G["a"])("post","/wifi/".concat(e),t)},'
                  'reset:function(e){return Object(G["a"])("post","/wifi/reset",{},e)}')
        index = routes(source, {})
        self.assertEqual(match_route(index, "GET", "/wifi/list"), (("wifi", "read"), "absent"))
        self.assertEqual(match_route(index, "POST", "/wifi/reset"), (("wifi", "reset"), "empty_object"))
        self.assertEqual(match_route(index, "POST", "/wifi/1"), (("wifi", "update"), None))
        self.assertTrue(body_matches("absent", None))
        self.assertTrue(body_matches("empty_object", b"{}"))
        self.assertFalse(body_matches("absent", b"{}"))
        for payload in (None, b"", b"[]", b'{"active":true}'):
            self.assertFalse(body_matches("empty_object", payload))
