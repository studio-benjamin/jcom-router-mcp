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
