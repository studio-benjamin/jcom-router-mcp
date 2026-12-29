import io
import json

from existing_change import ChangeSession
from inventory import coverage
from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, approval, call
from test_wifi_restart import BANDS, MODE, WPS, RADIO, SSIDS
from wifi_defaults import ONE, ALL, RESTORE

FLAG = "--enable-device-action"
SINGLE = dict(kind=ONE, interface_id=1)
BOTH = dict(kind=ALL)


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data["/gateway/about"]["serialNo"] = "private-label"
        self.data.update({"/wifi": BANDS, "/network/qmode": MODE, "/wifi/wps": WPS})
        for i in range(2):
            self.data[f"/wifi/{i}/radio"] = RADIO
            self.data[f"/wifi/{i}/ssid"] = SSIDS
        self.after["/wifi/1/radio"] = dict(RADIO, active=False)

    def perform(self, change=SINGLE):
        return self.launch(MCP + [ENABLE, FLAG, change["kind"]],
                           call("preview_router_setting", change), approval(), approval())

    def test_single(self):
        first, second, replay = self.perform()
        preview = json.loads(first["content"][0]["text"])
        self.assertEqual(preview["expires_in_seconds"], 30)
        self.assertEqual(preview["after_proposed"]["restore_defaults_on"], [{"interface_id": 1, "band": "5g"}])
        result = json.loads(second["content"][0]["text"])
        self.assertEqual(result["status"], "wifi_defaults_change_observed")
        self.assertFalse(result["action_verified"])
        self.assertIsNone(result["changes_applied"])
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("POST", "/wifi/1/radio/restoreDefault", {})])
        self.check_cli(SINGLE, device_action=True, status="wifi_defaults_change_observed")

    def test_defaults_identity_mismatch_or_failure_stops_readback(self):
        about = self.data["/gateway/about"]
        for change in (SINGLE, BOTH):
            for reply, same in ((dict(about, serialNo="different"), False), (None, None),
                                (dict(about, failure=True), None),
                                (dict(about, software=dict(about["software"], errorCode=1)), None)):
                self.calls.clear()
                self.writes.clear()
                self.after["/gateway/about"] = reply
                _, second, replay = self.perform(change)
                result = json.loads(second["content"][0]["text"])
                self.assertEqual(result["status"], "wifi_defaults_uncertain")
                self.assertIs(result["same_device"], same)
                self.assertIsNone(result["target_changed"])
                self.assertIsNone(result["other_settings_match"])
                self.assertEqual(self.calls.count(("GET", "/wifi")), 2)
                self.assertEqual(len(self.writes), 1)
                self.assertTrue(replay["isError"])

    def test_cli_defaults_current_ssids_only(self):
        self.data["/wifi/1/ssid"] = [*SSIDS, dict(index=2, type="guest", active=True, name="private-label")]
        code, result = self.launch(["preview-setting", ALL, *ROUTER])
        self.assertEqual(code, 0)
        self.assertEqual(result["before"]["interfaces"][1]["active_guest_indices"], [2])
        self.assertNotIn("private-label", str(result))
        self.assertFalse(result["after_proposed"]["factory_values_known"])
        self.assertFalse(self.writes)

    def test_ambiguous_primary_blocks_defaults(self):
        self.data["/wifi/1/ssid"] = [dict(SSIDS[0], type="other")]
        for change in (SINGLE, BOTH, dict(kind=RESTORE)):
            self.assertTrue(self.perform(change)[0]["isError"])
        self.assertFalse(self.writes)

    def test_error_despite_observed_change(self):
        transport = self.transport

        def mixed_reply(req, timeout):
            response = transport(req, timeout)
            if req.full_url.endswith("/radio/restoreDefault"):
                return io.BytesIO(b'{"success":true,"errorCode":1}')
            return response

        self.transport = mixed_reply
        _, second, replay = self.perform()
        result = json.loads(second["content"][0]["text"])
        self.assertTrue(result["target_changed"])
        self.assertEqual(result["status"], "wifi_defaults_uncertain")
        self.assertTrue(replay["isError"])
        self.assertEqual(len(self.writes), 1)

    def test_all_cli(self):
        args = ["apply-setting", ALL, *ROUTER]
        for flags in ([], [ENABLE, FLAG, ALL], [FLAG, ALL, "--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        for flags in ([], [FLAG, ONE], [FLAG, "factory_reset_router"], [FLAG, ALL, "--http"]):
            self.assertNotEqual(self.launch(args + [ENABLE, "--confirm"] + flags)[0], 0)
        self.assertFalse(self.writes)
        code, result = self.launch(args + [ENABLE, FLAG, ALL, "--confirm"])
        self.assertEqual(code, 0)
        self.assertTrue(result["target_changed"])
        self.assertFalse(result["write_verified_on_device"])
        self.assertEqual(self.writes, [("POST", "/wifi/resetDefault", {})])

    def test_restore_request_only(self):
        first, second, replay = self.perform(dict(kind=RESTORE))
        preview = json.loads(first["content"][0]["text"])
        self.assertFalse(preview["after_proposed"]["scope_known"])
        self.assertFalse(preview["after_proposed"]["source_known"])
        self.assertEqual(preview["expires_in_seconds"], 30)
        result = json.loads(second["content"][0]["text"])
        self.assertEqual(result["status"], "wifi_restore_change_observed")
        self.assertTrue(result["same_device"])
        self.assertFalse(result["action_verified"])
        self.assertIsNone(result["changes_applied"])
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("POST", "/wifi/restore", {})])

    def test_restore_separate_permission(self):
        args = ["apply-setting", RESTORE, *ROUTER]
        for flags in ([], [ENABLE, FLAG, RESTORE], [FLAG, RESTORE, "--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        for flags in ([], [FLAG, ALL], [FLAG, ONE], [FLAG, "restore_router_backup"], [FLAG, RESTORE, "--http"]):
            self.assertNotEqual(self.launch(args + [ENABLE, "--confirm"] + flags)[0], 0)
        self.assertTrue(self.perform(dict(kind=RESTORE, interface_id=0))[0]["isError"])
        self.assertFalse(self.writes)
        code, _ = self.launch(args + [ENABLE, FLAG, RESTORE, "--confirm"])
        self.assertEqual(code, 0)
        self.assertEqual(self.writes, [("POST", "/wifi/restore", {})])

    def test_restore_uncertain(self):
        for fail, overrides in ((True, {}), (False, {"/wifi/1/radio": RADIO}),
                                (False, {"/wifi/1/ssid": None}), (False, {"/wifi": {"interfaces": ["2.4g"]}}),
                                (False, {"/gateway/about": dict(self.data["/gateway/about"], serialNo="other")})):
            self.writes.clear()
            self.fail_write = fail
            self.after = {"/wifi/1/radio": dict(RADIO, active=False), **overrides}
            code, result = self.launch(["apply-setting", RESTORE, *ROUTER, ENABLE, FLAG, RESTORE, "--confirm"])
            self.assertNotEqual(code, 0)
            self.assertEqual(result["status"], "wifi_restore_uncertain")
            self.assertEqual(self.writes, [("POST", "/wifi/restore", {})])

    def test_restore_stale(self):
        self.stale["/wifi/0/ssid"] = [dict(SSIDS[0], name="different")]
        self.assertTrue(self.perform(dict(kind=RESTORE))[1]["isError"])
        self.assertFalse(self.writes)

    def test_bad_target(self):
        for change in (dict(BOTH, interface_id=1), dict(kind=ONE), dict(SINGLE, interface_id=True),
                       dict(SINGLE, interface_id=2), dict(SINGLE, active=True)):
            self.assertTrue(self.perform(change)[0]["isError"])
        self.data["/wifi/wps"] = {"status": "In Progress"}
        self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_other_band_stale(self):
        self.stale["/wifi/0/ssid"] = [dict(SSIDS[0], name="different")]
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_drift(self):
        for path, after in (("/wifi/0/radio", dict(RADIO, active=False)),
                            ("/wifi/1/ssid", [dict(SSIDS[0], name="different")])):
            self.writes.clear()
            self.after[path] = after
            result = json.loads(self.perform()[1]["content"][0]["text"])
            self.assertFalse(result["other_settings_match"])
            self.assertEqual(result["status"], "wifi_defaults_uncertain")
            self.assertEqual(len(self.writes), 1)
            del self.after[path]

    def test_no_change_timeout_or_missing_readback(self):
        for fail, value in ((False, RADIO), (True, dict(RADIO, active=False)), (False, None)):
            self.writes.clear()
            self.fail_write = fail
            self.after["/wifi/1/radio"] = value
            code, result = self.launch(["apply-setting", ALL, *ROUTER, ENABLE, FLAG, ALL, "--confirm"])
            self.assertNotEqual(code, 0)
            self.assertEqual(result["status"], "wifi_defaults_uncertain")
            self.assertEqual(len(self.writes), 1)

    def test_private_state(self):
        session = ChangeSession(device_action=ONE)
        result = session.evaluate(lambda path, **kw: self.data[path], SINGLE, "2.1.5",
                                  about=self.data["/gateway/about"], username="private-label")
        self.assertNotIn("private-label", repr((session.pending, result)))
        ops = {entry["name"]: entry["status"] for entry in coverage("wifi")["operations"]}
        for name in ("radio_restore_default", "reset_default"):
            self.assertEqual(ops[name], "experimental_action")
