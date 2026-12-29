import io
import json
from unittest.mock import Mock

from inventory import coverage, read_screen
from test_existing_change import MockRouterCase, MCP, ROUTER, call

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
        if path in (REPORT, CAPTCHA, DEFAULT):
            self.assertEqual(req.get_method(), "POST")
            self.assertEqual(req.get_header("Access-token"), "fake-token")
            self.queries.append((path, json.loads(req.data)))
            return io.BytesIO(json.dumps(self.data[path]).encode())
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

    def test_coverage(self):
        ops = {o["name"]: o["status"] for o in coverage()["operations"]}
        self.assertEqual(ops["get_login_captcha"], "experimental_read")
        self.assertEqual(ops["generate_parental_report"], "experimental_read")
        self.assertEqual(ops["download_parental_report"], "unverified")
        self.assertEqual(ops["login_captcha_update"], "unverified")
