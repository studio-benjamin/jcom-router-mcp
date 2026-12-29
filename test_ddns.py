import json
from unittest.mock import Mock

from existing_change import ChangeSession
from inventory import coverage, read_panel
from test_existing_change import MockRouterCase, MCP, ENABLE, ROUTER, approval, call, preview

PATH = "/service/ddns"
PROFILE = dict(currentProvider=0, hostname="private-label.example", username="private-label",
               password="private-label-password", token=None)
DATA = dict(active=False, supportingProvider=[{"name": "private-label-provider"}],
            configuration=PROFILE, result={"returnCode": 0, "message": "private-label"})
ON = dict(kind="set_ddns_active", active=True)


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[PATH] = DATA

    def test_read_status_only(self):
        for code, expected in enumerate(("disconnected", "normal", "failed", "error", "duplicate_host",
                                         "unknown_host", "incorrect_user", "other")):
            result = read_panel(Mock(return_value=dict(DATA, result={"returnCode": code})), "ddns_get")
            self.assertEqual(result["settings"], {"active": False, "connection_status": expected})
            self.assertNotIn("private-label", json.dumps(result))
        for code in (True, 8, -1, "1"):
            result = read_panel(Mock(return_value=dict(DATA, result={"returnCode": code})), "ddns_get")
            self.assertIsNone(result["settings"]["connection_status"])
        _, screen = self.launch(["screen", "DDNS", *ROUTER])
        self.assertEqual(screen["panels"]["ddns_get"]["connection_status"], "disconnected")
        self.assertIn(ON["kind"], coverage(screen="DDNS")["screens"]["DDNS"]["experimental_change"])

    def test_cli_disable_preserves_form(self):
        self.data[PATH] = dict(DATA, active=True)
        args = ["apply-setting", ON["kind"], *ROUTER, "--active", "off"]
        for flags in ([], [ENABLE], ["--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.after[PATH] = DATA
        code, report = self.launch(args + [ENABLE, "--confirm"])
        self.assertEqual(code, 0)
        self.assertTrue(report["changes_applied"])
        self.assertEqual(self.writes, [("PUT", PATH, {"active": False, "configuration": PROFILE})])

    def test_mcp_enable_and_reject_replay(self):
        self.after[PATH] = dict(DATA, active=True, result={"returnCode": 2})
        first, second, replay = self.launch(MCP + [ENABLE], preview(ON), approval(), approval())
        self.assertIn("外部", json.loads(first["content"][0]["text"])["warnings"][0])
        result = json.loads(second["content"][0]["text"])
        self.assertEqual(result["status"], "applied_readback_verified")
        self.assertFalse(result["write_verified_on_device"])
        self.assertEqual(result["connection_status_after"], "failed")
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("PUT", PATH, {"active": True, "configuration": PROFILE})])
        self.assertEqual(self.calls.count(("GET", PATH)), 3)

    def test_token_provider_not_retained(self):
        profile = dict(PROFILE, currentProvider=2, username="", password="", token="private-label")
        data = dict(DATA, supportingProvider=DATA["supportingProvider"] * 3, configuration=profile)
        session = ChangeSession()
        result = session.evaluate(Mock(return_value=data), ON, "2.1.5")
        self.assertNotIn("private-label", repr((result, session.pending[2], vars(session.pending[3]))))
        self.assertEqual(session.pending[3].body, {"active": True})

    def test_fail_closed_on_masks_missing_fields_and_unknown_provider(self):
        for profile in (dict(PROFILE, password="********"), dict(PROFILE, password="●●●"),
                        dict(PROFILE, password=None), dict(PROFILE, username=""), dict(PROFILE, token="xxxxx"),
                        dict(PROFILE, currentProvider=-1), dict(PROFILE, currentProvider=True),
                        dict(PROFILE, currentProvider=2), dict(PROFILE, hostname=""), dict(PROFILE, extra=True), {}):
            self.data[PATH] = dict(DATA, configuration=profile)
            reply, = self.launch(MCP, preview(ON))
            self.assertTrue(reply["isError"])
        self.assertFalse(self.writes)

    def test_no_credentials_overrides_or_http(self):
        for change in (dict(ON, password="private-label"), dict(ON, active=1), dict(ON, token="private-label")):
            reply, = self.launch(MCP, preview(change))
            self.assertTrue(reply["isError"])
        reply, = self.launch(MCP + ["--http"], preview(ON))
        self.assertTrue(reply["isError"])
        self.data["/gateway/users/login"]["readOnly"] = True
        reply, = self.launch(MCP, preview(ON))
        self.assertTrue(reply["isError"])
        self.assertNotIn(("GET", PATH), self.calls)
        self.assertFalse(self.writes)

    def test_credential_drift_blocks_write(self):
        self.stale[PATH] = dict(DATA, configuration=dict(PROFILE, password="changed"))
        self.assertTrue(self.apply(ON)["isError"])
        self.assertFalse(self.writes)

    def test_noop_has_no_ticket(self):
        result, = self.launch(MCP, preview(dict(ON, active=False)))
        self.assertNotIn("preview_id", json.loads(result["content"][0]["text"]))

    def test_readback_other_change(self):
        self.after[PATH] = dict(DATA, active=True, configuration=dict(PROFILE, hostname="changed.example"))
        result = json.loads(self.apply(ON)["content"][0]["text"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)

    def test_timeout_readback_no_resend(self):
        self.fail_write = True
        result = json.loads(self.apply(ON)["content"][0]["text"])
        self.assertFalse(result["write_response_received"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertEqual(self.calls.count(("GET", PATH)), 3)
        self.assertEqual(len(self.writes), 1)
