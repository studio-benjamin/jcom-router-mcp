import json
from unittest.mock import Mock

from gateway_usage import PATHS, populate, uptime_seconds
from inventory import coverage
from test_existing_change import MockRouterCase, MCP, ROUTER, call


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data["/gateway/about"]["operationTime"] = "2 days 01:02:03"
        self.data.update({"/gateway/connectivity": {},
                          "/network/interfaces": {"lan": [], "wan": []},
                          "/service/opensync": {"validCAs": "Installed"}, "/gateway/meshDevices": [],
                          "/gateway/statuses/cpuUsage": [{"percentage": 25.125, "name": "private-label"},
                                                         {"percentage": 75}],
                          "/gateway/statuses/memoryUsage": {"free": 1, "total": 3, "extra": "private-label"}})

    def test_home_link_usb_and_open_sync(self):
        self.data["/network/interfaces"] = {
            "lan": [dict(name="private-label", linkRate=dict(linked=v))
                    for v in ("connected", "disconnected", "connecting", "private-label")],
            "wan": [{"linkRate": {"linked": "connected", "error": True}}, None]}
        self.data["/gateway/connectivity"] = {"usb": {"devices": 2}}
        self.data["/service/opensync"] = {"validCAs": "Installed", "version": "3.4.5", "key": "private-label"}
        code, cli = self.launch(["screen", "HOMEPAGE", *ROUTER])
        reply, = self.launch(MCP, call("read_router_screen", {"screen": "HOMEPAGE"}))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(reply["content"][0]["text"]), cli)
        panels = cli["panels"]
        self.assertEqual(panels["physical_interfaces_get"], {
            "lan": ["connected", "disconnected", "connecting", None], "wan": [None, None]})
        self.assertEqual(panels["connectivity"]["usb_device_count"], 2)
        self.assertEqual(panels["open_sync_get"], dict(ca_installed=True, version="3.4.5"))
        self.assertNotIn("private-label", str(reply))
        for path in ("/network/interfaces", "/gateway/connectivity", "/service/opensync"):
            self.assertEqual(self.calls.count(("GET", path)), 2)
        self.assertFalse(self.writes)

    def test_partial_status(self):
        self.data["/network/interfaces"] = {"lan": []}
        self.data["/service/opensync"] = {"validCAs": "Installed", "success": False}
        self.data["/gateway/connectivity"] = {"usb": {"devices": True}}
        _, home = self.launch(["screen", "HOMEPAGE", *ROUTER])
        self.assertEqual(home["unavailable"], ["open_sync_get"])
        self.assertEqual(home["panels"]["physical_interfaces_get"], {"lan": [], "wan": None})
        self.assertIsNone(home["panels"]["connectivity"]["usb_device_count"])

    def test_individual_status(self):
        self.data["/service/opensync"] = {"validCAs": "Not Installed", "version": "private-label"}
        self.data["/gateway/connectivity"] = {"usb": {"devices": 0}}
        for op in ("physical_interfaces_get", "open_sync_get", "connectivity"):
            code, cli = self.launch(["get", op, *ROUTER])
            reply, = self.launch(MCP, call("read_router_configuration", {"operation": op}))
            self.assertEqual(code, 0)
            self.assertEqual(cli, json.loads(reply["content"][0]["text"]))
            self.assertNotIn("private-label", str(reply))
            if op == "open_sync_get":
                self.assertEqual(cli["settings"], dict(ca_installed=False, version=None))
            if op == "connectivity":
                self.assertEqual(cli["settings"]["usb_device_count"], 0)
        self.assertFalse(self.writes)

    def test_home_update_badge_and_hardware_revision(self):
        about = self.data["/gateway/about"]
        about["hardware"] = dict(version="1.2", serial="private-label")
        for badge in (True, False):
            self.calls.clear()
            about["software"]["isUpgradable"] = badge
            _, home = self.launch(["screen", "HOMEPAGE", *ROUTER])
            _, cli = self.launch(["get", "about", *ROUTER])
            reply, = self.launch(MCP, call("read_router_configuration", {"operation": "about"}))
            self.assertEqual(json.loads(reply["content"][0]["text"]), cli)
            self.assertEqual(home["panels"]["about"], cli["settings"])
            self.assertIs(cli["settings"]["update_badge"], badge)
            self.assertEqual(cli["settings"]["hardware_version"], "1.2")
            self.assertEqual(self.calls.count(("GET", "/gateway/about")), 3)
            self.assertFalse(self.writes)

    def test_unknown_badge_and_private_revision_are_omitted(self):
        about = self.data["/gateway/about"]
        for badge in ("false", 1, None):
            about["software"]["isUpgradable"] = badge
            about["hardware"] = dict(version="1.0-private-label")
            _, cli = self.launch(["get", "about", *ROUTER])
            self.assertNotIn("update_badge", cli["settings"])
            self.assertNotIn("hardware_version", cli["settings"])
        self.assertFalse(self.writes)

    def test_mcp(self):
        result, = self.launch(MCP, call("read_router_screen", {"screen": "HOMEPAGE"}))
        data = json.loads(result["content"][0]["text"])
        self.assertEqual(data["panels"]["uptime_seconds"], 176523)
        self.assertEqual(data["panels"]["cpu_usage"], {"used_percent": 25.12})
        self.assertEqual(data["panels"]["memory_usage"], {"used_percent": 66.67})
        self.assertFalse(data["unavailable"])
        self.assertFalse(self.writes)
        for path in ("/gateway/about", *PATHS.values()):
            self.assertEqual(self.calls.count(("GET", path)), 1)

    def test_cli_partial(self):
        self.data["/gateway/about"]["operationTime"] = "1234999"
        self.data[PATHS["cpu_usage"]] = []
        code, data = self.launch(["screen", "HOMEPAGE", *ROUTER])
        self.assertEqual(code, 0)
        self.assertEqual(data["panels"]["uptime_seconds"], 1234)
        self.assertEqual(data["unavailable"], ["cpu_usage"])
        self.assertIn("memory_usage", data["panels"])
        self.assertFalse(self.writes)

    def test_wrong_version(self):
        self.data["/gateway/about"]["software"]["version"] = "other"
        _, data = self.launch(["screen", "HOMEPAGE", *ROUTER])
        self.assertEqual(set(data["unavailable"]), set(PATHS))
        self.assertNotIn("uptime_seconds", data["panels"])
        for path in PATHS.values():
            self.assertNotIn(("GET", path), self.calls)

    def test_unavailable(self):
        for value in (None, True, -1, 101, float("nan"), "private-label", float("inf")):
            panels, failed = {}, []
            populate(Mock(side_effect=[[{"percentage": value}], {"free": value, "total": 100}]),
                     "2.1.5", panels, failed)
            self.assertEqual(failed, list(PATHS))
            self.assertFalse(panels)
        for total in (0, True, float("inf"), -1, "private-label"):
            failed = []
            populate(Mock(side_effect=[RuntimeError(), {"total": total, "free": 0}]), "2.1.5", {}, failed)
            self.assertEqual(failed, list(PATHS))

    def test_failed_status_does_not_supply_measurements(self):
        for marker in (dict(failure=True), dict(errorCode=1), dict(errors=[]), dict(success=False)):
            request = Mock(side_effect=[[dict(marker, percentage=12)], dict(marker, free=1, total=2)])
            panels, unavailable = {}, []
            populate(request, "2.1.5", panels, unavailable)
            self.assertEqual(panels, {})
            self.assertEqual(unavailable, list(PATHS))
            self.assertIsNone(uptime_seconds(dict(marker, operationTime=12345)))

    def test_uptime(self):
        for value in (False, -1, "1 days 24:00:00", "1 days 00:60:09", "private-label", None):
            self.assertIsNone(uptime_seconds({"operationTime": value}))
        self.assertEqual(uptime_seconds({"operationTime": 0}), 0)
        self.assertEqual(uptime_seconds({"operationTime": "1 days, 0:00:01"}), 86401)

    def test_inventory(self):
        ops = {row["name"]: row["status"] for row in coverage("gateway")["operations"]}
        self.assertEqual(set(coverage(screen="HOMEPAGE")["screens"]["HOMEPAGE"]["experimental_reads"]), set(PATHS) | {"devices_getOne"})
        for name in PATHS:
            self.assertEqual(ops[name], "experimental_read")
