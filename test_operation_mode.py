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
        self.assertTrue(result["same_device"])
        self.assertFalse(result["reboot_requested"])
        self.assertFalse(result["write_verified_on_device"])
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("PUT", MODE, ACCESS)])
        self.assertEqual(self.calls[-2], ("GET", MODE))

    def test_unknown_or_different_router_stops_mode_readback(self):
        about = self.data["/gateway/about"]
        for reply, expected in ((None, None), (dict(about, serialNo="different"), False),
                                (dict(about, failure=True), None), (dict(about, errorCode=1), None)):
            self.writes.clear()
            self.calls.clear()
            self.after["/gateway/about"] = reply
            _, second, replay = self.change_mode()
            result = json.loads(second["content"][0]["text"])
            self.assertEqual(result["status"], "operation_mode_uncertain")
            self.assertIs(result["same_device"], expected)
            self.assertIsNone(result["changes_applied"])
            self.assertIsNone(result["mode_matches"])
            self.assertNotIn("after", result)
            self.assertNotIn("private-label", str(second))
            self.assertEqual(self.calls.count(("GET", MODE)), 2)
            self.assertTrue(replay["isError"])
            self.assertEqual(self.writes, [("PUT", MODE, ACCESS)])

    def test_cli_failed_response_despite_matching_mode(self):
        transport = self.transport
        def mixed(req, timeout):
            reply = transport(req, timeout)
            return io.BytesIO(b'{"success":true,"errorCode":1}') if req.get_method() == "PUT" else reply
        self.transport = mixed
        code, result = self.launch(["apply-setting", AP, *ADDRESS, ENABLE, FLAG, AP, "--confirm"])
        self.assertNotEqual(code, 0)
        self.assertTrue(result["same_device"] and result["mode_matches"])
        self.assertEqual(result["status"], "operation_mode_uncertain")
        self.assertIsNone(result["changes_applied"])
        self.assertEqual(len(self.writes), 1)

    def test_mesh_failed_radio_data_stays_unknown(self):
        from operation_mode import describe
        radio = dict(index=0, active=True)
        for marker in (dict(errorCode=1), dict(failure=True), dict(errors=[])):
            self.assertEqual(describe(dict(marker, operation="mesh router")), {"format_unavailable": True})
            for row in (dict(marker, radio=radio), dict(radio=dict(marker, **radio))):
                self.assertIsNone(describe(dict(operation="mesh router", mine=[row]))["configured_radios"])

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
        self.check_mcp(dict(kind=ROUTER), device_action=True, status="operation_mode_observed")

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

    def test_read_only_modes_cli_and_mcp(self):
        for role, qmode in (("mesh master", "router"), ("mesh slave", "extender"),
                            ("mesh router", "router"), ("mesh ap", "extender"), ("repeater", "extender")):
            with self.subTest(role=role):
                self.data[MODE] = dict(operation=role, qmode=qmode, connection={"password": "private-label"},
                                       mine=[{"radio": {"index": i, "active": i == 0},
                                              "ssid": {"name": "private-label", "password": "private-label"}}
                                             for i in (1, 0)])
                expected = dict(operation=role, standalone_form_supported=False, qmode_matches=True,
                                configured_radios=[dict(interface_id=i, configured_active=i == 0) for i in (0, 1)])
                code, result = self.launch(["get", "qmode_get", *ADDRESS])
                self.assertEqual(code, 0)
                self.assertEqual(result["settings"], expected)
                reply, = self.launch(MCP, call("read_router_screen", {"screen": "OPERATION_MODE"}))
                self.assertEqual(json.loads(reply["content"][0]["text"])["panels"]["qmode_get"], expected)
                for target in (AP, ROUTER):
                    self.assertTrue(self.change_mode(target)[0]["isError"])
        self.assertFalse(self.writes)

    def test_unrecognized_radio_state_is_not_a_disabled_radio(self):
        from operation_mode import describe
        row = {"radio": {"index": 0, "active": True}}
        for mine in (None, [], [row, row], [row] * 4, ["private-label"],
                     [{"radio": {"index": False, "active": True}}],
                     [{"radio": {"index": 1, "active": 1}}]):
            result = describe(dict(operation="mesh router", mine=mine))
            self.assertIsNone(result["configured_radios"])
            self.assertIsNone(result["qmode_matches"])
        self.assertFalse(describe(dict(operation="mesh slave", qmode="router"))["qmode_matches"])
        for data in (None, {}, dict(operation="private-label"), dict(operation="mesh ap", error="private-label")):
            self.assertEqual(describe(data), {"format_unavailable": True})
