"""Offline CLI/MCP parity for summary and inventory queries."""
import json

from jcom_router import EXTRA
from test_existing_change import MockRouterCase, MCP, ROUTER, IP, U, call


class InventoryTests(MockRouterCase):
    def setUp(self):
        super().setUp()
        for _, path in EXTRA:
            self.data.setdefault(path, {"active": True, "rules": ["private-label"]})
        self.data[U + "/portmapping"] = [dict(ipAddress=IP, active=True, protocol="TCP",
                                              externalPort=51000, internalPort=51001)]

    def compare(self, command, tool):
        code, cli = self.launch([command, *ROUTER])
        self.assertEqual(code, 0)
        reply, = self.launch(MCP, call(tool, {}))
        self.assertEqual(cli, json.loads(reply["content"][0]["text"]))
        self.assertNotIn(IP, str(cli))
        self.assertFalse(self.writes)
        return cli

    def test_summary_commands(self):
        settings = self.compare("settings", "get_router_settings")
        self.assertEqual(settings["ip_reservation"]["rules_count"], 1)
        self.assertNotIn(("GET", U), self.calls)
        self.data["/wifi"]["private-label"] = ["secret"]
        self.data["/security/firewall"] = {"active": True, "success": False}
        report = self.compare("capabilities", "get_router_capabilities")
        self.assertEqual(report["wifi"]["list_counts"], {"rules": 1})
        self.assertFalse(report["upnp"]["active"])
        self.assertEqual(report["firewall"], {"available": False})

    def test_generic_panel_masks_dynamic_keys_at_every_depth(self):
        self.data[U] = {"active": True, "private-label": True, "profiles": [
            {"private-label": {"active": True}, "mode": "enabled", "password": "private-label"}]}
        code, cli = self.launch(["get", "upnp_get", *ROUTER])
        reply, = self.launch(MCP, call("read_router_configuration", {"operation": "upnp_get"}))
        self.assertEqual(code, 0)
        self.assertEqual(cli, json.loads(reply["content"][0]["text"]))
        self.assertEqual(cli["settings"], {"active": True, "omitted_field_count": 1,
            "profiles": {"count": 1, "sample_shape": {"mode": "enabled", "omitted_field_count": 1}}})
        self.assertFalse(self.writes)

    def test_generic_panel_rejects_mixed_status(self):
        for marker in (dict(errorCode=1), dict(failure=True), dict(errors=["private-label"]), dict(success=False)):
            self.data[U] = dict(marker, active=True)
            _, cli = self.launch(["get", "upnp_get", *ROUTER])
            self.assertEqual(cli["settings"], {"format_unavailable": True})
        self.assertFalse(self.writes)

    def test_upnp_global_state(self):
        for active in (False, True):
            self.data[U] = {"active": active}
            report = self.compare("audit", "audit_router_inventory")
            self.assertIs(report["upnp_enabled"], active)
            self.assertIs(report["devices"][0]["port_rules"][0]["enabled"], active)
            self.assertEqual(report["totals"]["enabled_upnp_rules"], int(active))

    def test_upnp_unknown(self):
        for data in ({"active": 1}, {"active": True, "success": False}, {"errorCode": 3, "active": True}):
            self.data[U] = data
            report = self.compare("audit", "audit_router_inventory")
            self.assertIn("upnp_get", report["unavailable_tables"])
            self.assertIsNone(report["upnp_enabled"])
            self.assertIsNone(report["devices"][0]["port_rules"][0]["enabled"])
            self.assertIsNone(report["totals"]["enabled_upnp_rules"])

    def test_mapping_unavailable(self):
        self.data[U + "/portmapping"] = {}
        report = self.compare("audit", "audit_router_inventory")
        self.assertIn("upnp", report["unavailable_tables"])
        self.assertIsNone(report["totals"]["enabled_upnp_rules"])

    def test_options_before_login(self):
        for n in (0, 101):
            self.assertNotEqual(self.launch(["audit", *ROUTER, "--max-devices", str(n)])[0], 0)
        for args in ({"max_devices": True}, {"include_local_details": 1}, {"upnp_active": True}):
            reply, = self.launch(MCP, call("audit_router_inventory", args))
            self.assertTrue(reply["isError"])
        self.assertFalse(self.calls)

    def test_details_opt_in(self):
        self.data["/gateway/devices"] = [dict(self.data["/gateway/devices"][0], name="example")]
        code, data = self.launch(["audit", *ROUTER, "--include-local-details", "--max-devices", "1"])
        self.assertEqual(code, 0)
        self.assertEqual(data["devices"][0]["lan_ipv4"], IP)
        self.assertEqual(data["devices"][0]["label"], "example")
        self.assertFalse(self.writes)
