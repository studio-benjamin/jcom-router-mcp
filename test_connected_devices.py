import json

from connected_devices import RENAME
from inventory import coverage
from test_change_contract import DEV, IP
from test_existing_change import MockRouterCase, ENABLE, MCP, ROUTER, call, approval

DEVICES = "/gateway/devices"
ONE = DEVICES + "/9"
ROW = dict(DEV, type="computer", ipv6Address="2001:db8::2")
CHANGE = dict(kind=RENAME, lan_ipv4=IP, device_name="仕事用-PC")
HOME = dict(screen="HOMEPAGE", lan_ipv4=IP)


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data.update({DEVICES: [ROW], ONE: ROW, "/gateway/connectivity": {}, "/gateway/meshDevices": [],
                          "/gateway/statuses/cpuUsage": [], "/gateway/statuses/memoryUsage": {}})

    def perform(self, change=CHANGE):
        result = self.launch(MCP + [ENABLE], call("preview_router_setting", change), approval())
        self.assertNotIn(IP, str(result))
        self.assertNotIn(CHANGE["device_name"], str(result))
        return result

    def test_lookup(self):
        result, = self.launch(MCP, call("read_router_screen", HOME))
        data = json.loads(result["content"][0]["text"])
        self.assertEqual(data["panels"]["devices_getOne"], dict(connected=True, name_present=True, ipv6_present=True))
        self.assertEqual(self.calls.count(("GET", DEVICES)), 1)
        self.assertNotIn("2001:db8", str(data))
        self.assertNotIn(IP, str(data))
        self.assertFalse(self.writes)

    def test_detail_mismatch(self):
        self.data[ONE] = dict(ROW, id=7)
        data = self.launch(["screen", "HOMEPAGE", *ROUTER, "--target", IP])[1]
        self.assertIn("devices_getOne", data["unavailable"])
        self.assertNotIn("devices_getOne", data["panels"])

    def test_cli_rename(self):
        args = ["apply-setting", RENAME, *ROUTER, "--target", IP, "--device-name", CHANGE["device_name"]]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.after[DEVICES] = [dict(ROW, name=CHANGE["device_name"])]
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["changes_applied"])
        self.assertEqual(self.writes, [("PUT", ONE, dict(deviceName=CHANGE["device_name"], type="computer"))])

    def test_mcp_rename(self):
        self.after[DEVICES] = [dict(ROW, name=CHANGE["device_name"])]
        first, last = self.perform()
        self.assertEqual(json.loads(first["content"][0]["text"])["changed_fields"], ["name"])
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(len(self.writes), 1)

    def test_ambiguous(self):
        for rows in ([ROW, ROW], [dict(ROW, connected=False)], [DEV], [dict(ROW, id=True)],
                     [ROW, dict(ROW, id=12, ipAddress="192.168.1.21", macAddress="02:00:00:00:00:02", name="仕事用-pc")]):
            self.data[DEVICES] = rows
            self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_invalid(self):
        for change in (dict(CHANGE, lan_ipv4="192.168.1.1"), dict(CHANGE, device_name="bad\nname"),
                       dict(CHANGE, device_name="<test>"), dict(CHANGE, device_name="a"*33), dict(CHANGE, type=1)):
            self.assertTrue(self.perform(change)[0]["isError"])
        self.assertFalse(self.writes)

    def test_stale(self):
        self.stale[DEVICES] = [dict(ROW, macAddress="02:00:00:00:00:02")]
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_readback_drift(self):
        self.after[DEVICES] = [dict(ROW, name=CHANGE["device_name"], type="unknown")]
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)

    def test_version_and_metadata(self):
        self.data["/gateway/about"]["software"]["version"] = "other"
        self.launch(MCP, call("read_router_screen", HOME))
        self.assertNotIn(("GET", ONE), self.calls)
        self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)
        ops = {r["name"]: r["status"] for r in coverage("gateway")["operations"]}
        self.assertEqual(ops["devices_getOne"], "experimental_read")
        self.assertEqual(ops["devices_update"], "experimental_change")
