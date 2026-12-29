import io
import json

from existing_change import ChangeSession
from firewall import DELETE
from inventory import coverage, read_panel
from test_existing_change import MockRouterCase, MCP, ENABLE, ROUTER, approval, call
from test_firewall import TABLE4, V4, V6, RULE

FLAG = "--enable-device-action"
FIRST, SECOND, PRESET = (dict(RULE, id=i) for i in (3, 7, 12))
BEFORE = dict(TABLE4, rules={"advanced": [FIRST, SECOND], "high": [PRESET]})
AFTER = dict(TABLE4, rules={"advanced": [SECOND], "high": [PRESET]})
CHANGE = dict(kind=DELETE, rule_id=3)
WRITE = ("DELETE", V4 + "/rule/3", {})


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data["/gateway/about"]["serialNo"] = "private-label"
        self.data[V4] = BEFORE
        self.after[V4] = AFTER
        self.reject = False

    def transport(self, req, timeout):
        reply = super().transport(req, timeout)
        if self.reject and req.get_method() == "DELETE":
            body = self.reject if isinstance(self.reject, dict) else {"error": "private-label"}
            return io.BytesIO(json.dumps(body).encode())
        return reply

    def perform(self, change=CHANGE):
        return self.launch(MCP + [ENABLE, FLAG, DELETE], call("preview_router_setting", change),
                           approval(), approval())

    def test_mcp(self):
        first, second, replay = self.perform()
        preview = json.loads(first["content"][0]["text"])
        self.assertEqual(preview["expires_in_seconds"], 30)
        self.assertEqual(preview["before"]["advanced_rule_ids"], [3, 7])
        self.assertEqual(preview["after_proposed"]["advanced_rule_ids"], [7])
        self.assertEqual(json.loads(second["content"][0]["text"])["status"], "applied_readback_verified")
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [WRITE])
        self.assertEqual(self.calls.count(("GET", V4)), 3)
        self.assertNotIn(("GET", V6), self.calls)

    def test_cli(self):
        args = ["apply-setting", DELETE, *ROUTER, "--rule-id", "3"]
        for flags in ([], [ENABLE, FLAG, DELETE], [FLAG, DELETE, "--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        for flags in ([], [FLAG, "eject_usb"], [FLAG, DELETE, "--http"]):
            self.assertNotEqual(self.launch(args + [ENABLE, "--confirm"] + flags)[0], 0)
        self.assertFalse(self.writes)
        self.assertEqual(self.launch(args + [ENABLE, FLAG, DELETE, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [WRITE])

    def test_invalid_or_preset(self):
        for change in (dict(kind=DELETE), dict(CHANGE, rule_id=True), dict(CHANGE, rule_id=-1),
                       dict(CHANGE, rule_id=12), dict(CHANGE, active=True)):
            self.assertTrue(self.perform(change)[0]["isError"])
        for value in (dict(BEFORE, active=False), dict(BEFORE, level="high"),
                      dict(BEFORE, rules={"advanced": [FIRST, FIRST]}),
                      dict(BEFORE, rules={"advanced": [FIRST], "high": [FIRST]}),
                      dict(BEFORE, rules={"advanced": [FIRST, RULE]})):
            self.data[V4] = value
            self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_stale_rule(self):
        self.stale[V4] = dict(BEFORE, rules={"advanced": [dict(FIRST, serviceType="different"), SECOND],
                                             "high": [PRESET]})
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_drift_timeout_or_rejection(self):
        for self.fail_write, self.reject, value in ((True, False, AFTER), (False, True, AFTER),
                                                   (False, False, None), (False, False, dict(AFTER, active=False)),
                                                   (False, False, dict(AFTER, rules={"advanced": [SECOND]}))):
            self.writes.clear()
            self.after[V4] = value
            result = json.loads(self.perform()[1]["content"][0]["text"])
            self.assertEqual(result["status"], "write_outcome_uncertain")
            self.assertIsNone(result["changes_applied"])
            self.assertEqual(self.writes, [WRITE])

    def test_error_code_cannot_verify_delete_even_with_matching_readback(self):
        self.reject = {"errorCode": 1, "success": True}
        _, reply, replay = self.perform()
        report = json.loads(reply["content"][0]["text"])
        self.assertTrue(report["settings_match"])
        self.assertEqual(report["status"], "write_outcome_uncertain")
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [WRITE])

    def test_invalid_unselected_level_blocks_delete(self):
        for field in ("errorCode", "failure", "errors"):
            self.data[V4] = dict(BEFORE, rules={"advanced": [FIRST], "low": [dict(PRESET, **{field: 0})]})
            self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_private_table_and_ticket(self):
        session = ChangeSession(device_action=DELETE)
        def request(path, **kwargs):
            return self.data[path]
        preview = session.evaluate(request, CHANGE, "2.1.5", about=self.data["/gateway/about"], username="private-label")
        panel = read_panel(request, "firewall_ipv4_get")
        self.assertEqual(panel["settings"]["advanced_rule_ids"], [3, 7])
        self.assertNotIn("private-label", repr((preview, panel, session.pending)))
        ops = {row["name"]: row["status"] for row in coverage("security")["operations"]}
        self.assertEqual(ops["firewall_ipv4_rule_delete"], "experimental_change")
        self.assertEqual(ops["firewall_ipv4_rule_create"], "unverified")
