import io
import json
from unittest.mock import Mock

from inventory import coverage, read_screen
from test_existing_change import MockRouterCase, MCP, ROUTER, call, ENABLE, approval, preview

CHANGE = {"kind": "set_login_captcha", "active": True}
REPORT = "/security/parentalControl/generate"
CAPTCHA = "/gateway/users/login_captcha"
DEFAULT = "/gateway/users/web/checkDefault"
LEVEL = "/gateway/users/web/securityLevel?name=user"


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.queries = []
        self.data.update({
            REPORT: {"report": [dict(status=v, msg="private-label") for v in [0, 1, 1, 2, True, 99]]},
            CAPTCHA: {"captcha_use": False, "captcha": "private-label", "token": "private-label"},
            DEFAULT: {"defaultUsed": True}, LEVEL: {"level": "medium"}})

    def transport(self, req, timeout):
        path = req.full_url.split("/api/v1")[1]
        if path == CAPTCHA and req.get_method() == "PUT":
            self.assertEqual(req.get_header("Access-token"), "fake-token")
            self.writes.append(("PUT", path, json.loads(req.data)))
            if self.fail_write:
                raise TimeoutError()
            return io.BytesIO(b"{}")
        if path in (REPORT, CAPTCHA, DEFAULT):
            self.assertEqual(req.get_method(), "POST")
            self.assertEqual(req.get_header("Access-token"), "fake-token")
            self.queries.append((path, json.loads(req.data)))
            value = self.data[path]
            if path == CAPTCHA:
                if self.writes:
                    value = self.after.get(path, value)
                elif len(self.queries) > 1:
                    value = self.stale.get(path, dict(value, token="private-label-2"))
            return io.BytesIO(json.dumps(value).encode())
        return super().transport(req, timeout)

    def screen(self, name, **options):
        result, = self.launch(MCP, call("read_router_screen", dict(screen=name, **options)))
        self.assertFalse(result.get("isError"))
        report = json.loads(result["content"][0]["text"])
        self.assertFalse(report["changes_applied"])
        self.assertFalse(self.writes)
        return report

    def test_cli_report(self):
        code, result = self.launch(["screen", "REPORTS", *ROUTER, "--period", "last_week", "--report-type", "services"])
        self.assertEqual(code, 0)
        self.assertEqual(self.queries, [(REPORT, {"type": 2, "period": 2})])
        summary = result["panels"]["generate_parental_report"]
        self.assertEqual(summary["outside_requested_type"], 2)
        self.assertFalse(summary["period_verified"])
        self.assertEqual(result["panels"]["generate_parental_report"]["blocked"],
                         dict(sites=1, services=2, devices=1, unknown=2))
        self.assertFalse(self.writes)

    def test_mcp_default_and_filters(self):
        self.screen("REPORTS")
        self.screen("REPORTS", report_type="devices", period="last_90_days")
        self.screen("REPORTS", report_type="sites", period="yesterday")
        self.assertEqual(self.queries, [(REPORT, dict(type=0, period=0)), (REPORT, dict(type=3, period=4)),
                                        (REPORT, dict(type=1, period=1))])

    def test_empty_and_malformed_reports(self):
        self.data[REPORT] = {"report": []}
        self.assertEqual(self.screen("REPORTS")["panels"]["generate_parental_report"]["entry_count"], 0)
        self.data[REPORT] = {"report": None}
        self.assertEqual(self.screen("REPORTS")["unavailable"], ["generate_parental_report"])

    def test_captcha_only_state(self):
        result = self.screen("CAPTCHA")
        self.assertEqual(result["panels"], {"get_login_captcha": {"active": False}})
        self.assertEqual(self.queries, [(CAPTCHA, {})])
        self.data[CAPTCHA] = {"captcha_use": 1}
        self.assertEqual(self.screen("CAPTCHA")["unavailable"], ["get_login_captcha"])

    def test_account_only(self):
        report = self.screen("CHANGE_PASSWORD")
        self.assertTrue(report["panels"]["user_check_default"]["default_used"])
        self.assertEqual(report["panels"]["security_level_passoword_get"], {"level": "medium"})
        self.assertEqual(self.queries, [(DEFAULT, {"userName": "user"})])
        self.assertIn(("GET", LEVEL), self.calls)

    def test_invalid_arguments_before_login(self):
        for args in (dict(screen="CHECK", period="today"), dict(screen="REPORTS", report_type=[]),
                     dict(screen="CAPTCHA", active=True), dict(screen="REPORTS", period=None),
                     dict(screen="CHANGE_PASSWORD", username="other"), dict(screen="REPORTS", path="/save")):
            result, = self.launch(MCP, call("read_router_screen", args))
            self.assertTrue(result["isError"])
        self.assertFalse(self.calls or self.queries)

    def test_version_guard(self):
        request = Mock()
        for name in ("REPORTS", "CAPTCHA", "CHANGE_PASSWORD"):
            self.assertTrue(read_screen(request, name, firmware="unknown", username="user")["unavailable"])
        request.assert_not_called()

    def test_timeout_no_retry(self):
        request = Mock(side_effect=RuntimeError("private-label"))
        result = read_screen(request, "REPORTS", firmware="2.1.5")
        self.assertEqual(result["unavailable"], ["generate_parental_report"])
        self.assertNotIn("private-label", json.dumps(result))
        self.assertEqual(request.call_count, 1)

    def test_cli_captcha_preview_and_apply(self):
        args = ["set_login_captcha", *ROUTER, "--active", "on"]
        code, result = self.launch(["preview-setting", *args])
        self.assertEqual(code, 0)
        self.assertEqual(result["before"], {"active": False})
        self.assertEqual(result["after_proposed"], {"active": True})
        self.assertFalse(self.writes)
        self.after[CAPTCHA] = {"captcha_use": True}
        code, result = self.launch(["apply-setting", *args, ENABLE, "--confirm"])
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "applied_readback_verified")
        self.assertFalse(result["write_verified_on_device"])
        self.assertEqual(self.writes, [("PUT", CAPTCHA, {"captcha_use": True})])
        self.assertEqual(self.queries, [(CAPTCHA, {})] * 4)

    def test_mcp_captcha_disable_and_reject_replay(self):
        self.data[CAPTCHA]["captcha_use"] = True
        self.after[CAPTCHA] = {"captcha_use": False, "captcha": "private-label"}
        first, second, replay = self.launch(MCP + [ENABLE], preview(dict(CHANGE, active=False)),
                                            approval(), approval())
        self.assertIn("保護", json.loads(first["content"][0]["text"])["warnings"][0])
        self.assertTrue(json.loads(second["content"][0]["text"])["changes_applied"])
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("PUT", CAPTCHA, {"captcha_use": False})])
        self.assertEqual(self.queries, [(CAPTCHA, {})] * 3)

    def test_captcha_reject_invalid_noop_and_stale(self):
        for change in (dict(CHANGE, active=1), dict(CHANGE, token="private-label")):
            result, = self.launch(MCP, preview(change))
            self.assertTrue(result["isError"])
        self.assertFalse(self.queries)
        result, = self.launch(MCP, preview(dict(CHANGE, active=False)))
        self.assertNotIn("preview_id", json.loads(result["content"][0]["text"]))
        self.queries.clear()
        self.stale[CAPTCHA] = {"captcha_use": True}
        self.assertTrue(self.apply(CHANGE)["isError"])
        self.assertFalse(self.writes)

    def test_captcha_error_markers_block_approval(self):
        for marker in (dict(failure=True), dict(errorCode=1), dict(errors=[]), dict(error="")):
            self.data[CAPTCHA] = dict(marker, captcha_use=False)
            reply, = self.launch(MCP + [ENABLE], preview(CHANGE))
            self.assertTrue(reply["isError"])
        self.assertFalse(self.writes)

    def test_captcha_failed_readback_is_not_success(self):
        self.after[CAPTCHA] = dict(captcha_use=True, errorCode=1)
        result = json.loads(self.apply(CHANGE)["content"][0]["text"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)

    def test_captcha_requires_opt_in_and_confirmation(self):
        for args, action in [(MCP, approval()), (MCP + [ENABLE], approval(confirm=False))]:
            _, result = self.launch(args, preview(CHANGE), action)
            self.assertTrue(result["isError"])
        self.assertFalse(self.writes)

    def test_captcha_timeout_and_invalid_readback_no_retry(self):
        self.fail_write = True
        self.after[CAPTCHA] = {"captcha_use": True, "error": "private-label"}
        result = json.loads(self.apply(CHANGE)["content"][0]["text"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertFalse(result["write_response_received"])
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.queries, [(CAPTCHA, {})] * 3)

    def test_coverage(self):
        ops = {o["name"]: o["status"] for o in coverage()["operations"]}
        self.assertEqual(ops["get_login_captcha"], "experimental_read")
        self.assertEqual(ops["generate_parental_report"], "experimental_read")
        self.assertEqual(ops["download_parental_report"], "experimental_action")
        self.assertEqual(ops["login_captcha_update"], "experimental_change")
