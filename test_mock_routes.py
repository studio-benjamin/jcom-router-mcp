"""Exercise every fixed read through both public entry points without LAN access."""
import json

from inventory import CATALOG
from test_existing_change import MockRouterCase, MCP, ROUTER, call
from verify_mock_routes import identify, routes


class Tests(MockRouterCase):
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
