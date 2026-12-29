import io
import json
from unittest.mock import Mock

from existing_change import ChangeSession
from inventory import coverage
from test_existing_change import MockRouterCase, MCP, ENABLE, ROUTER, call, approval
from wps import START, CANCEL

PATH = "/wifi/wps"
PRIMARY = "/wifi/0/ssid/0"
RUNNING = dict(status="In Progress", timeEnd=70, pin="private-label")


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data.update({PATH: dict(status="Cancel", pin="private-label"),
                          "/wifi": dict(interfaces=["2.4g", "5g"]), "/wifi/bandsteering": {},
                          "/wifi/0/radio": dict(active=True), "/wifi/1/radio": dict(active=False),
                          PRIMARY: dict(active=True, hiddenSSID=False,
                                        security=dict(type="WPA2-PSK", personal="private-label")),
                          "/wifi/1/ssid/0": dict(active=False)})

    def transport(self, req, timeout):
        response = super().transport(req, timeout)
        if req.full_url.endswith("/wps/activate"):
            if hasattr(self, "mixed_reply"):
                return io.BytesIO(json.dumps(self.mixed_reply).encode())
            if getattr(self, "reject", False):
                return io.BytesIO(b'{"success":false}')
            return io.BytesIO(b'{"location":"https://example.invalid/private-label","maxRetry":20}')
        return response

    def perform(self, kind, **extra):
        return self.launch(MCP + [ENABLE], call("preview_router_setting", dict(kind=kind, **extra)), approval())

    def test_primary_screen(self):
        self.data[PATH] = RUNNING
        result, = self.launch(MCP, call("read_router_screen", {"screen": "PRIMARYWIRELESS"}))
        panel = json.loads(result["content"][0]["text"])["panels"]["wps_get"]
        self.assertEqual(panel, dict(status="in_progress", seconds_remaining=70))
        self.assertFalse(self.writes)

    def test_start(self):
        self.after[PATH] = RUNNING
        first, last = self.perform(START)
        self.assertIn("2.4g", str(first))
        result = json.loads(last["content"][0]["text"])
        self.assertEqual(result["status"], "wps_state_observed")
        self.assertTrue(result["settings_match"])
        self.assertFalse(result["device_connection_verified"])
        self.assertEqual(self.writes, [("POST", PATH + "/activate", {})])
        self.assertEqual(self.calls.count(("GET", PATH)), 3)

    def test_start_config_drift(self):
        self.after[PATH] = RUNNING
        self.after[PRIMARY] = dict(self.data[PRIMARY], name="changed")
        _, last = self.perform(START)
        result = json.loads(last["content"][0]["text"])
        self.assertEqual(result["readback"]["status"], "in_progress")
        self.assertIs(result["settings_match"], False)
        self.assertEqual(result["status"], "wps_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)

    def test_cli_missing_config_after_start(self):
        self.after[PATH] = RUNNING
        self.after[PRIMARY] = None
        code, result = self.launch(["apply-setting", START, *ROUTER, ENABLE, "--confirm"])
        self.assertEqual((code, result["status"]), (1, "wps_outcome_uncertain"))
        self.assertIsNone(result["settings_match"])
        self.assertEqual(len(self.writes), 1)

    def test_error_before_start(self):
        for path in (PATH, "/wifi/0/radio"):
            original = self.data[path]
            self.data[path] = dict(original, errorCode=1)
            self.assertTrue(self.perform(START)[0]["isError"])
            self.data[path] = original
        self.assertFalse(self.writes)

    def test_mixed_reply(self):
        self.mixed_reply = dict(success=True, failure="private-label")
        self.after[PATH] = RUNNING
        self.assertIn("wps_outcome_uncertain", str(self.perform(START)[1]))
        self.assertEqual(len(self.writes), 1)

    def test_cancel(self):
        self.data[PATH] = RUNNING
        self.stale[PATH] = dict(RUNNING, timeEnd=69)
        self.after[PATH] = dict(status="Cancel")
        first, last = self.perform(CANCEL)
        self.assertEqual(json.loads(first["content"][0]["text"])["expires_in_seconds"], 70)
        self.assertIn("wps_state_observed", str(last))
        self.assertEqual(self.writes, [("POST", PATH + "/cancel", {})])
        self.check_cli(dict(kind=CANCEL), status="wps_state_observed")

    def test_cancel_reset_timer(self):
        self.data[PATH] = RUNNING
        self.stale[PATH] = dict(RUNNING, timeEnd=120)
        self.assertTrue(self.perform(CANCEL)[1]["isError"])
        self.assertFalse(self.writes)

    def test_cli_defaults_and_timeout(self):
        args = ["apply-setting", START, *ROUTER]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.fail_write = True
        self.after[PATH] = None
        code, data = self.launch(args + [ENABLE, "--confirm"])
        self.assertEqual((code, data["status"]), (1, "wps_outcome_uncertain"))
        self.assertEqual(len(self.writes), 1)

    def test_reject_bad_inputs(self):
        self.assertTrue(self.perform(START, pin="1234")[0]["isError"])
        self.assertTrue(self.perform(CANCEL)[0]["isError"])
        for status in (RUNNING, {"status": "private-label"}, {}):
            self.data[PATH] = status
            self.assertTrue(self.perform(START)[0]["isError"])
        self.data[PATH] = dict(RUNNING, timeEnd=True)
        self.assertTrue(self.perform(CANCEL)[0]["isError"])
        self.assertFalse(self.writes)

    def test_ineligible(self):
        original = self.data[PRIMARY]
        for patch in (dict(active=False), dict(hiddenSSID=True), dict(security={"type": "NONE"}),
                      dict(security={"type": "WPA3-SAE"}), dict(security=None)):
            self.data[PRIMARY] = dict(original, **patch)
            self.assertTrue(self.perform(START)[0]["isError"])
        self.assertFalse(self.writes)

    def test_changed_ssid(self):
        self.stale[PRIMARY] = dict(self.data[PRIMARY], name="changed")
        self.assertTrue(self.perform(START)[1]["isError"])
        self.assertFalse(self.writes)

    def test_ticket_and_inventory(self):
        session = ChangeSession()
        session.evaluate(Mock(side_effect=lambda path, **kw: self.data[path]), dict(kind=START), "2.1.5")
        self.assertNotIn("private-label", repr(vars(session.pending[3])))
        ops = {row["name"]: row["status"] for row in coverage("wifi")["operations"]}
        self.assertEqual(ops["wps_activate"], "experimental_action")
        self.assertEqual(ops["wps_cancel"], "experimental_action")
        self.assertEqual(ops["wps_activate_device_pin"], "unverified")

    def readiness(self):
        result, = self.launch(MCP, call("read_router_screen", dict(screen="PRIMARYWIRELESS", wps_readiness=True)))
        self.assertFalse(self.writes)
        return json.loads(result["content"][0]["text"])["panels"]["wps_readiness"]

    def test_air_mode_preflight_matches_start(self):
        for mode, expected in ((3, "wlan_restricted"), (True, "air_mode_unknown"),
                               ("private-label", "air_mode_unknown")):
            self.data["/wifi/0/radio"] = dict(active=True, olsWifi=dict(airMode=mode))
            panel = self.readiness()
            self.assertEqual(panel["bands"][0]["condition"], expected)
            self.assertFalse(panel["start_conditions_met"])
            self.assertTrue(self.perform(START)[0]["isError"])
        self.assertFalse(self.writes)

    def test_cli_restricted_second_band_blocks_start(self):
        self.data["/wifi/1/radio"] = dict(active=True, olsWifi=dict(airMode=2))
        code, _ = self.launch(["apply-setting", START, *ROUTER, ENABLE, "--confirm"])
        self.assertNotEqual(code, 0)
        self.assertFalse(self.writes)

    def test_air_mode_change_after_start_no_retry(self):
        self.data["/wifi/0/radio"] = dict(active=True, olsWifi=dict(airMode=2))
        self.after["/wifi/0/radio"] = dict(active=True, olsWifi=dict(airMode=3))
        self.after[PATH] = RUNNING
        _, last = self.perform(START)
        self.assertIn("wps_outcome_uncertain", str(last))
        self.assertEqual(self.writes, [("POST", PATH + "/activate", {})])

    def test_cancel_does_not_depend_on_air_mode(self):
        self.data[PATH] = RUNNING
        self.data["/wifi/0/radio"] = dict(active=True, olsWifi=dict(airMode=3))
        self.after[PATH] = dict(status="Cancel")
        self.assertIn("wps_state_observed", str(self.perform(CANCEL)[1]))
        self.assertNotIn(("GET", "/wifi/0/radio"), self.calls)
        self.assertEqual(self.writes, [("POST", PATH + "/cancel", {})])

    def test_readiness_cli(self):
        code, report = self.launch(["screen", "PRIMARYWIRELESS", *ROUTER, "--wps-readiness"])
        self.assertEqual(code, 0)
        panel = report["panels"]["wps_readiness"]
        self.assertTrue(panel["start_conditions_met"])
        self.assertEqual([r["condition"] for r in panel["bands"]], ["eligible", "radio_off"])
        for path in (PATH, "/wifi", PRIMARY, "/wifi/0/radio", "/wifi/1/radio"):
            self.assertEqual(self.calls.count(("GET", path)), 1)
        self.assertFalse(self.writes)

    def test_blockers_and_unknown(self):
        self.data["/wifi/1/radio"] = dict(active=True)
        for patch, reason in ((dict(hiddenSSID=True), "hidden"), (dict(active=False), "ssid_off"),
                              (dict(security={"type": "NONE"}), "unsupported_security"),
                              (dict(security=None), "security_unknown"), (dict(hiddenSSID=None), "visibility_unknown"),
                              (dict(success=False), "ssid_unknown")):
            self.data["/wifi/1/ssid/0"] = dict(self.data[PRIMARY], **patch)
            report = self.readiness()
            self.assertEqual(report["bands"][1]["condition"], reason)
            self.assertEqual(report["start_conditions_met"], reason == "ssid_off")
        self.data["/wifi/1/radio"] = dict(active=True, success=False)
        self.assertEqual(self.readiness()["bands"][1]["condition"], "radio_unknown")
        self.assertTrue(self.perform(START)[0]["isError"])
        self.assertFalse(self.writes)

    def test_running_or_failed_query_never_ready(self):
        for data in (RUNNING, dict(status="Cancel", success=False)):
            self.data[PATH] = data
            self.assertFalse(self.readiness()["start_conditions_met"])
            self.assertTrue(self.perform(START)[0]["isError"])
        self.assertFalse(self.writes)

    def test_bad_readiness_options_before_login(self):
        for args in (dict(screen="PRIMARYWIRELESS", wps_readiness=1),
                     dict(screen="PRIMARYWIRELESS", wps_readiness=True, interface_id=0, ssid_index=0),
                     dict(screen="REPORTS", wps_readiness=True)):
            reply, = self.launch(MCP, call("read_router_screen", args))
            self.assertTrue(reply["isError"])
        self.assertFalse(self.calls)

    def test_rejection_despite_matching_state(self):
        self.reject = True
        self.after[PATH] = RUNNING
        self.assertIn("wps_outcome_uncertain", str(self.perform(START)[1]))
        self.assertEqual(len(self.writes), 1)
