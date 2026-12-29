import json
from unittest.mock import Mock

from existing_change import ChangeSession
from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, approval, call
from test_wireless import BANDS, MAIN, GUEST, PATH

ACL = PATH + "/1/accessControl"
DETAIL = dict(GUEST, security={"type": "WPA2-PSK"}, hiddenSSID=False)
PRIMARY = PATH + "/0/accessControl"
FIRST = {"id": 4, "name": "private-label"}
SECOND = {"id": 5, "name": "second"}
TABLE = dict(active=True, allow=True, maxRules=8, rules=[FIRST, SECOND])
DELETE = dict(kind="delete_ssid_access_rule", interface_id=0, ssid_index=1, rule_id=4)
CLEAR = dict(kind="clear_ssid_access_rules", interface_id=0, ssid_index=0, clear_rule_count=2)


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data.update({"/wifi": BANDS, PATH: [MAIN, GUEST], PATH + "/0": MAIN,
                          PATH + "/1": DETAIL, ACL: TABLE, PRIMARY: dict(TABLE, active=False)})

    def run_mcp(self, change=DELETE):
        return self.launch(MCP + [ENABLE], call("preview_router_setting", change), approval(), approval())

    def test_primary_identity_required_before_any_deletion(self):
        for row in (dict(MAIN, type="unknown"), dict(MAIN, type=None),
                    {k: v for k, v in MAIN.items() if k != "type"}, dict(MAIN, failure=True)):
            self.data[PATH + "/0"] = row
            for change in (CLEAR, dict(DELETE, ssid_index=0)):
                plan, result, _ = self.run_mcp(change)
                self.assertTrue(plan["isError"] and result["isError"])
        self.assertNotIn(("GET", PRIMARY), self.calls)
        self.assertFalse(self.writes)

    def test_cli_ambiguous_rule_cannot_authorize_clear(self):
        for bad in (dict(FIRST, errorCode=0), dict(FIRST, failure=False), dict(FIRST, errors=[])):
            self.data[PRIMARY] = dict(TABLE, active=False, rules=[bad, SECOND])
            code, _ = self.launch(["apply-setting", CLEAR["kind"], *ROUTER, "--interface-id", "0",
                                   "--ssid-index", "0", "--clear-rule-count", "2", ENABLE, "--confirm"])
            self.assertNotEqual(code, 0)
        self.assertFalse(self.writes)

    def test_rule_capacity_and_delete_guards(self):
        self.data["/wifi/1/ssid"] = []
        self.data.update({"/wifi/0/radio": dict(active=True), "/wifi/1/radio": dict(active=True)})
        self.data[PATH + "/1"] = dict(GUEST, security={"type": "WPA2-PSK"})
        args = dict(screen="GUESTWIRELESS", interface_id=0, ssid_index=1)
        for active, rules, count, protected in ((True, [FIRST], None, True),
                                                (False, [FIRST, SECOND], 2, False),
                                                (False, [FIRST, FIRST], None, None)):
            self.data[ACL] = dict(TABLE, active=active, rules=rules, maxRules=2)
            reply, = self.launch(MCP, call("read_router_screen", args))
            panel = json.loads(reply["content"][0]["text"])["panels"]["ssid_accesscontrol_get"]
            self.assertEqual(panel["remaining_rules"], 2 - len(rules))
            self.assertIs(panel.get("last_allow_rule_protected"), protected)
            self.assertEqual(panel.get("clear_count"), count)
            self.assertNotIn("private-label", str(reply))
        self.assertFalse(self.writes)

    def test_guest_mismatch_blocks_delete_before_acl_lookup(self):
        for bad in ({k: v for k, v in GUEST.items() if k != "securityType"},
                    dict(DETAIL, name="other"), dict(DETAIL, active=True), dict(DETAIL, index=True),
                    dict(DETAIL, type="primary"), dict(DETAIL, security={"type": "NONE"}),
                    dict(DETAIL, security={"type": "WPA2-PSK", "errorCode": 1}), dict(DETAIL, failure=True)):
            self.data[PATH + "/1"] = bad
            first, last, _ = self.run_mcp()
            self.assertTrue(first["isError"] and last["isError"])
            self.assertNotIn("private-label", str(first))
        self.assertNotIn(("GET", ACL), self.calls)
        self.assertFalse(self.writes)

    def test_guest_detail_drift_blocks_cli_clear(self):
        self.data[ACL] = dict(TABLE, active=False)
        self.stale[PATH + "/1"] = dict(DETAIL, hiddenSSID=True)
        code, _ = self.launch(["apply-setting", CLEAR["kind"], *ROUTER, "--interface-id", "0",
                               "--ssid-index", "1", "--clear-rule-count", "2", ENABLE, "--confirm"])
        self.assertNotEqual(code, 0)
        self.assertEqual(self.calls.count(("GET", PATH + "/1")), 2)
        self.assertFalse(self.writes)

    def test_guest_detail_drift_after_delete_is_uncertain(self):
        self.after[ACL] = dict(TABLE, rules=[SECOND])
        self.after[PATH + "/1"] = dict(DETAIL, hiddenSSID=True)
        first, last, replay = self.run_mcp()
        self.assertIs(json.loads(first["content"][0]["text"])["ssid_active"], False)
        self.assertEqual(json.loads(last["content"][0]["text"])["status"], "write_outcome_uncertain")
        self.assertTrue(replay["isError"])
        self.assertEqual(self.calls.count(("GET", PATH + "/1")), 3)
        self.assertEqual(self.writes, [("DELETE", ACL + "/4", {})])

    def test_delete_single_guest(self):
        self.after[ACL] = dict(TABLE, rules=[SECOND])
        plan, result, replay = self.run_mcp()
        self.assertEqual(json.loads(plan["content"][0]["text"])["after_proposed"]["rule_ids"], [5])
        self.assertEqual(json.loads(result["content"][0]["text"])["status"], "applied_readback_verified")
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("DELETE", ACL + "/4", {})])
        self.assertEqual(self.calls.count(("GET", ACL)), 3)
        self.check_cli(DELETE)

    def test_clear_primary_cli(self):
        args = ["apply-setting", CLEAR["kind"], *ROUTER, "--interface-id", "0",
                "--ssid-index", "0", "--clear-rule-count", "2"]
        for flags in ([], [ENABLE], ["--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.after[PRIMARY] = dict(TABLE, active=False, rules=[])
        code, result = self.launch(args + [ENABLE, "--confirm"])
        self.assertEqual(code, 0)
        self.assertEqual(result["after_proposed"]["rule_count"], 0)
        self.assertEqual(self.writes, [("POST", PRIMARY + "/deletes", {})])

    def test_clear_refuses_enabled_table_wrong_count_or_extra_args(self):
        for change in (dict(CLEAR, ssid_index=1), dict(CLEAR, clear_rule_count=1),
                       dict(CLEAR, clear_rule_count=True), dict(CLEAR, rule_id=4),
                       dict(DELETE, rule_id=True), dict(DELETE, rule_id=99),
                       dict(DELETE, interface_id=2), dict(DELETE, ssid_index=2)):
            result, = self.launch(MCP, call("preview_router_setting", change))
            self.assertTrue(result["isError"])
        self.assertFalse(self.writes)

    def test_no_ambiguous_or_last_allow_rule(self):
        for rules in ([FIRST], [FIRST, FIRST], [FIRST, {"id": True}], [FIRST, {}]):
            self.data[ACL] = dict(TABLE, rules=rules)
            result, = self.launch(MCP, call("preview_router_setting", DELETE))
            self.assertTrue(result["isError"])
        self.assertFalse(self.writes)

    def test_reject_replaced_ssid_before_delete(self):
        self.stale[PATH] = [MAIN, dict(GUEST, name="replacement")]
        self.assertTrue(self.run_mcp()[1]["isError"])
        self.assertFalse(self.writes)

    def test_same_count_different_rules_before_clear(self):
        self.stale[PRIMARY] = dict(TABLE, active=False, rules=[FIRST, dict(SECOND, name="replacement")])
        self.assertTrue(self.run_mcp(CLEAR)[1]["isError"])
        self.assertFalse(self.writes)

    def test_drift_after_delete(self):
        self.after[ACL] = dict(TABLE, allow=False, rules=[SECOND])
        result = json.loads(self.run_mcp()[1]["content"][0]["text"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)

    def test_clear_timeout_no_retry(self):
        self.fail_write = True
        result = json.loads(self.run_mcp(CLEAR)[1]["content"][0]["text"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertEqual(self.writes, [("POST", PRIMARY + "/deletes", {})])

    def test_no_raw_names_in_approval(self):
        session = ChangeSession()
        result = session.evaluate(Mock(side_effect=[BANDS, [MAIN, GUEST], DETAIL, TABLE]), DELETE, "2.1.5")
        self.assertNotIn("private-label", repr((result, vars(session.pending[3]))))

    def test_failed_records_cannot_authorize_deletion(self):
        for invalid in (dict(TABLE, errors=["private-label"]), dict(TABLE, error=""),
                        dict(TABLE, rules=[dict(FIRST, success=False), SECOND])):
            self.data[ACL] = invalid
            plan, result, _ = self.run_mcp()
            self.assertTrue(plan["isError"] and result["isError"])
        self.data[PATH + "/0"] = dict(MAIN, errors=["private-label"])
        plan, result, _ = self.run_mcp(CLEAR)
        self.assertTrue(plan["isError"] and result["isError"])
        self.assertFalse(self.writes)
