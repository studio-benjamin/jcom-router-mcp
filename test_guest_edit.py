import json

from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, approval, call
from test_guest_delete import FLAG, TARGET, OTHER, ACL, EMPTY
from test_wireless import BANDS, MAIN, PATH

ROW = dict(type="guest", index=1, active=False, name="private-label", hiddenSSID=False,
           APIsolate=False, internetOnly=False, security=dict(type="NONE", personal=None, enterprise=None))
CHANGE = dict(kind="set_guest_hidden", interface_id=0, ssid_index=1, active=True)


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data["/gateway/about"]["serialNo"] = "private-label"
        self.data.update({"/wifi": BANDS, PATH: [MAIN, ROW], OTHER: [MAIN], TARGET: ROW, ACL: EMPTY})
        self.expected = dict(ROW, hiddenSSID=True)
        self.after.update({PATH: [MAIN, self.expected], TARGET: self.expected})

    def perform(self, change=CHANGE):
        replies = self.launch(MCP + [ENABLE, FLAG, change["kind"]],
                              call("preview_router_setting", change), approval(), approval())
        self.assertNotIn("private-label", json.dumps(replies))
        self.assertTrue(replies[2]["isError"])
        return replies[:2]

    def test_single_put(self):
        first, reply = self.perform()
        self.assertEqual(json.loads(first["content"][0]["text"])["after_proposed"],
                         dict(active=False, hiddenSSID=True))
        self.assertEqual(json.loads(reply["content"][0]["text"])["status"], "applied_readback_verified")
        self.assertEqual(self.writes, [("PUT", TARGET, self.expected)])

    def test_cli_isolation(self):
        kind = "set_guest_isolation"
        args = ["apply-setting", kind, *ROUTER, "--interface-id", "0", "--ssid-index", "1", "--active", "on"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertNotEqual(self.launch(args + [ENABLE, "--confirm"])[0], 0)
        self.assertFalse(self.writes)
        body = dict(ROW, APIsolate=True)
        self.after.update({PATH: [MAIN, body], TARGET: body})
        self.assertEqual(self.launch(args + [ENABLE, FLAG, kind, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("PUT", TARGET, body)])

    def test_reject_unknown_or_protected(self):
        for override in (dict(active=True), dict(type="primary"), dict(password="private-label"),
                         dict(security=dict(type="WPA2-PSK")), dict(hiddenSSID=True), dict(APIsolate=0),
                         dict(security=dict(ROW["security"], personal=dict(password="private-label")))):
            row = dict(ROW, **override)
            self.data.update({PATH: [MAIN, row], TARGET: row})
            self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_stale(self):
        row = dict(ROW, name="changed")
        self.stale.update({PATH: [MAIN, row], TARGET: row})
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_uncertain_response(self):
        self.fail_write = True
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.calls.count(("GET", TARGET)), 3)

    def test_other_band_changed(self):
        self.after[OTHER] = [dict(MAIN, active=False)]
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)
