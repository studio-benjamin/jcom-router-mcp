import io
import json

from existing_change import ChangeSession
from inventory import coverage
from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, approval, call
from usb_eject import KIND

FLAG = "--enable-device-action"
PATH = "/mediashare/usb"
FIRST = dict(id=0, name="private-label", busy=False, serial="private-label")
OTHER = dict(id=2, name="another")
CHANGE = dict(kind=KIND, usb_id=0)
WRITE = ("POST", PATH + "/remove", {"usbs": [{"id": 0, "name": "private-label"}]})


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data["/gateway/about"]["serialNo"] = "private-label"
        self.data[PATH] = {"usbs": [FIRST, OTHER]}
        self.after[PATH] = {"usbs": [OTHER]}
        self.reject = False

    def transport(self, req, timeout):
        reply = super().transport(req, timeout)
        if self.reject and req.full_url.endswith("/remove"):
            return io.BytesIO(json.dumps(self.reject).encode())
        return reply

    def perform(self, change=CHANGE):
        return self.launch(MCP + [ENABLE, FLAG, KIND], call("preview_router_setting", change),
                           approval(), approval())

    def test_read(self):
        code, result = self.launch(["get", "usb_get", *ROUTER])
        self.assertEqual(code, 0)
        self.assertEqual(result["settings"], {"device_count": 2, "usb_ids": [0, 2]})
        self.data[PATH] = [FIRST, FIRST]
        reply, = self.launch(MCP, call("read_router_configuration", {"operation": "usb_get"}))
        self.assertEqual(json.loads(reply["content"][0]["text"])["settings"], {"format_unavailable": True})
        self.assertFalse(self.writes)

    def test_mcp_single_use(self):
        first, second, replay = self.perform()
        self.assertEqual(json.loads(first["content"][0]["text"])["expires_in_seconds"], 30)
        result = json.loads(second["content"][0]["text"])
        self.assertEqual(result["status"], "usb_removal_observed")
        self.assertFalse(result["safe_to_unplug_verified"])
        self.assertFalse(result["write_verified_on_device"])
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [WRITE])
        self.assertEqual(self.calls.count(("GET", PATH)), 3)

    def test_cli(self):
        self.data[PATH], self.after[PATH] = [FIRST], []
        args = ["apply-setting", KIND, *ROUTER, "--usb-id", "0"]
        for flags in ([], [ENABLE, FLAG, KIND], [FLAG, KIND, "--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        for flags in ([], [FLAG, "scan_dlna"], [FLAG, KIND, "--http"]):
            self.assertNotEqual(self.launch(args + [ENABLE, "--confirm"] + flags)[0], 0)
        self.assertFalse(self.writes)
        self.assertEqual(self.launch(args + [ENABLE, FLAG, KIND, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [WRITE])

    def test_refuse_unknown_or_busy(self):
        for change in (dict(kind=KIND), dict(CHANGE, usb_id=False), dict(CHANGE, usb_id=1),
                       dict(CHANGE, usb_id=-1), dict(CHANGE, name="private-label")):
            self.assertTrue(self.perform(change)[0]["isError"])
        for data in ([FIRST, FIRST], [dict(FIRST, busy=True)], [dict(FIRST, inUse=True)],
                     [dict(FIRST, removing=True)], [dict(FIRST, name="")], [dict(FIRST, id=False)],
                     {"usbs": [FIRST], "success": False}, [], {}):
            self.data[PATH] = data
            self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_changed_identity(self):
        self.stale[PATH] = {"usbs": [dict(FIRST, serial="changed"), OTHER]}
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_no_retry(self):
        for self.reject, self.fail_write, rows in (({"error": "private-label"}, False, [OTHER]),
                                                    ({"success": True, "failure": True}, False, [OTHER]),
                                                    (False, True, [OTHER]),
                                                    (False, False, []), (False, False, None),
                                                    (False, False, [dict(OTHER, name="changed")])):
            self.writes.clear()
            self.after[PATH] = None if rows is None else {"usbs": rows}
            result = json.loads(self.perform()[1]["content"][0]["text"])
            self.assertEqual(result["status"], "write_outcome_uncertain")
            self.assertIsNone(result["changes_applied"])
            self.assertEqual(self.writes, [WRITE])

    def test_ticket_privacy(self):
        session = ChangeSession(device_action=KIND)
        preview = session.evaluate(lambda path, **kw: self.data[path], CHANGE, "2.1.5",
                                   about=self.data["/gateway/about"], username="private-label")
        self.assertNotIn("private-label", repr((session.pending, preview)))
        ops = {row["name"]: row["status"] for row in coverage("mediashare")["operations"]}
        self.assertEqual(ops["usb_remove"], "experimental_action")
        self.assertEqual(ops["printer_remove"], "unverified")
