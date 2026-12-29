import json
import os
from unittest.mock import patch

from inventory import coverage
from test_existing_change import MCP, ROUTER, MockRouterCase, call
from test_system_settings import FILTER, LOG

SCREEN = "LOG_ANALYSIS"
CLI = ["screen", SCREEN, *ROUTER]
NAMED = LOG + "?logName=Test_Only"


@patch.dict(os.environ, JCOM_UI_LOG_NAME="Test_Only")
class LogScreenTests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[LOG] = dict(FILTER, log=["private-message"])
        self.data[NAMED] = dict(FILTER, log=[])

    def transport(self, req, timeout):
        response = super().transport(req, timeout)
        response.status = 200
        return response

    def test_default_and_catalog(self):
        page = coverage(screen=SCREEN)["screens"][SCREEN]
        self.assertIn("log_get_type", page["experimental_reads"])
        self.assertIn("export_named_router_log", page["experimental_action"])
        code, result = self.launch(CLI)
        self.assertEqual(code, 0)
        self.assertNotIn("log_get_type", result["panels"])
        self.assertNotIn(("GET", NAMED), self.calls)

    def test_both_clients(self):
        code, result = self.launch(CLI + ["--named-log"])
        self.assertEqual(code, 0)
        reply, = self.launch(MCP, call("read_router_screen", dict(screen=SCREEN, named_log=True)))
        self.assertEqual(result, json.loads(reply["content"][0]["text"]))
        named = result["panels"]["log_get_type"]
        self.assertTrue(named["filters_match"])
        self.assertEqual(named["log_count"], 0)
        self.assertFalse(named["device_verified"])
        self.assertEqual(result["panels"]["log_get"]["entry_count"], 1)
        for path in (LOG, NAMED):
            self.assertEqual(self.calls.count(("GET", path)), 2)
        for secret in ("private-message", "Test_Only"):
            self.assertNotIn(secret, str(reply))
        self.assertFalse(self.writes)

    def test_severity_counts_are_separate_and_redacted(self):
        rows = [dict(severity=value, datetime="private-time", msg="private-message")
                for value in (" WARN ", "warning", "Err", "private-level", 3, True, {}, "critical error")]
        self.data[LOG] = dict(FILTER, log=rows + [None, {}])
        self.data[NAMED] = dict(FILTER, log=[dict(severity="Info"), dict(severity="DEBUG")])
        code, result = self.launch(CLI + ["--named-log"])
        self.assertEqual(code, 0)
        reply, = self.launch(MCP, call("read_router_screen", dict(screen=SCREEN, named_log=True)))
        self.assertEqual(result, json.loads(reply["content"][0]["text"]))
        normal, named = (result["panels"][key] for key in ("log_get", "log_get_type"))
        self.assertEqual(normal["severity_counts"], dict(warning=2, error=1, unknown=7))
        self.assertEqual(named["severity_counts"], dict(info=1, debug=1))
        self.assertTrue(named["filters_match"])
        self.assertNotIn("private-", str(reply))
        self.assertFalse(self.writes)

    def test_empty_missing_and_failed_log_arrays(self):
        for data, expected in [(dict(FILTER, log=[]), {}), (FILTER, None),
                               (dict(FILTER, log=[], success=False), None),
                               (dict(FILTER, log=[], error="private-message"), None)]:
            self.data[LOG] = data
            _, result = self.launch(CLI)
            panel = result["panels"]["log_get"]
            self.assertEqual(panel.get("severity_counts"), expected)
            self.assertEqual(panel.get("entry_count"), 0 if expected == {} else None)
        self.assertFalse(self.writes)

    def test_partial_and_different_filters(self):
        for data, expected in [(dict(FILTER, period=1, log=[]), False), ({"log": ["secret"]}, None)]:
            self.data[NAMED] = data
            _, result = self.launch(CLI + ["--named-log"])
            self.assertIs(result["panels"]["log_get_type"]["filters_match"], expected)
            self.assertNotIn("secret", str(result))
        self.data[NAMED] = {"error": "secret"}
        _, result = self.launch(CLI + ["--named-log"])
        self.assertIn("log_get_type", result["unavailable"])
        self.assertNotIn("log_get_type", result["panels"])
        self.assertIn("log_get", result["panels"])
        self.assertNotIn("secret", str(result))

    def test_reject_before_login(self):
        self.assertNotEqual(self.launch(CLI + ["--named-log", "--http"])[0], 0)
        with patch.dict(os.environ, JCOM_UI_LOG_NAME=""):
            self.assertNotEqual(self.launch(CLI + ["--named-log"])[0], 0)
        for screen, opts in [(SCREEN, {"named_log": 1}), ("REPORTS", {"named_log": True}),
                             (SCREEN, {"named_log": True, "logName": "custom"})]:
            reply, = self.launch(MCP, call("read_router_screen", dict(screen=screen, **opts)))
            self.assertTrue(reply["isError"])
        reply, = self.launch(MCP + ["--http"], call("read_router_screen", dict(screen=SCREEN, named_log=True)))
        self.assertTrue(reply["isError"])
        self.assertFalse(self.calls)
