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
                self.check_cli(dict(kind=kind, lan_ipv4=IP, **extra))

    def test_delete_rows(self):
        for kind, path in (("delete_wol", WOL), ("delete_mac_filter", FILTER), ("delete_mac_passthrough", PASS)):
            with self.subTest(kind=kind):
                self.writes.clear()
                self.after[path] = dict(self.data[path], rules=[])
                extra = {"filter_mode": "blacklist"} if path == FILTER else {}
                _, reply = self.perform(kind, rule_id=3, **extra)
                self.assertTrue(json.loads(reply["content"][0]["text"])["changes_applied"])
                self.assertEqual(self.writes, [("DELETE", path + "/3", {})])
                self.check_cli(dict(kind=kind, rule_id=3, **extra))

    def test_change_filter(self):
        row = dict(BLOCK, active=False)
        self.after[FILTER] = dict(self.data[FILTER], rules=[row])
        _, reply = self.perform("set_mac_filter", rule_id=3, active=False, filter_mode="blacklist")
        self.assertTrue(json.loads(reply["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("PUT", FILTER + "/3", {k: v for k, v in row.items() if k != "id"})])
        self.check_cli(dict(kind="set_mac_filter", rule_id=3, active=False, filter_mode="blacklist"))

    def test_replace_passthrough(self):
        row = dict(BYPASS, deviceId=DEV["name"], macAddress=MAC)
        self.after[PASS] = dict(self.data[PASS], rules=[row])
        _, reply = self.perform("replace_mac_passthrough", rule_id=3, lan_ipv4=IP)
        self.assertTrue(json.loads(reply["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("PUT", PASS + "/3", row)])
        self.check_cli(dict(kind="replace_mac_passthrough", rule_id=3, lan_ipv4=IP))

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

    def test_mode_change_only_sends_empty_list_and_new_mode(self):
        self.after[FILTER] = dict(self.data[FILTER], rules=[], filterMode="whitelist")
        first, last = self.perform("change_mac_filter_mode", filter_mode="blacklist",
                                   new_filter_mode="whitelist", clear_rule_count=1)
        preview = json.loads(first["content"][0]["text"])
        self.assertEqual(preview["cleared_rule_ids"], [3])
        self.assertEqual(preview["clear_rule_count"], 1)
        self.assertIn("全1件を消去", str(preview["warnings"]))
        self.assertNotIn(OLD, str(first))
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("PUT", FILTER, {"rules": [], "filterMode": "whitelist"})])

    def test_mode_requires_matching_count_and_modes(self):
        args = dict(filter_mode="blacklist", new_filter_mode="whitelist", clear_rule_count=1)
        for patch in (dict(clear_rule_count=True), dict(clear_rule_count=0), dict(clear_rule_count=2),
                      dict(filter_mode="whitelist"), dict(new_filter_mode="blacklist"), dict(new_filter_mode="other")):
            self.assertTrue(self.perform("change_mac_filter_mode", **dict(args, **patch))[0]["isError"])
        del args["clear_rule_count"]
        self.assertTrue(self.perform("change_mac_filter_mode", **args)[0]["isError"])
        self.assertFalse(self.writes)

    def test_mode_rechecks_identity_even_if_same_count(self):
        self.stale[FILTER] = dict(self.data[FILTER], rules=[dict(BLOCK, macAddress=MAC)])
        _, last = self.perform("change_mac_filter_mode", filter_mode="blacklist",
                               new_filter_mode="whitelist", clear_rule_count=1)
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_mode_cli_empty_list_and_cancel(self):
        self.data[FILTER].update(rules=[], filterMode="whitelist")
        args = ["apply-setting", "change_mac_filter_mode", *ROUTER, "--filter-mode", "whitelist",
                "--new-filter-mode", "blacklist", "--clear-rule-count", "0"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertEqual(self.launch(args + [ENABLE, "--confirm"], answer="no")[0], 1)
        self.assertFalse(self.writes)
        self.after[FILTER] = dict(self.data[FILTER], filterMode="blacklist")
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["changes_applied"])
        self.assertEqual(self.writes, [("PUT", FILTER, dict(filterMode="blacklist", rules=[]))])

    def test_passthrough_table_toggle(self):
        self.data[PASS]["active"] = False
        self.after[PASS] = dict(self.data[PASS], active=True)
        first, last = self.perform("set_mac_passthrough_active", active=True)
        self.assertNotIn(OLD, str(first))
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("PUT", PASS, self.after[PASS])])
        self.check_cli(dict(kind="set_mac_passthrough_active", active=True))

    def test_passthrough_unknown_or_no_change(self):
        kind = "set_mac_passthrough_active"
        self.assertTrue(self.perform(kind, active=True)[0]["isError"])
        self.data[PASS]["active"] = True
        self.assertIn("already_configured", str(self.perform(kind, active=True)[0]))
        self.data[PASS]["rules"] = [dict(BYPASS, extra="private-label")]
        self.assertTrue(self.perform(kind, active=False)[0]["isError"])
        self.assertFalse(self.writes)

    def test_passthrough_other_change_not_retried(self):
        self.data[PASS]["active"] = True
        self.after[PASS] = dict(self.data[PASS], active=False, rules=[])
        _, last = self.perform("set_mac_passthrough_active", active=False)
        self.assertIn("write_outcome_uncertain", str(last))
        self.assertEqual(len(self.writes), 1)


class TargetTests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[DEVICES] = [dict(DEV)]
        self.data[WOL] = {"rules": [BASE, dict(BASE, id=11, macAddress=MAC)]}
        self.data[FILTER] = dict(filterMode="whitelist", rules=[BLOCK, dict(BLOCK, id=12, macAddress=MAC, active=False)])
        self.data[PASS] = dict(active=False, rules=[BYPASS, dict(BYPASS, id=13, macAddress=MAC)])
        self.reserved = "/service/reservedIP"

    def compare(self, screen):
        code, report = self.launch(["screen", screen, *ROUTER, "--target", IP])
        self.assertEqual(code, 0)
        reply, = self.launch(MCP, call("read_router_screen", dict(screen=screen, lan_ipv4=IP)))
        self.assertEqual(report, json.loads(reply["content"][0]["text"]))
        for value in (MAC, OLD, IP, DEV["name"], "private-label"):
            self.assertNotIn(value, str(report))
        self.assertFalse(self.writes)
        return report

    def test_connected_rule_selection(self):
        for screen, expected in (
            ("MAC_FILTERING", dict(entries=[dict(rule_id=12, active=False)], feature_active=None, filter_mode="whitelist")),
            ("MAC_PASSTHROUGH", dict(entries=[dict(rule_id=13, active=True)], feature_active=False)),
            ("WOL", dict(entries=[dict(rule_id=11)])),
        ):
            self.assertEqual(self.compare(screen)["panels"]["target_summary"],
                             dict(expected, connected=True, matching_rows=1))
        self.assertNotIn(("GET", self.reserved), self.calls)
        for path in (WOL, FILTER, PASS):
            self.assertEqual(self.calls.count(("GET", path)), 2)

    def test_missing_rule_for_known_client(self):
        self.data[WOL]["rules"] = [BASE]
        self.assertEqual(self.compare("WOL")["panels"]["target_summary"],
                         dict(entries=[], connected=True, matching_rows=0))

    def test_disconnected_wol_needs_matching_reservation(self):
        self.data[DEVICES] = [dict(DEV, connected=False)]
        self.assertEqual(self.compare("WOL")["panels"]["target_summary"],
                         dict(entries=[dict(rule_id=11)], connected=False, matching_rows=1))
        self.assertEqual(self.calls.count(("GET", self.reserved)), 2)
        for screen in ("MAC_FILTERING", "MAC_PASSTHROUGH"):
            self.assertEqual(self.compare(screen)["unavailable"], ["target_summary"])

    def test_stale_or_ambiguous_offline_identity(self):
        self.data[DEVICES] = [dict(DEV, connected=False)]
        table = self.data[self.reserved]
        row = table["rules"][0]
        for override in (dict(active=False), dict(rules=[]), dict(rules=[dict(row, active=False)]),
                         dict(rules=[dict(row, deviceId=88)]), dict(rules=[dict(row, macAddress=OLD)]),
                         dict(rules=[row, dict(row, ipAddress="192.168.1.35")])):
            self.data[self.reserved] = dict(table, **override)
            result = self.compare("WOL")
            self.assertFalse(result["panels"])
            self.assertEqual(result["unavailable"], ["target_summary"])

    def test_unknown_client_is_not_empty(self):
        for rows in ([], [DEV, DEV], [dict(DEV, connected=1)], [dict(DEV, success=False)],
                     [DEV, dict(DEV, ipAddress="192.168.1.34", id=27)]):
            self.data[DEVICES] = rows
            self.assertEqual(self.compare("MAC_FILTERING")["unavailable"], ["target_summary"])

    def test_failed_or_conflicting_rules(self):
        for override in (dict(deviceId=DEV["id"]), dict(errors=["private-label"]), dict(macAddress=MAC)):
            self.data[FILTER]["rules"][0] = dict(BLOCK, **override)
            self.assertEqual(self.compare("MAC_FILTERING")["unavailable"], ["target_summary"])
        self.data[PASS]["success"] = False
        self.assertEqual(self.compare("MAC_PASSTHROUGH")["unavailable"], ["target_summary"])

    def test_failed_wol_table_cannot_authorize_wake(self):
        self.data[DEVICES] = [dict(DEV, connected=False)]
        self.data[WOL]["rules"][1]["success"] = False
        change = dict(kind="wake_device", rule_id=11)
        first, last = self.launch(MCP + [ENABLE], call("preview_router_setting", change), approval())
        self.assertTrue(first["isError"] and last["isError"])
        self.assertFalse(self.writes)
