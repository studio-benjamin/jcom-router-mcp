import io
import json
from unittest.mock import patch

from inventory import coverage
from test_existing_change import MockRouterCase, MCP, ENABLE, ROUTER, approval, call

RADIO = "/wifi/0/radio"
SCAN = "/wifi/0/scan"
RESULT = "/wifi/0/scanResult"
CHANGE = dict(kind="measure_wifi_channels", interface_id=0)
SCREEN = dict(screen="ADVANCED_SETTING", interface_id=0)


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data["/wifi"] = {"interfaces": ["2.4g"]}
        self.data[RADIO] = {"active": True}
        self.data[RESULT] = [dict(channel=c, ssid="private-label", bssid="private-label", rssi=-60)
                             for c in (6, 1, 6)]
        self.reply = {"scanRejected": False, "retryAfter": 0}
        self.http_status = 200

    def transport(self, req, timeout):
        response = super().transport(req, timeout)
        if req.full_url.endswith(SCAN):
            return io.BytesIO(json.dumps(self.reply).encode())
        if req.full_url.endswith(RESULT):
            response.status = self.http_status
        return response

    def perform(self, change=CHANGE):
        return self.launch(MCP + [ENABLE], call("preview_router_setting", change), approval())

    def test_shared_result_only(self):
        reply, = self.launch(MCP, call("read_router_screen", SCREEN))
        data = json.loads(reply["content"][0]["text"])["panels"]["scan_result"]
        self.assertEqual(data["channel_counts"], [{"channel": 1, "count": 1}, {"channel": 6, "count": 2}])
        self.assertFalse(data["freshness_verified"])
        self.assertNotIn("rssi", str(reply))
        self.assertFalse(self.writes)

    def test_cli_optional_read(self):
        args = ["screen", "ADVANCED_SETTING", *ROUTER]
        self.launch(args)
        self.assertNotIn(("GET", RESULT), self.calls)
        code, result = self.launch(args + ["--interface-id", "0"])
        self.assertEqual(code, 0)
        self.assertEqual(result["panels"]["scan_result"]["entry_count"], 3)
        self.assertFalse(self.writes)

    def test_approved(self):
        self.reply["retryAfter"] = 2
        with patch("channel_usage.time.sleep") as sleep:
            first, last = self.perform()
            sleep.assert_called_once_with(2)
        self.assertIn("preview_only", str(first))
        data = json.loads(last["content"][0]["text"])
        self.assertEqual(data["status"], "shared_result_received")
        self.assertFalse(data["changes_applied"])
        self.assertFalse(data["shared_result"]["freshness_verified"])
        self.assertEqual(self.writes, [("POST", SCAN, {})])
        self.assertEqual(self.calls.count(("GET", RESULT)), 1)

    def test_cli_preview_and_rejected(self):
        args = ["apply-setting", CHANGE["kind"], "--interface-id", "0", *ROUTER]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.reply = {"scanRejected": True}
        code, result = self.launch(args + [ENABLE, "--confirm"])
        self.assertEqual((code, result["status"]), (1, "measurement_rejected"))
        self.assertNotIn(("GET", RESULT), self.calls)
        self.assertEqual(len(self.writes), 1)

    def test_bad_wait_no_retry(self):
        for delay in (True, -1, 11, None):
            self.writes.clear()
            self.reply["retryAfter"] = delay
            self.assertIn("measurement_uncertain", str(self.perform()[1]))
            self.assertEqual(len(self.writes), 1)
        self.assertNotIn(("GET", RESULT), self.calls)

    def test_timeout(self):
        self.fail_write = True
        self.assertIn("measurement_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)
        self.assertNotIn(("GET", RESULT), self.calls)

    def test_pending_is_not_success(self):
        self.http_status = 202
        self.assertIn("measurement_uncertain", str(self.perform()[1]))
        self.assertEqual(self.calls.count(("GET", RESULT)), 1)
        self.assertEqual(len(self.writes), 1)

    def test_invalid_and_stale(self):
        for change in (dict(CHANGE, interface_id=True), dict(CHANGE, interface_id=1), dict(CHANGE, ssid="x")):
            self.assertTrue(self.perform(change)[0]["isError"])
        self.stale[RADIO] = {"active": False}
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_bad_read(self):
        self.data[RESULT] = [{"channel": True}]
        result, = self.launch(MCP, call("read_router_screen", SCREEN))
        self.assertIn("scan_result", json.loads(result["content"][0]["text"])["unavailable"])
        for args in (dict(SCREEN, interface_id=True), dict(SCREEN, screen="REPORTS"), dict(SCREEN, period="today")):
            reply, = self.launch(MCP, call("read_router_screen", args))
            self.assertTrue(reply["isError"])

    def test_catalog(self):
        ops = {row["name"]: row["status"] for row in coverage("wifi")["operations"]}
        self.assertEqual(ops["scan"], "experimental_action")
        self.assertEqual(ops["scan_result"], "experimental_read")
