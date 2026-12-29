import json
from unittest.mock import Mock

from inventory import coverage, read_screen
from test_existing_change import MockRouterCase, MCP, ENABLE, ROUTER, approval, call

PATH = "/wifi/0/ssid"
BANDS = {"interfaces": ["2.4g", "5g", "6g"]}
MAIN = dict(type="primary", index=0, active=True, name="private-label")
GUEST = dict(type="guest", index=1, active=False, securityType="WPA2-PSK",
             password="private-label", name="private-label")
CHANGE = dict(kind="set_guest_wifi", interface_id=0, ssid_index=1, active=True)


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data["/wifi"] = BANDS
        self.data[PATH] = [MAIN, GUEST]
        self.data["/wifi/1/ssid"] = [MAIN]

    def perform(self, change=CHANGE):
        return self.launch(MCP + [ENABLE], call("preview_router_setting", change), approval())

    def test_metadata(self):
        apis = {r["name"]: r["status"] for r in coverage("wifi")["operations"]}
        self.assertEqual({k for k, v in apis.items() if v == "experimental_read"},
                         {"ssid_get", "ssid_list_all", "radio_get", "scan_result"})
        self.assertEqual(apis["ssid_active"], "experimental_change")

    def test_guest_mcp(self):
        result, = self.launch(MCP, call("read_router_screen", {"screen": "GUESTWIRELESS"}))
        report = json.loads(result["content"][0]["text"])
        first, second = report["panels"]["ssid_list_all"]
        self.assertEqual(first["guests"], [dict(active=False, ssid_index=1, security="WPA2-PSK")])
        self.assertEqual(second["guests"], [])
        self.assertNotIn(("GET", "/wifi/2/ssid"), self.calls)
        self.assertFalse(self.writes)

    def test_primary_cli(self):
        self.data["/wifi/wps"] = {}
        self.data["/wifi/bandsteering"] = {}
        for i in range(3):
            self.data[f"/wifi/{i}/ssid/0"] = dict(MAIN, security={"type": "WPA3-SAE", "personal": "private-label"})
        panels = self.launch(["screen", "PRIMARYWIRELESS", *ROUTER])[1]["panels"]
        self.assertEqual(len(panels["ssid_get"]), 3)
        self.assertEqual(panels["ssid_get"][2]["security"], "WPA3-SAE")
        self.assertFalse(self.writes)

    def test_approval_does_not_store_credentials(self):
        from existing_change import ChangeSession
        session = ChangeSession()
        session.evaluate(Mock(side_effect=[BANDS, [MAIN, GUEST]]), CHANGE, "2.1.5")
        self.assertNotIn("private-label", repr(vars(session.pending[3])))

    def test_radio_partial(self):
        request = Mock(side_effect=[BANDS, {"active": True, "basic": {"channel": {"set": "6"},
                          "bandwidth": {"set": "private-label"}}, "advanced": {"mumimo": True}},
                          RuntimeError("private-label"), {}])
        report = read_screen(request, "ADVANCED_SETTING", firmware="2.1.5")
        self.assertEqual(report["panels"]["radio_get"], [dict(active=True, channel=6, mumimo=True,
                                                                interface_id=0, band="2.4g")])
        self.assertEqual(report["unavailable"], ["radio_get[1]", "radio_get[2]"])
        self.assertNotIn("private-label", json.dumps(report))

    def test_unsupported_firmware_or_structure(self):
        for data, version in ((BANDS, "other"), ({"interfaces": ["unknown"]}, "2.1.5"),
                              ({"interfaces": ["5g"] * 50}, "2.1.5")):
            request = Mock(return_value=data)
            report = read_screen(request, "GUESTWIRELESS", firmware=version)
            self.assertEqual(report["unavailable"], ["ssid_list_all"])
            self.assertEqual(request.call_count, 1)

    def test_enable(self):
        self.after[PATH] = [MAIN, dict(GUEST, active=True)]
        _, last = self.perform()
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("POST", PATH + "/1/active", {"active": True})])
        self.assertEqual(self.calls.count(("GET", PATH)), 3)

    def test_cli_disable(self):
        self.data[PATH] = [MAIN, dict(GUEST, active=True)]
        self.after[PATH] = [MAIN, GUEST]
        args = ["apply-setting", "set_guest_wifi", *ROUTER, "--interface-id", "0",
                "--ssid-index", "1", "--active", "off"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["changes_applied"])
        self.assertEqual(self.writes, [("POST", PATH + "/1/active", {"active": False})])

    def test_reject_non_guest_or_unprotected(self):
        for rows in ([MAIN], [MAIN, GUEST, GUEST], [dict(GUEST, type="primary")],
                     [dict(GUEST, securityType="NONE")], [dict(GUEST, securityType="unknown")]):
            self.data[PATH] = rows
            self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_reject_unexpected_inputs(self):
        for args in (dict(interface_id=2), dict(ssid_index=0), dict(ssid_index=True),
                     dict(interface_id=False), dict(active=1), dict(password="private-label")):
            self.assertTrue(self.perform(dict(CHANGE, **args))[0]["isError"])
        self.assertFalse(self.writes)

    def test_stale_hidden_change(self):
        self.stale[PATH] = [MAIN, dict(GUEST, name="changed")]
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_readback_other_change(self):
        self.after[PATH] = [dict(MAIN, active=False), dict(GUEST, active=True)]
        self.fail_write = True
        _, last = self.perform()
        self.assertEqual(json.loads(last["content"][0]["text"])["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)
