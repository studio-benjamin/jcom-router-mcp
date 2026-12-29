import io
import json

from device_actions import REBOOT, RESET
from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, approval, call

FLAG = "--enable-device-action"
ABOUT = "/gateway/about"


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[ABOUT]["serialNo"] = "private-label"
        self.reply = {"location": "https://private-label/", "retryAfter": 5, "maxRetry": 10}

    def transport(self, req, timeout):
        response = super().transport(req, timeout)
        if self.writes and req.get_method() == "POST" and req.full_url.endswith(self.writes[-1][1]):
            return io.BytesIO(json.dumps(self.reply).encode())
        return response

    def run_mcp(self, kind, *flags, **extra):
        return self.launch(MCP + list(flags), call("preview_router_setting", dict(kind=kind, **extra)),
                           approval(), approval())

    def test_cli_default_and_confirmation(self):
        args = ["apply-setting", REBOOT, *ROUTER]
        for flags in ([], [ENABLE], [FLAG, REBOOT, "--confirm"], [ENABLE, FLAG, REBOOT]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        enabled = args + [ENABLE, FLAG, REBOOT, "--confirm"]
        self.assertNotEqual(self.launch(enabled, answer="no")[0], 0)
        self.assertFalse(self.writes)
        code, value = self.launch(enabled)
        self.assertEqual(code, 0)
        self.assertEqual(value["status"], "device_action_response_received")
        self.assertFalse(value["action_verified"])
        self.assertIsNone(value["changes_applied"])
        self.assertEqual(self.writes, [("POST", "/gateway/reboot", {})])
        self.assertEqual(self.calls[-2], ("GET", ABOUT))

    def test_reset_single_use(self):
        preview, applied, replay = self.run_mcp(RESET, ENABLE, FLAG, RESET)
        value = json.loads(preview["content"][0]["text"])
        self.assertTrue(value["after_proposed"]["factory_reset"])
        self.assertEqual(value["expires_in_seconds"], 30)
        self.assertFalse(json.loads(applied["content"][0]["text"])["action_verified"])
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("POST", "/gateway/factoryReset", {})])

    def test_separate_permissions_and_no_arguments(self):
        for flags in ([], [ENABLE], [ENABLE, FLAG, REBOOT], [FLAG, RESET], [ENABLE, FLAG, RESET, "--http"]):
            self.assertTrue(self.run_mcp(RESET, *flags)[1]["isError"])
        self.assertTrue(self.run_mcp(RESET, ENABLE, FLAG, RESET, active=True)[0]["isError"])
        self.data["/gateway/users/login"]["readOnly"] = True
        self.assertTrue(self.run_mcp(RESET, ENABLE, FLAG, RESET)[0]["isError"])
        self.assertFalse(self.writes)

    def test_identity_required_and_rechecked(self):
        self.stale[ABOUT] = dict(self.data[ABOUT], serialNo="changed")
        self.assertTrue(self.run_mcp(REBOOT, ENABLE, FLAG, REBOOT)[1]["isError"])
        self.stale.clear()
        del self.data[ABOUT]["serialNo"]
        self.assertTrue(self.run_mcp(RESET, ENABLE, FLAG, RESET)[0]["isError"])
        self.assertFalse(self.writes)

    def test_disconnect_no_retry(self):
        self.fail_write = True
        self.after[ABOUT] = None
        code, result = self.launch(["apply-setting", RESET, *ROUTER, ENABLE, FLAG, RESET, "--confirm"])
        self.assertNotEqual(code, 0)
        self.assertEqual(result["status"], "device_action_uncertain")
        self.assertIsNone(result["same_device_reachable"])
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.calls.count(("GET", ABOUT)), 3)

    def test_error_reply(self):
        self.reply["error"] = "private-label"
        result = self.run_mcp(REBOOT, ENABLE, FLAG, REBOOT)[1]
        self.assertEqual(json.loads(result["content"][0]["text"])["status"], "device_action_uncertain")
        self.assertEqual(len(self.writes), 1)

    def test_conflicting_success_never_retries(self):
        base = dict(self.reply, success=True)
        for key, value in (("errorCode", 1), ("failure", True), ("errors", [])):
            with self.subTest(key=key):
                self.reply = {**base, key: value}
                self.writes.clear()
                code, result = self.launch(["apply-setting", REBOOT, *ROUTER, ENABLE, FLAG, REBOOT, "--confirm"])
                self.assertNotEqual(code, 0)
                self.assertEqual(result["status"], "device_action_uncertain")
                self.assertEqual(len(self.writes), 1)
                self.writes.clear()
                _, reply, replay = self.run_mcp(RESET, ENABLE, FLAG, RESET)
                self.assertEqual(json.loads(reply["content"][0]["text"])["status"], "device_action_uncertain")
                self.assertTrue(replay["isError"])
                self.assertEqual(len(self.writes), 1)
