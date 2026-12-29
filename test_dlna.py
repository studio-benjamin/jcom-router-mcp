import io
import json

import dlna
from existing_change import ChangeSession
from inventory import coverage
from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, approval, call

FLAG = "--enable-device-action"
PATH = "/mediashare/dlna2"
OFF = dict(active=False, name="private-label", scanInterval=60, networkFolder=[{"path": "private-label"}])
ON = dict(OFF, active=True)


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data["/gateway/about"]["serialNo"] = "private-label"
        self.data[PATH] = OFF
        self.after[PATH] = ON
        self.reject = False

    def transport(self, req, timeout):
        response = super().transport(req, timeout)
        if self.reject and req.get_method() == "POST" and req.full_url.endswith("/scan"):
            return io.BytesIO(json.dumps(self.reject).encode())
        return response

    def perform(self, kind=dlna.ENABLE, **extra):
        return self.launch(MCP + [ENABLE, FLAG, kind], call("preview_router_setting", dict(kind=kind, **extra)),
                           approval(), approval())

    def test_enable_once(self):
        first, second, replay = self.perform()
        preview = json.loads(first["content"][0]["text"])
        self.assertEqual(preview["before"], {"active": False, "folder_count": 1})
        self.assertEqual(preview["expires_in_seconds"], 30)
        result = json.loads(second["content"][0]["text"])
        self.assertEqual(result["status"], "applied_readback_verified")
        self.assertFalse(result["write_verified_on_device"])
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("PUT", PATH, ON)])
        self.assertEqual(self.calls.count(("GET", PATH)), 3)

    def test_disable_cli(self):
        self.data[PATH], self.after[PATH] = ON, OFF
        args = ["apply-setting", dlna.DISABLE, *ROUTER]
        for flags in ([], [ENABLE, FLAG, dlna.DISABLE], [FLAG, dlna.DISABLE, "--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        for flags in ([], [FLAG, dlna.ENABLE], [FLAG, dlna.DISABLE, "--http"]):
            self.assertNotEqual(self.launch(args + [ENABLE, "--confirm"] + flags)[0], 0)
        self.assertFalse(self.writes)
        self.assertEqual(self.launch(args + [ENABLE, FLAG, dlna.DISABLE, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("PUT", PATH, OFF)])
        self.check_mcp(dict(kind=dlna.DISABLE), device_action=True)

    def test_scan_only_when_enabled(self):
        self.assertTrue(self.perform(dlna.SCAN)[0]["isError"])
        self.assertFalse(self.writes)
        self.data[PATH] = ON
        _, reply, replay = self.perform(dlna.SCAN)
        result = json.loads(reply["content"][0]["text"])
        self.assertEqual(result["status"], "dlna_scan_response_received")
        self.assertFalse(result["scan_verified"])
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("POST", PATH + "/scan", {})])
        self.check_cli(dict(kind=dlna.SCAN), device_action=True, status="dlna_scan_response_received")

    def test_refuse_unknown_forms_and_extra_input(self):
        self.assertTrue(self.perform(dlna.DISABLE)[0]["isError"])
        self.assertTrue(self.perform(active=True)[0]["isError"])
        for form in (dict(OFF, active=0), dict(OFF, scanInterval=True), dict(OFF, networkFolder=[]),
                     dict(OFF, networkFolder=[None]), dict(OFF, name=""), dict(OFF, extra="private-label")):
            self.data[PATH] = form
            self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_stale_share(self):
        self.stale[PATH] = dict(OFF, networkFolder=["another"])
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_drift_timeout_or_lost_readback(self):
        for self.fail_write, value in ((False, dict(ON, scanInterval=30)), (False, None), (True, ON)):
            self.writes.clear()
            self.after[PATH] = value
            code, result = self.launch(["apply-setting", dlna.ENABLE, *ROUTER, ENABLE, FLAG, dlna.ENABLE, "--confirm"])
            self.assertNotEqual(code, 0)
            self.assertEqual(result["status"], "write_outcome_uncertain")
            self.assertEqual(len(self.writes), 1)

    def test_rejected_scan(self):
        self.data[PATH] = ON
        for self.reject in ({"error": "private-label"}, {"errorCode": 1, "success": True}):
            self.writes.clear()
            result = json.loads(self.perform(dlna.SCAN)[1]["content"][0]["text"])
            self.assertEqual(result["status"], "write_outcome_uncertain")
            self.assertFalse(result["scan_verified"])
            self.assertEqual(len(self.writes), 1)

    def test_ticket_privacy_and_inventory(self):
        session = ChangeSession(device_action=dlna.ENABLE)
        result = session.evaluate(lambda path, **kw: self.data[path], {"kind": dlna.ENABLE}, "2.1.5",
                                  about=self.data["/gateway/about"], username="private-label")
        self.assertNotIn("private-label", repr((session.pending, result)))
        ops = {row["name"]: row["status"] for row in coverage("mediashare")["operations"]}
        self.assertEqual(ops["dlna_update"], "experimental_change")
        self.assertEqual(ops["dlna_scan"], "experimental_action")
