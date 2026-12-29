import io
import json

from inventory import coverage, read_screen
from operation_mode import AP, ROUTER
from test_existing_change import MockRouterCase, MCP, ROUTER as ADDRESS, ENABLE, approval, call

MODE = "/network/qmode"
BASE = {"operation": "router", "qmode": "router", "connection": None}
ACCESS = {"operation": "ap", "qmode": "extender", "connection": None}
FLAG = "--enable-device-action"


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data["/gateway/about"]["serialNo"] = "private-label"
        self.data[MODE] = BASE
        self.after[MODE] = ACCESS
        self.reject = False

    def transport(self, req, timeout):
        reply = super().transport(req, timeout)
        if self.reject and req.get_method() == "PUT":
            return io.BytesIO(b'{"error":"private-label"}')
        return reply

    def change_mode(self, kind=AP, **extra):
        return self.launch(MCP + [ENABLE, FLAG, kind],
                           call("preview_router_setting", dict(kind=kind, **extra)), approval(), approval())

    def test_ap_single_use(self):
        first, second, replay = self.change_mode()
        preview = json.loads(first["content"][0]["text"])
        self.assertEqual(preview["expires_in_seconds"], 30)
        self.assertEqual(preview["after_proposed"], {"operation": "ap"})
        result = json.loads(second["content"][0]["text"])
        self.assertEqual(result["status"], "operation_mode_observed")
        self.assertFalse(result["reboot_requested"])
        self.assertFalse(result["write_verified_on_device"])
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("PUT", MODE, ACCESS)])
        self.assertEqual(self.calls[-2], ("GET", MODE))

    def test_router_cli(self):
        self.data[MODE], self.after[MODE] = ACCESS, BASE
        args = ["apply-setting", ROUTER, *ADDRESS]
        for flags in ([], [ENABLE, FLAG, ROUTER], [FLAG, ROUTER, "--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        for flags in ([], [FLAG, AP], [FLAG, ROUTER, "--http"]):
            self.assertNotEqual(self.launch(args + [ENABLE, "--confirm"] + flags)[0], 0)
        self.assertFalse(self.writes)
        code, result = self.launch(args + [ENABLE, FLAG, ROUTER, "--confirm"])
        self.assertEqual(code, 0)
        self.assertTrue(result["mode_matches"])
        self.assertEqual(self.writes, [("PUT", MODE, BASE)])

    def test_reject_unsupported_or_duplicate(self):
        for state in (ACCESS, {}, dict(BASE, operation="mesh router"), dict(BASE, qmode="extender"),
                      dict(BASE, connection={"password": "private-label"}), dict(BASE, unknown=True)):
            self.data[MODE] = state
            self.assertTrue(self.change_mode()[0]["isError"])
        self.data[MODE] = BASE
        self.assertTrue(self.change_mode(active=True)[0]["isError"])
        self.assertFalse(self.writes)

    def test_changed_before_approval(self):
        self.stale[MODE] = {"operation": "router"}
        self.assertTrue(self.change_mode()[1]["isError"])
        self.assertFalse(self.writes)

    def test_inconclusive_readback(self):
        for state in (None, BASE, {"operation": "ap"}, dict(ACCESS, connection="private-label")):
            self.writes.clear()
            self.after[MODE] = state
            code, result = self.launch(["apply-setting", AP, *ADDRESS, ENABLE, FLAG, AP, "--confirm"])
            self.assertNotEqual(code, 0)
            self.assertEqual(result["status"], "operation_mode_uncertain")
            self.assertIsNone(result["changes_applied"])
            self.assertEqual(len(self.writes), 1)

    def test_error_even_if_mode_matches(self):
        for self.fail_write, self.reject in ((True, False), (False, True)):
            self.writes.clear()
            result = json.loads(self.change_mode()[1]["content"][0]["text"])
            self.assertTrue(result["mode_matches"])
            self.assertEqual(result["status"], "operation_mode_uncertain")
            self.assertEqual(len(self.writes), 1)

    def test_screen(self):
        def read(path, **kw):
            self.assertEqual(path, MODE)
            return dict(BASE, connection="private-label")
        result = read_screen(read, "OPERATION_MODE", firmware="2.1.5")
        self.assertNotIn("private-label", repr(result))
        self.assertEqual(result["panels"]["qmode_get"], {"operation": "router", "standalone_form_supported": False})
        ops = {row["name"]: row["status"] for row in coverage("network")["operations"]}
        self.assertEqual(ops["qmode_update"], "experimental_change")
