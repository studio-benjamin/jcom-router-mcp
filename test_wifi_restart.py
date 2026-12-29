import json
from unittest.mock import Mock

from existing_change import ChangeSession
from inventory import coverage
from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, approval, call

ONE = dict(kind="restart_wifi_interface", interface_id=1)
ALL = dict(kind="restart_wifi_all")
BANDS = {"interfaces": ["2.4g", "5g"]}
MODE = {"operation": "router"}
WPS = {"status": "Cancel"}
RADIO = {"active": True, "basic": {"channel": {"set": "auto"}}}
SSIDS = [{"type": "primary", "index": 0, "active": True, "name": "private-label"}]


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data.update({"/wifi": BANDS, "/network/qmode": MODE, "/wifi/wps": WPS})
        for i in range(2):
            self.data[f"/wifi/{i}/radio"] = RADIO
            self.data[f"/wifi/{i}/ssid"] = SSIDS

    def run_action(self, change=ONE):
        return self.launch(MCP + [ENABLE], call("preview_router_setting", change), approval(), approval())

    def test_mixed_router_state_blocks_write(self):
        for extra in (dict(connection={"password": "private-label"}), dict(mine=[]), dict(qmode="extender")):
            self.data["/network/qmode"] = dict(operation="router", **extra)
            self.assertTrue(self.run_action(ALL)[0]["isError"])
        self.assertFalse(self.writes)

    def test_single_mcp(self):
        first, second, replay = self.run_action()
        preview = json.loads(first["content"][0]["text"])
        self.assertEqual(preview["expires_in_seconds"], 30)
        self.assertEqual(preview["after_proposed"]["restart_interfaces"],
                         [dict(interface_id=1, band="5g", active=True)])
        value = json.loads(second["content"][0]["text"])
        self.assertEqual(value["status"], "wifi_restart_response_received")
        self.assertFalse(value["restart_verified"])
        self.assertTrue(value["settings_match"])
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("POST", "/wifi/1/restart", {})])
        self.assertEqual(self.calls.count(("GET", "/wifi/0/ssid")), 3)

    def test_all_cli_one_request_only(self):
        args = ["apply-setting", ALL["kind"], *ROUTER]
        for flags in ([], [ENABLE], ["--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        code, result = self.launch(args + [ENABLE, "--confirm"])
        self.assertEqual(code, 0)
        self.assertFalse(result["restart_verified"])
        self.assertEqual(len(result["after_proposed"]["restart_interfaces"]), 2)
        self.assertEqual(self.writes, [("POST", "/wifi/all/restart", {})])

    def test_invalid_selection(self):
        for args in (dict(ALL, interface_id=1), dict(ONE, interface_id=True), dict(ONE, interface_id=2),
                     dict(ONE, active=True), dict(kind=ONE["kind"]), dict(ALL, path="/gateway/reboot")):
            self.assertTrue(self.run_action(args)[0]["isError"])
        self.assertFalse(self.writes)

    def test_stale_other_band_blocks(self):
        self.stale["/wifi/0/ssid"] = [dict(SSIDS[0], name="replacement")]
        self.assertTrue(self.run_action()[1]["isError"])
        self.assertFalse(self.writes)

    def test_reject_wps_mode_disabled_or_unknown(self):
        for key, value in (("/wifi/wps", {"status": "In Progress"}), ("/wifi/wps", {}),
                           ("/network/qmode", {"operation": "bridge"}), ("/wifi/1/radio", {"active": False}),
                           ("/wifi/1/ssid", []), ("/gateway/about", {"modelName": "HGJ310V4", "software": {"version": "2.1.6"}}),
                           ("/gateway/users/login", {"accessToken": "fake-token", "readOnly": True})):
            old, self.data[key] = self.data[key], value
            self.assertTrue(self.run_action()[0]["isError"])
            self.data[key] = old
        self.assertFalse(self.writes)

    def test_unconfirmed(self):
        for args, action in ((MCP, approval()), (MCP + [ENABLE], approval(confirm=False))):
            _, reply = self.launch(args, call("preview_router_setting", ALL), action)
            self.assertTrue(reply["isError"])
        self.assertFalse(self.writes)

    def test_timeout_does_not_imply_restart(self):
        self.fail_write = True
        code, value = self.launch(["apply-setting", ONE["kind"], *ROUTER, "--interface-id", "1", ENABLE, "--confirm"])
        self.assertNotEqual(code, 0)
        self.assertEqual(value["status"], "wifi_restart_uncertain")
        self.assertTrue(value["settings_match"])
        self.assertFalse(value["write_response_received"])
        self.assertFalse(value["restart_verified"])
        self.assertEqual(len(self.writes), 1)

    def test_unavailable_readback(self):
        self.after["/wifi"] = None
        result = json.loads(self.run_action()[1]["content"][0]["text"])
        self.assertIsNone(result["settings_match"])
        self.assertEqual(result["status"], "wifi_restart_uncertain")
        self.assertEqual(len(self.writes), 1)

    def test_readback_drift(self):
        self.after["/wifi/1/radio"] = dict(RADIO, active=False)
        result = json.loads(self.run_action()[1]["content"][0]["text"])
        self.assertFalse(result["settings_match"])
        self.assertEqual(result["status"], "wifi_restart_uncertain")
        self.assertEqual(len(self.writes), 1)

    def test_approval_redaction(self):
        request = Mock(side_effect=[BANDS, MODE, WPS, RADIO, SSIDS, RADIO, SSIDS])
        session = ChangeSession()
        result = session.evaluate(request, ALL, "2.1.5")
        self.assertNotIn("private-label", repr((result, vars(session.pending[3]))))

    def test_coverage(self):
        ops = {r["name"]: r["status"] for r in coverage("wifi")["operations"]}
        self.assertEqual(ops["restart"], "experimental_action")
        self.assertEqual(ops["restartAll"], "experimental_action")
        self.assertEqual(ops["restartIfList"], "unverified")
        self.assertEqual(ops["reset_default"], "experimental_action")
