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
        self.assertFalse(result["device_connection_verified"])
        self.assertEqual(self.writes, [("POST", PATH + "/activate", {})])
        self.assertEqual(self.calls.count(("GET", PATH)), 3)

    def test_cancel(self):
        self.data[PATH] = RUNNING
        self.stale[PATH] = dict(RUNNING, timeEnd=69)
        self.after[PATH] = dict(status="Cancel")
        first, last = self.perform(CANCEL)
        self.assertEqual(json.loads(first["content"][0]["text"])["expires_in_seconds"], 70)
        self.assertIn("wps_state_observed", str(last))
        self.assertEqual(self.writes, [("POST", PATH + "/cancel", {})])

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
