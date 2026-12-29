"""Apply must check the actual login session, including after approval."""
from test_apply import CLI as CREATE, ENABLE as OPT_IN, TOOL
from test_change_contract import FORWARD, RESERVE
from test_existing_change import CLI, ENABLE, MCP, UPNP, MockRouterCase, approval, call, preview

LOGIN = "/gateway/users/login"
AUTH = LOGIN + "/auth"
LOGOUT = "/gateway/users/logout"
ABOUT = "/gateway/about"


class SessionPermissions(MockRouterCase):
    def transport(self, req, timeout):
        if req.full_url.endswith(LOGIN) and ("POST", LOGIN) in self.calls and LOGIN in self.stale:
            self.data[LOGIN] = self.stale[LOGIN]
        return super().transport(req, timeout)

    def test_creation_rejects_readonly_and_malformed_flags(self):
        for flag in (True, None, 0, "false"):
            with self.subTest(flag=flag):
                self.data[LOGIN]["readOnly"] = flag
                code, _ = self.launch(CREATE + [OPT_IN, "--confirm"])
                self.assertEqual(code, 1)
                for args in (RESERVE, dict(FORWARD, rule_label="example")):
                    reply, = self.launch(MCP + [OPT_IN], call(TOOL, dict(args, confirm=True)))
                    self.assertTrue(reply["isError"])
                self.assertNotIn(("GET", ABOUT), self.calls)
                self.assertEqual(self.calls[-1], ("POST", LOGOUT))
                self.assertFalse(self.writes)

    def test_privileges_change_between_preview_and_approval(self):
        self.data[LOGIN]["readOnly"] = False
        self.stale[LOGIN] = dict(self.data[LOGIN], readOnly=True)
        first, result, replay = self.launch(MCP + [ENABLE], preview(UPNP), approval(), approval())
        self.assertNotIn("isError", first)
        self.assertTrue(result["isError"])
        self.assertTrue(replay["isError"])
        self.assertEqual(self.calls.count(("POST", LOGIN)), 2)
        self.assertEqual(self.calls.count(("POST", LOGOUT)), 2)
        self.assertFalse(self.writes)

    def test_cli_rechecks_session(self):
        self.stale[LOGIN] = dict(self.data[LOGIN], readOnly=True)
        code, _ = self.launch(CLI + [ENABLE, "--confirm"])
        self.assertEqual(code, 1)
        self.assertEqual(self.calls.count(("POST", LOGIN)), 2)
        self.assertFalse(self.writes)

    def test_error_with_valid_challenge_or_token_stops_authentication(self):
        for path, last in ((AUTH, AUTH), (LOGIN, LOGIN)):
            with self.subTest(path=path):
                self.calls.clear()
                self.data[path]["success"] = False
                code, _ = self.launch(CREATE + [OPT_IN, "--confirm"])
                del self.data[path]["success"]
                self.assertEqual(code, 1)
                self.assertEqual(self.calls[-1][1], last)
                self.assertFalse(self.writes)

    def test_error_with_matching_model_or_firmware_blocks_apply(self):
        for row in (self.data[ABOUT], self.data[ABOUT]["software"]):
            row["errorCode"] = 1
            for command in (CREATE + [OPT_IN], CLI + [ENABLE]):
                code, _ = self.launch(command + ["--confirm"])
                self.assertEqual(code, 1)
                self.assertFalse(self.writes)
            del row["errorCode"]
