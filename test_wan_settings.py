from copy import deepcopy
import json
from unittest.mock import Mock

from inventory import read_screen
from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, call, approval
from wan_settings import WAN, CLONE

DNS = dict(kind="set_wan_dns", primary_dns="192.0.2.10", secondary_dns="0.0.0.0")
STATIC = dict(DNS, kind="set_wan_static", wan_address="198.51.100.2",
              wan_subnet="255.255.255.0", wan_gateway="198.51.100.1")
V4 = dict(active=True, address=STATIC["wan_address"], subnet=STATIC["wan_subnet"],
          gateway=STATIC["wan_gateway"], dnsAuto=True, dnsServer1="", dnsServer2="")
MANUAL = dict(V4, dnsAuto=False, dnsServer1=DNS["primary_dns"], dnsServer2=DNS["secondary_dns"])


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[WAN] = dict(id=0, connectionType="dynamic", switchMode="router", ipv4=deepcopy(V4),
                              ipv6=dict(active=True), dynamicIp={"address": "private-label"})
        self.data[CLONE] = dict(active=False, mac="private-label")

    def perform(self, change):
        result = self.launch(MCP + [ENABLE], call("preview_router_setting", change), approval())
        for hidden in ("192.0.2.", "198.51.100."):
            self.assertNotIn(hidden, json.dumps(result))
        return result

    def test_screen(self):
        request = Mock(side_effect=[{}, {}, self.data[WAN], self.data[CLONE]])
        result = read_screen(request, "INTERNET_SETTING", firmware="2.1.5")
        self.assertFalse(result["panels"]["wan_summary"]["mac_clone_active"])
        self.assertNotIn("private-label", json.dumps(result))
        self.assertNotIn("198.51", json.dumps(result))

    def test_static(self):
        self.after[WAN] = dict(self.data[WAN], connectionType="static", ipv4=MANUAL)
        first, last = self.perform(STATIC)
        self.assertIn("connectionType", first["content"][0]["text"])
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        expected = dict(self.after[WAN])
        del expected["dynamicIp"]
        self.assertEqual(self.writes, [("PUT", WAN, expected)])
        for path in (WAN, CLONE, "/network/lan"):
            self.assertEqual(self.calls.count(("GET", path)), 3)

    def test_cli_dns(self):
        args = ["apply-setting", DNS["kind"], *ROUTER, "--primary-dns", DNS["primary_dns"],
                "--secondary-dns", DNS["secondary_dns"]]
        result = self.launch(args)[1]
        self.assertEqual(result["status"], "preview_only")
        self.assertNotIn(DNS["primary_dns"], json.dumps(result))
        self.assertFalse(self.writes)
        self.after[WAN] = dict(self.data[WAN], ipv4=MANUAL)
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["changes_applied"])
        self.assertEqual(self.writes[0][2]["ipv4"], MANUAL)

    def test_dynamic_preserves_manual_dns(self):
        self.data[WAN].update(connectionType="static", ipv4=MANUAL)
        self.after[WAN] = dict(self.data[WAN], connectionType="dynamic")
        _, last = self.perform(dict(kind="set_wan_dynamic"))
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes[0][2]["ipv4"], MANUAL)

    def test_auto(self):
        self.data[WAN].update(ipv4=MANUAL)
        self.after[WAN] = dict(self.data[WAN], ipv4=dict(MANUAL, dnsAuto=True))
        _, last = self.perform(dict(kind="use_automatic_dns"))
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])

    def test_bad_values(self):
        for change in (dict(DNS, primary_dns="0.0.0.0"), dict(DNS, secondary_dns=DNS["primary_dns"]),
                       dict(DNS, primary_dns=42), dict(DNS, active=True), dict(DNS, secondary_dns="224.0.0.1"),
                       dict(STATIC, wan_gateway=STATIC["wan_address"]), dict(STATIC, wan_gateway="192.0.2.1"),
                       dict(STATIC, wan_subnet="0.0.0.255"), dict(STATIC, wan_address="198.51.100.255"),
                       dict(STATIC, wan_address="192.168.1.2", wan_gateway="192.168.1.1")):
            self.assertTrue(self.perform(change)[0]["isError"])
        self.data[WAN].update(connectionType="static", ipv4=MANUAL)
        self.assertTrue(self.perform(dict(kind="use_automatic_dns"))[0]["isError"])
        self.assertFalse(self.writes)

    def test_noop_and_unknown(self):
        self.data[WAN]["ipv4"] = MANUAL
        self.assertIn("already_configured", str(self.perform(DNS)[0]))
        self.data[WAN]["unknown"] = "private-label"
        self.assertTrue(self.perform(STATIC)[0]["isError"])
        self.assertFalse(self.writes)

    def test_stale(self):
        self.stale[CLONE] = dict(active=True)
        self.assertTrue(self.perform(DNS)[1]["isError"])
        self.assertFalse(self.writes)

    def test_unrelated_change(self):
        self.after[WAN] = dict(self.data[WAN], ipv4=MANUAL, ipv6=dict(active=False))
        self.assertIn("write_outcome_uncertain", str(self.perform(DNS)[1]))
        self.assertEqual(len(self.writes), 1)

    def test_timeout(self):
        self.fail_write = True
        self.after[WAN] = None
        self.assertIn("write_outcome_uncertain", str(self.perform(DNS)[1]))
        self.assertEqual(len(self.writes), 1)
