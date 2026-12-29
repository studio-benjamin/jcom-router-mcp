import json

from jcom_router import candidate_report
from test_existing_change import MockRouterCase, MCP, call

TOOL = "check_admin_password_candidate"
OFFLINE = ["mcp", "--check-admin-candidate"]


class CandidateTests(MockRouterCase):
    def test_display_boundaries(self):
        for candidate, level in (("a1!B", "weak"), ("a1!Bc", "medium"), ("a1!Bcde", "medium"),
                                 ("a1!Bcdef", "strong"), ("abcdefgh", "medium"), ("12345678", "medium"),
                                 ("!!!!!!!!", "medium"), ("a1" * 16, "strong")):
            with self.subTest(level=level):
                result = candidate_report(candidate)
                self.assertEqual(result["ui_level"], level)
                self.assertEqual(result["weak_warning"], level == "weak")
                self.assertFalse(result["changes_applied"] or result["router_contacted"])
                self.assertNotIn(candidate, str(result))

    def test_reject_unknown_input(self):
        for candidate in ("", "x" * 33, "x\ny", "候補", "x\x00y"):
            with self.assertRaises(ValueError):
                candidate_report(candidate)

    def test_cli_hidden_input(self):
        code, report = self.launch(["check-admin-candidate"])
        self.assertEqual(code, 0)
        self.assertEqual(report["ui_level"], "medium")
        self.assertFalse(self.calls)

    def test_mcp_opt_in_no_secret_arguments(self):
        requests = [call(TOOL, {}), call(TOOL, {"password": "private-label"}), call(TOOL, {})]
        with_user = []
        def lookup(account, service):
            with_user.append((account, service))
            return "private-label"
        first, invalid, last = self.launch(OFFLINE, *requests, keychain=lookup)
        self.assertEqual(with_user, [("candidate", "jcom-router-admin-candidate")])
        self.assertEqual(json.loads(first["content"][0]["text"])["ui_level"], "strong")
        self.assertTrue(invalid["isError"])
        self.assertEqual(first, last)
        self.assertTrue(self.launch(["mcp"], requests[0])[0]["isError"])
        self.assertFalse(self.calls)

    def test_reject_live_mode_before_keychain(self):
        code, _ = self.launch(MCP + ["--check-admin-candidate"], keychain=AssertionError())
        self.assertNotEqual(code, 0)
        self.assertFalse(self.calls)
