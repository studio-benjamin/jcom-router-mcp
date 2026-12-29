import json
from unittest.mock import Mock

from device_rules import OPERATIONS
from inventory import coverage, read_panel
from jcom_router import SETTING_PREVIEW
from test_change_contract import DEV, IP, MAC
from test_existing_change import MockRouterCase, ENABLE, MCP, ROUTER, approval, call

WOL = "/service/wol"
FILTER = "/service/macFiltering"
PASS = "/service/macPassthrough"
DEVICES = "/gateway/devices"
OLD = "02:00:00:00:00:03"
BASE = {"id": 3, "name": "private-label", "deviceId": None, "macAddress": OLD}
BLOCK = dict(BASE, active=True)
BYPASS = {"id": 3, "deviceId": "private-label", "macAddress": OLD, "active": True}


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[WOL] = {"rules": [BASE], "maxRules": 8}
        self.data[FILTER] = {"rules": [BLOCK], "filterMode": "blacklist", "maxRules": 8}
        self.data[PASS] = {"rules": [BYPASS], "maxRules": 8}

    def perform(self, kind, **args):
        return self.launch(MCP + [ENABLE], call("preview_router_setting", dict(kind=kind, **args)), approval())

    def test_registered_contracts(self):
        statuses = {r["name"]: r["status"] for r in coverage("service")["operations"]}
        schema = SETTING_PREVIEW["inputSchema"]
        for kind, (_, api, fields) in OPERATIONS.items():
            self.assertIn(kind, schema["properties"]["kind"]["enum"])
            self.assertTrue(statuses[api].startswith("experimental_"))
            branch, = [x for x in schema["oneOf"] if x["properties"]["kind"].get("const") == kind]
            self.assertEqual(set(branch["required"]), set(fields))

    def test_read_hidden(self):
        for operation, path in (("wol_list", WOL), ("macfiltering_list", FILTER), ("mac_passthrough_get", PASS)):
            info = read_panel(Mock(return_value=self.data[path]), operation)
            self.assertEqual(info["settings"]["entries"][0]["rule_id"], 3)
            self.assertNotIn(OLD, json.dumps(info))
            self.assertNotIn("private-label", json.dumps(info))

    def test_add_rows(self):
        for kind, path, body in (
            ("add_wol", WOL, {"deviceId": None, "macAddress": MAC, "name": DEV["name"]}),
            ("add_mac_filter", FILTER, {"active": True, "deviceId": None, "macAddress": MAC, "name": DEV["name"]}),
            ("add_mac_passthrough", PASS, {"active": True, "deviceId": DEV["name"], "macAddress": MAC}),
        ):
            with self.subTest(kind=kind):
                self.writes.clear()
                self.after[path] = dict(self.data[path], rules=[dict(body, id=7), *self.data[path]["rules"]])
                extra = {"filter_mode": "blacklist"} if path == FILTER else {}
                _, reply = self.perform(kind, lan_ipv4=IP, **extra)
                self.assertTrue(json.loads(reply["content"][0]["text"])["changes_applied"])
                self.assertEqual(self.writes, [("POST", path, body)])
                self.assertEqual(self.calls[-2], ("GET", path))

    def test_delete_rows(self):
        for kind, path in (("delete_wol", WOL), ("delete_mac_filter", FILTER), ("delete_mac_passthrough", PASS)):
            with self.subTest(kind=kind):
                self.writes.clear()
                self.after[path] = dict(self.data[path], rules=[])
                extra = {"filter_mode": "blacklist"} if path == FILTER else {}
                _, reply = self.perform(kind, rule_id=3, **extra)
                self.assertTrue(json.loads(reply["content"][0]["text"])["changes_applied"])
                self.assertEqual(self.writes, [("DELETE", path + "/3", {})])

    def test_change_filter(self):
        row = dict(BLOCK, active=False)
        self.after[FILTER] = dict(self.data[FILTER], rules=[row])
        _, reply = self.perform("set_mac_filter", rule_id=3, active=False, filter_mode="blacklist")
        self.assertTrue(json.loads(reply["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("PUT", FILTER + "/3", {k: v for k, v in row.items() if k != "id"})])

    def test_replace_passthrough(self):
        row = dict(BYPASS, deviceId=DEV["name"], macAddress=MAC)
        self.after[PASS] = dict(self.data[PASS], rules=[row])
        _, reply = self.perform("replace_mac_passthrough", rule_id=3, lan_ipv4=IP)
        self.assertTrue(json.loads(reply["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("PUT", PASS + "/3", row)])

    def test_filter_wrong_mode_and_stale(self):
        first, _ = self.perform("delete_mac_filter", rule_id=3, filter_mode="whitelist")
        self.assertTrue(first["isError"])
        self.stale[FILTER] = dict(self.data[FILTER], filterMode="whitelist")
        _, last = self.perform("delete_mac_filter", rule_id=3, filter_mode="blacklist")
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_duplicate_bad_id_and_capacity(self):
        for table in (dict(rules=[BASE, dict(BASE, id=5)], maxRules=8), dict(rules=[BASE], maxRules=1),
                      dict(rules=[dict(BASE, id=True)], maxRules=8), dict(rules=[], maxRules=False),
                      dict(rules=[dict(BASE, macAddress=MAC)], maxRules=8)):
            self.data[WOL] = table
            first, _ = self.perform("add_wol", lan_ipv4=IP)
            self.assertTrue(first["isError"])
        self.assertFalse(self.writes)

    def test_wake_invalid_destination(self):
        for address in ("00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff", "01:00:5e:00:00:01"):
            self.data[WOL]["rules"] = [dict(BASE, macAddress=address)]
            self.data[DEVICES] = [dict(DEV, macAddress=address, connected=False)]
            first, _ = self.perform("wake_device", rule_id=3)
            self.assertTrue(first["isError"])
        self.assertFalse(self.writes)

    def test_wake_connection_changed_during_approval(self):
        self.data[DEVICES] = [dict(DEV, macAddress=OLD, connected=False)]
        self.stale[DEVICES] = [dict(DEV, macAddress=OLD, connected=True)]
        first, last = self.perform("wake_device", rule_id=3)
        self.assertIn("preview_id", first["content"][0]["text"])
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_wake_offline_only(self):
        for devices in ([], [dict(DEV, macAddress=OLD)], [dict(DEV, macAddress=OLD, connected=0)]):
            self.data[DEVICES] = devices
            first, _ = self.perform("wake_device", rule_id=3)
            self.assertTrue(first["isError"])
        self.assertFalse(self.writes)

    def test_wake_no_success_claim(self):
        self.data[DEVICES] = [dict(DEV, macAddress=OLD, connected=False)]
        self.after[DEVICES] = [dict(DEV, macAddress=OLD, connected=True)]
        _, reply = self.perform("wake_device", rule_id=3)
        result = json.loads(reply["content"][0]["text"])
        self.assertEqual(result["status"], "wake_response_received")
        self.assertTrue(result["connected_after_request"])
        self.assertFalse(result["wake_verified"])
        self.assertIsNone(result["changes_applied"])
        self.assertEqual(self.writes, [("POST", WOL + "/wakeon", {"id": 3, "macAddress": OLD, "deviceId": None})])
        self.assertEqual(self.calls[-2], ("GET", DEVICES))

    def test_wake_cli_no_retry(self):
        self.data[DEVICES] = [dict(DEV, macAddress=OLD, connected=False)]
        args = ["apply-setting", "wake_device", *ROUTER, "--rule-id", "3"]
        self.assertFalse(self.launch(args)[1]["write_attempted"])
        self.assertFalse(self.writes)
        self.fail_write = True
        self.after[DEVICES] = None
        code, result = self.launch(args + [ENABLE, "--confirm"])
        self.assertEqual((code, result["status"]), (1, "write_outcome_uncertain"))
        self.assertIsNone(result["connected_after_request"])
        self.assertEqual(len(self.writes), 1)
