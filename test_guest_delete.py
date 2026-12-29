import json

from existing_change import ChangeSession
from guest_delete import KIND
from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, approval, call
from test_wireless import BANDS, GUEST, MAIN, PATH

FLAG = "--enable-device-action"
TARGET = PATH + "/1"
ACL = TARGET + "/accessControl"
OTHER = "/wifi/1/ssid"
EMPTY = dict(active=False, allow=False, maxRules=8, rules=[])
DELETE = dict(kind=KIND, interface_id=0, ssid_index=1)


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data["/gateway/about"]["serialNo"] = "private-label"
        self.data.update({"/wifi": BANDS, PATH: [MAIN, GUEST], OTHER: [MAIN], TARGET: GUEST, ACL: EMPTY})
        self.after[PATH] = [MAIN]

    def perform(self, change=DELETE):
        return self.launch(MCP + [ENABLE, FLAG, KIND], call("preview_router_setting", change),
                           approval(), approval())

    def test_one_delete(self):
        preview, reply, replay = self.perform()
        first = json.loads(preview["content"][0]["text"])
        self.assertEqual(first["expires_in_seconds"], 30)
        self.assertEqual(first["after_proposed"]["guest_count"], 0)
        self.assertEqual(json.loads(reply["content"][0]["text"])["status"], "applied_readback_verified")
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("DELETE", TARGET, {})])
        for path in (PATH, OTHER):
            self.assertEqual(self.calls.count(("GET", path)), 3)
        self.assertEqual(self.calls.count(("GET", TARGET)), 2)

    def test_cli_permissions(self):
        args = ["apply-setting", KIND, *ROUTER, "--interface-id", "0", "--ssid-index", "1"]
        for flags in ([], [ENABLE, FLAG, KIND], [FLAG, KIND, "--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        for flags in ([], [FLAG, "reset_wifi_defaults"], [FLAG, KIND, "--http"]):
            self.assertNotEqual(self.launch(args + [ENABLE, "--confirm"] + flags)[0], 0)
        self.assertFalse(self.writes)
        self.assertEqual(self.launch(args + [ENABLE, FLAG, KIND, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("DELETE", TARGET, {})])

    def test_target_validation(self):
        for bad in (dict(DELETE, ssid_index=0), dict(DELETE, ssid_index=True), dict(DELETE, interface_id=2),
                    dict(DELETE, interface_id=1), dict(DELETE, active=False)):
            self.assertTrue(self.perform(bad)[0]["isError"])
        for path, value in ((PATH, [GUEST]), (PATH, [MAIN, GUEST, GUEST]), (PATH, [MAIN, dict(GUEST, active=True)]),
                            (PATH, [MAIN, dict(GUEST, type="primary")]), (TARGET, dict(GUEST, name="different")),
                            (TARGET, dict(GUEST, security={"type": "NONE"})),
                            (TARGET, dict(GUEST, active=True)), (TARGET, dict(GUEST, index=True)),
                            (ACL, dict(EMPTY, active=True)), (ACL, dict(EMPTY, rules=[{"id": 1}]))):
            original, self.data[path] = self.data[path], value
            self.assertTrue(self.perform()[0]["isError"])
            self.data[path] = original
        self.assertFalse(self.writes)

    def test_stale_approval(self):
        for path, value in ((OTHER, [MAIN, GUEST]), (TARGET, dict(GUEST, password="changed")),
                            (ACL, dict(EMPTY, allow=True))):
            self.calls.clear()
            self.stale = {path: value}
            self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_uncertain_even_on_lost_response(self):
        for self.fail_write, other in ((True, [MAIN]), (False, None), (False, [MAIN, GUEST])):
            self.writes.clear()
            self.after[OTHER] = other
            result = json.loads(self.perform()[1]["content"][0]["text"])
            self.assertEqual(result["status"], "write_outcome_uncertain")
            self.assertIsNone(result["changes_applied"])
            self.assertEqual(len(self.writes), 1)

    def test_secrets_not_retained(self):
        session = ChangeSession(device_action=KIND)
        value = session.evaluate(lambda path, **kw: self.data[path], DELETE, "2.1.5",
                                 about=self.data["/gateway/about"], username="private-label")
        self.assertNotIn("private-label", repr((session.pending, value)))
