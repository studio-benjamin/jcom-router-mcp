import json
from unittest.mock import Mock

from admin_language import current
from existing_change import ChangeSession
from inventory import coverage, list_reads
from test_existing_change import MockRouterCase, ENABLE, MCP, ROUTER, approval, call

PATH = "/gateway/language"
ACCOUNT = "private-label"
USER_PATH = PATH + "/" + ACCOUNT
ARGS = [ACCOUNT if arg == "user" else arg for arg in MCP]
CHANGE = {"kind": "set_admin_language", "language": "ja"}
PREVIEW = call("preview_router_setting", CHANGE)
READ = call("read_router_configuration", {"operation": "language_get"})


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[USER_PATH] = {"id": ACCOUNT, "code": "en", "name": "English"}
        self.data[PATH + "/user"] = {"code": "ja"}

    def test_catalog(self):
        ops = {row["name"]: row["status"] for row in coverage()["operations"]}
        self.assertEqual(ops["language_get"], "experimental_read")
        self.assertEqual(ops["language_change"], "experimental_change")
        self.assertIn({"name": "language_get", "category": "system", "status": "experimental_read",
                       "experimental_change_kind": "set_admin_language"}, list_reads("system")["operations"])

    def test_read_only_own_language(self):
        code, result = self.launch(["get", "language_get", *ROUTER])
        self.assertEqual(code, 0)
        self.assertEqual(result["settings"], {"language": "ja"})
        reply, = self.launch(ARGS, READ)
        self.assertEqual(json.loads(reply["content"][0]["text"])["settings"], {"language": "en"})
        self.assertFalse(self.writes)

    def test_mcp_single_use(self):
        self.after[USER_PATH] = {"code": "ja", "name": "日本語", "id": ACCOUNT}
        first, second, replay = self.launch(ARGS + [ENABLE], PREVIEW, approval(), approval())
        self.assertEqual(json.loads(first["content"][0]["text"])["before"], {"language": "en"})
        self.assertTrue(json.loads(second["content"][0]["text"])["changes_applied"])
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("PUT", PATH, {"id": ACCOUNT, "name": "日本語", "code": "ja"})])
        self.assertEqual(self.calls.count(("GET", USER_PATH)), 3)

    def test_cli_en_requires_opt_in(self):
        args = ["apply-setting", "set_admin_language", *ROUTER, "--language", "en"]
        for flags in ([], [ENABLE], ["--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.after[PATH + "/user"] = {"code": "en"}
        code, result = self.launch(args + [ENABLE, "--confirm"])
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "applied_readback_verified")
        self.assertEqual(self.writes, [("PUT", PATH, {"id": "user", "code": "en", "name": "English"})])

    def test_no_override_no_unknown_code(self):
        for params in (dict(CHANGE, id="admin"), dict(CHANGE, username="other"),
                       dict(CHANGE, language="fr"), dict(CHANGE, language=[])):
            result, = self.launch(ARGS, call("preview_router_setting", params))
            self.assertTrue(result["isError"])
        self.assertNotIn(("GET", USER_PATH), self.calls)
        for name in ("..", ".", "../admin", "user?role=admin", "user%2fadmin", "a/b"):
            request = Mock()
            with self.assertRaises(ValueError):
                current(request, name)
            request.assert_not_called()

    def test_malformed_or_foreign_state(self):
        for data in ({"id": "other", "code": "ja"}, {"code": "en", "name": "日本語"},
                     {"code": "private-label"}, {"code": "ja", "error": True}):
            self.data[USER_PATH] = data
            reply, preview = self.launch(ARGS + [ENABLE], READ, PREVIEW)
            self.assertIn("language_get", json.loads(reply["content"][0]["text"])["unavailable"])
            self.assertTrue(preview["isError"])
        self.assertFalse(self.writes)

    def test_readonly_and_version(self):
        self.data["/gateway/users/login"]["readOnly"] = True
        result, = self.launch(ARGS + [ENABLE], PREVIEW)
        self.assertTrue(result["isError"])
        self.data["/gateway/about"]["software"]["version"] = "2.1.6"
        reply, = self.launch(ARGS, READ)
        self.assertTrue(reply["isError"])
        self.assertNotIn(("GET", USER_PATH), self.calls)

    def test_ticket_binds_account_without_storing_name(self):
        session = ChangeSession()
        request = Mock(return_value={"code": "en"})
        result = session.evaluate(request, CHANGE, "2.1.5", username=ACCOUNT)
        self.assertNotIn(ACCOUNT, repr((result, vars(session.pending[3]))))
        change, plan, deadline = session.consume(result["preview_id"], True)
        with self.assertRaises(ValueError):
            session.evaluate(request, change, "2.1.5", username="other", approved=(plan, deadline))
        self.assertEqual(request.call_count, 2)

    def test_noop_and_stale(self):
        reply, = self.launch(MCP, PREVIEW)
        self.assertNotIn("preview_id", json.loads(reply["content"][0]["text"]))
        self.stale[USER_PATH] = {"code": "ja"}
        _, result = self.launch(ARGS + [ENABLE], PREVIEW, approval())
        self.assertTrue(result["isError"])
        self.assertFalse(self.writes)

    def test_timeout_no_retry(self):
        self.fail_write = True
        _, result = self.launch(ARGS + [ENABLE], PREVIEW, approval())
        value = json.loads(result["content"][0]["text"])
        self.assertEqual(value["status"], "write_outcome_uncertain")
        self.assertFalse(value["write_response_received"])
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.calls.count(("GET", USER_PATH)), 3)
