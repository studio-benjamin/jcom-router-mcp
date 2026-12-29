from copy import deepcopy
import json

from existing_change import ChangeSession
from inventory import coverage
from jcom_router import SETTING_PREVIEW
from test_existing_change import MockRouterCase, ENABLE, MCP, ROUTER, call, approval
from wireless import RADIO_FIELDS

RADIO = "/wifi/1/radio"
SSID = "/wifi/1/ssid"
MODE = "/network/qmode"
CHANGE = dict(kind="set_radio_active", interface_id=1, active=False)
CONFIG = dict(active=True, channelList=[{"channel": 36}],
              basic=dict(channel=dict(set="36", used=36), bandwidth=dict(set="auto", used=80)),
              advanced=dict(beamforming=True, mumimo=False, beaconInterval=100, dtimInterval=1),
              wmm=dict(active=True))


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data.update({"/wifi": {"interfaces": ["2.4g", "5g", "6g"]}, MODE: dict(operation="router"),
                          RADIO: deepcopy(CONFIG), SSID: [dict(index=0, type="primary", active=True,
                          securityType="WPA2-PSK", password="private-label")]})

    def perform(self, change):
        return self.launch(MCP + [ENABLE], call("preview_router_setting", change), approval())

    def test_contract(self):
        schema = SETTING_PREVIEW["inputSchema"]
        for kind, fields in RADIO_FIELDS.items():
            self.assertIn(kind, schema["properties"]["kind"]["enum"])
            branch, = [r for r in schema["oneOf"] if r["properties"]["kind"].get("const") == kind]
            self.assertEqual(set(branch["required"]), set(fields))
        ops = {r["name"]: r["status"] for r in coverage("wifi")["operations"]}
        for name in ("radio_active", "radio_change"):
            self.assertEqual(ops[name], "experimental_change")

    def test_cli_off(self):
        args = ["apply-setting", "set_radio_active", *ROUTER, "--interface-id", "1", "--active", "off"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.after[RADIO] = dict(CONFIG, active=False)
        result = self.launch(args + [ENABLE, "--confirm"])[1]
        self.assertTrue(result["changes_applied"])
        self.assertFalse(result["restart_requested"])
        self.assertFalse(result["radio_effect_verified"])
        self.assertEqual(self.writes, [("POST", RADIO + "/active", {"active": False})])

    def test_detail_changes(self):
        for suffix, prop, section, key, value in (
                ("wmm", "active", "wmm", "active", False),
                ("beamforming", "active", "advanced", "beamforming", False),
                ("mumimo", "active", "advanced", "mumimo", True),
                ("beacon", "beacon_ms", "advanced", "beaconInterval", 1000),
                ("dtim", "dtim_interval", "advanced", "dtimInterval", 15)):
            self.writes.clear()
            self.after[RADIO] = deepcopy(CONFIG)
            self.after[RADIO][section][key] = value
            body = deepcopy(self.after[RADIO])
            del body["channelList"]
            body["basic"]["bandwidth"]["used"] = "auto"
            first, last = self.perform(dict(kind="set_radio_" + suffix, interface_id=1, **{prop: value}))
            self.assertIn("Wi-Fi再起動", str(first))
            self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
            self.assertEqual(self.writes, [("PUT", RADIO, body)])
            self.check_cli(dict(kind="set_radio_" + suffix, interface_id=1, **{prop: value}))

    def test_air_mode_preserved_on_detail_put(self):
        for band, mode in (("5g", 4), ("2.4g", 2)):
            self.writes.clear()
            index = 1 if band == "5g" else 0
            path = f"/wifi/{index}/radio"
            self.data[f"/wifi/{index}/ssid"] = self.data[SSID]
            self.data[path] = dict(CONFIG, olsWifi=dict(airMode=mode))
            self.after[path] = dict(self.data[path], wmm=dict(active=False))
            first, last = self.perform(dict(kind="set_radio_wmm", interface_id=index, active=False))
            before = json.loads(first["content"][0]["text"])["before"]
            self.assertEqual(before["air_mode"], mode)
            self.assertIs(before["wlan_restricted"], False)
            self.assertIn("applied_readback_verified", str(last))
            self.assertEqual(len(self.writes), 1)
            self.assertEqual(self.writes[0][2]["olsWifi"], {"airMode": mode})

    def test_air_mode_restriction_and_unknown_block_writes(self):
        for mode in (2, 3, True, 1, "4", None, "private-label"):
            self.data[RADIO]["olsWifi"] = dict(airMode=mode)
            self.assertTrue(self.perform(CHANGE)[0]["isError"])
        self.data[RADIO]["olsWifi"] = dict(airMode=4, extra="private-label")
        self.assertTrue(self.perform(dict(kind="set_radio_wmm", interface_id=1, active=False))[0]["isError"])
        self.assertFalse(self.writes)

    def test_air_mode_read_cli_mcp(self):
        for i, mode in enumerate((3, 2, 4)):
            self.data[f"/wifi/{i}/radio"] = dict(CONFIG, olsWifi=dict(airMode=mode))
        code, cli = self.launch(["screen", "ADVANCED_SETTING", *ROUTER])
        reply, = self.launch(MCP, call("read_router_screen", {"screen": "ADVANCED_SETTING"}))
        self.assertEqual(code, 0)
        self.assertEqual(cli, json.loads(reply["content"][0]["text"]))
        rows = cli["panels"]["radio_get"]
        self.assertEqual([row["wlan_restricted"] for row in rows], [True, True, None])
        self.assertFalse(self.writes)

    def test_air_mode_readback_drift_is_uncertain(self):
        self.data[RADIO]["olsWifi"] = dict(airMode=4)
        self.after[RADIO] = dict(CONFIG, olsWifi=dict(airMode=2), wmm=dict(active=False))
        _, last = self.perform(dict(kind="set_radio_wmm", interface_id=1, active=False))
        self.assertIn("write_outcome_uncertain", str(last))
        self.assertEqual(len(self.writes), 1)

    def test_enable_secure_only(self):
        self.data[RADIO]["active"] = False
        change = dict(CHANGE, active=True)
        self.data[SSID][0]["securityType"] = "NONE"
        self.assertTrue(self.perform(change)[0]["isError"])
        self.assertFalse(self.writes)
        self.data[SSID][0]["securityType"] = "WPA3-SAE"
        self.after[RADIO] = CONFIG
        self.assertIn("applied_readback_verified", str(self.perform(change)[1]))
        self.assertEqual(len(self.writes), 1)

    def test_invalid(self):
        for change in (dict(CHANGE, interface_id=True), dict(CHANGE, active=1), dict(CHANGE, interface_id=3),
                       dict(CHANGE, password="private-label"), dict(kind="set_radio_beacon", interface_id=1, beacon_ms=39),
                       dict(kind="set_radio_dtim", interface_id=1, dtim_interval=True),
                       dict(kind="set_radio_dtim", interface_id=1, dtim_interval=16)):
            self.assertTrue(self.perform(change)[0]["isError"])
        self.data[RADIO]["advanced"]["beamforming"] = False
        self.assertTrue(self.perform(dict(CHANGE, kind="set_radio_mumimo", active=True))[0]["isError"])
        self.data[RADIO]["extra"] = "private-label"
        self.assertTrue(self.perform(dict(CHANGE, kind="set_radio_wmm"))[0]["isError"])
        self.data[MODE]["operation"] = "mesh router"
        self.assertTrue(self.perform(CHANGE)[0]["isError"])
        self.assertFalse(self.writes)

    def test_stale(self):
        for path, value in (("/wifi", {"interfaces": ["2.4g", "6g"]}),
                            (SSID, [dict(self.data[SSID][0], password="changed")])):
            self.calls.clear()
            self.stale = {path: value}
            self.assertTrue(self.perform(CHANGE)[1]["isError"])
        self.assertFalse(self.writes)

    def test_ticket_privacy(self):
        session = ChangeSession()
        session.evaluate(lambda path, **kw: self.data[path], dict(CHANGE, kind="set_radio_wmm"), "2.1.5")
        self.assertNotIn("private-label", repr(vars(session.pending[3])))

    def test_uncertain(self):
        self.fail_write = True
        self.after[RADIO] = None
        self.assertIn("write_outcome_uncertain", str(self.perform(CHANGE)[1]))
        self.assertEqual(len(self.writes), 1)


class BasicTests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data["/wifi"] = {"interfaces": ["2.4g", "5g"]}
        self.data[MODE] = {"operation": "router"}
        for index in (0, 1):
            value = deepcopy(CONFIG)
            value["basic"].update(outputPower="high", wirelessMode="802.11a+n+ac" if index else "802.11b+g+n")
            value["basic"]["bandwidth"] = dict(set="40", used=40)
            if index:
                value["channelList"] = [{"channel": 36}, {"channel": 40}]
            else:
                value["basic"].update(sideband="upper", channel=dict(set="6", used=6))
                value["advanced"]["802dot11Protection"] = True
                value["channelList"] = [{"channel": i} for i in range(1, 14)]
            self.data[f"/wifi/{index}/radio"] = value
            self.data[f"/wifi/{index}/ssid"] = [dict(index=0, type="primary", password="private-label")]

    def run_change(self, name, value, index=0):
        field = "active" if name == "protection" else name
        args = dict(kind="set_radio_" + name, interface_id=index, **{field: value})
        return self.launch(MCP + [ENABLE], call("preview_router_setting", args), approval())

    def check_update(self, name, value, index=0, advanced=None, **basic):
        path = f"/wifi/{index}/radio"
        expected = deepcopy(self.data[path])
        expected["basic"].update(basic)
        expected["advanced"].update(advanced or {})
        self.after[path] = expected
        first, last = self.run_change(name, value, index)
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        body = deepcopy(expected)
        del body["channelList"]
        self.assertEqual(self.writes, [("PUT", path, body)])
        field = "active" if name == "protection" else name
        self.check_cli(dict(kind="set_radio_" + name, interface_id=index, **{field: value}))
        return json.loads(first["content"][0]["text"])

    def test_fixed_channel_forces_sideband(self):
        preview = self.check_update("channel", "11", channel=dict(set="11", used=11), sideband="lower")
        self.assertEqual(preview["after_proposed"]["sideband"], "lower")
        self.assertEqual(preview["before"]["available_channels"], list(range(1, 14)))

    def test_auto_channel(self):
        self.check_update("channel", "auto", channel=dict(set="auto", used=6), bandwidth=dict(set="auto", used="auto"))

    def test_bandwidth(self):
        self.check_update("bandwidth", "80", 1, bandwidth=dict(set="80", used=40))

    def test_mode_linked_changes(self):
        self.check_update("wireless_mode", "802.11b+g", wirelessMode="802.11b+g",
                          bandwidth=dict(set="20", used=40), advanced={"802dot11Protection": False})

    def test_sideband(self):
        self.check_update("sideband", "lower", sideband="lower")

    def test_protection(self):
        self.check_update("protection", False, advanced={"802dot11Protection": False})

    def test_power_cli(self):
        args = ["apply-setting", "set_radio_output_power", *ROUTER, "--interface-id", "1", "--output-power", "low"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.after[RADIO] = deepcopy(self.data[RADIO])
        self.after[RADIO]["basic"]["outputPower"] = "low"
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["changes_applied"])
        self.assertEqual(len(self.writes), 1)
        self.check_mcp(dict(kind="set_radio_output_power", interface_id=1, output_power="low"))

    def test_invalid_combinations(self):
        for name, value, index in (("wireless_mode", "802.11a", 0), ("channel", "44", 1),
                                   ("channel", "36", 0), ("channel", 6, 0), ("bandwidth", "80", 0),
                                   ("protection", True, 1), ("sideband", "upper", 1), ("output_power", "max", 0)):
            self.assertTrue(self.run_change(name, value, index)[0]["isError"])
        self.data["/wifi/0/radio"]["basic"]["channel"]["set"] = "2"
        self.assertTrue(self.run_change("sideband", "lower")[0]["isError"])
        self.data[RADIO]["basic"]["channel"]["set"] = "auto"
        self.assertTrue(self.run_change("bandwidth", "40", 1)[0]["isError"])
        self.assertFalse(self.writes)

    def test_stale_channel_list(self):
        self.stale[RADIO] = dict(self.data[RADIO], channelList=[{"channel": 36}])
        self.assertTrue(self.run_change("channel", "40", 1)[1]["isError"])
        self.assertFalse(self.writes)

    def test_unexpected_channel_readback(self):
        self.after[RADIO] = deepcopy(self.data[RADIO])
        self.after[RADIO]["basic"]["channel"]["set"] = "40"
        self.assertIn("write_outcome_uncertain", str(self.run_change("channel", "40", 1)[1]))
        self.assertEqual(len(self.writes), 1)
