from copy import deepcopy
import json
from unittest.mock import Mock

from inventory import read_screen
from test_change_contract import DEV, IP, MAC
from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, call, approval
from wan_settings import WAN, CLONE

CLONE_CHANGE = dict(kind="set_wan_mac_clone", lan_ipv4=IP)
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

    def test_screen_cli_mcp_connectivity_and_static_details(self):
        self.data["/network/wan"] = {"interfaces": [
            dict(id=0, switchMode="router", connectivity="connected", ipv6Connectivity="disconnected")]}
        self.data["/gateway/connectivity"] = {}
        self.data[WAN].update(connectionType="static", ipv4=MANUAL)
        code, result = self.launch(["screen", "INTERNET_SETTING", *ROUTER])
        self.assertEqual(code, 0)
        reply, = self.launch(MCP, call("read_router_screen", dict(screen="INTERNET_SETTING")))
        self.assertEqual(json.loads(reply["content"][0]["text"]), result)
        panels = result["panels"]
        self.assertEqual(panels["wan_get"]["wan0_connectivity"], dict(ipv4="connected", ipv6="disconnected"))
        self.assertEqual(panels["wan_summary"], dict(connection_type="static", ipv4_active=True,
                         automatic_dns=False, static_prefix_length=24, gateway_in_subnet=True,
                         manual_dns_count=1, mac_clone_active=False))
        for secret in ("198.51.", "192.0.2.", "private-label"):
            self.assertNotIn(secret, str(reply))
        for path in (WAN, CLONE, "/network/wan"):
            self.assertEqual(self.calls.count(("GET", path)), 2)
        self.assertFalse(self.writes)

    def test_partial_screen_does_not_claim_dynamic_lease(self):
        request = Mock(side_effect=[{}, {}, self.data[WAN], RuntimeError()])
        result = read_screen(request, "INTERNET_SETTING", firmware="2.1.5")
        self.assertEqual(result["unavailable"], ["macclone_get"])
        self.assertEqual(result["panels"]["wan_summary"],
                         dict(connection_type="dynamic", ipv4_active=True, automatic_dns=True))
        request = Mock(side_effect=[{}, {}, dict(self.data[WAN], success=False), self.data[CLONE]])
        result = read_screen(request, "INTERNET_SETTING", firmware="2.1.5")
        self.assertEqual(result["unavailable"], ["wan_get_one"])
        self.assertEqual(result["panels"]["wan_summary"], {"mac_clone_active": False})

    def test_bad_dns_and_off_subnet_gateway(self):
        wan = dict(self.data[WAN], connectionType="static",
                   ipv4=dict(MANUAL, gateway="192.0.2.5", dnsServer2="private-label"))
        request = Mock(side_effect=[{}, {}, wan, self.data[CLONE]])
        summary = read_screen(request, "INTERNET_SETTING", firmware="2.1.5")["panels"]["wan_summary"]
        self.assertFalse(summary["gateway_in_subnet"])
        self.assertIsNone(summary["manual_dns_count"])

    def test_clone_error_blocks_wan_change(self):
        self.data[CLONE]["success"] = False
        self.assertTrue(self.perform(STATIC)[0]["isError"])
        self.assertFalse(self.writes)

    def test_partial_dns_cli(self):
        self.data[WAN]["ipv4"] = dict(MANUAL, dnsServer2="")
        args = ["apply-setting", "set_wan_dns", *ROUTER, "--primary-dns", "192.0.2.11"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.after[WAN] = dict(self.data[WAN], ipv4=dict(MANUAL, dnsServer1="192.0.2.11", dnsServer2=""))
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["changes_applied"])
        expected = dict(self.after[WAN])
        del expected["dynamicIp"]
        self.assertEqual(self.writes, [("PUT", WAN, expected)])

    def test_partial_static_mcp(self):
        self.data[WAN].update(connectionType="static", ipv4=MANUAL)
        self.after[WAN] = dict(self.data[WAN], ipv4=dict(MANUAL, gateway="198.51.100.3"))
        first, last = self.perform(dict(kind="set_wan_static", wan_gateway="198.51.100.3"))
        self.assertEqual(json.loads(first["content"][0]["text"])["changed_fields"], ["gateway"])
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.writes[0][2]["ipv4"], self.after[WAN]["ipv4"])

    def test_no_partial_mode_switch(self):
        for mode, auto, kind in (("dynamic", True, "set_wan_dns"), ("dynamic", False, "set_wan_static"),
                                 ("static", True, "set_wan_static")):
            self.data[WAN].update(connectionType=mode, ipv4=dict(MANUAL, dnsAuto=auto))
            self.assertTrue(self.perform(dict(kind=kind, secondary_dns="192.0.2.11"))[0]["isError"])
        self.assertFalse(self.writes)

    def test_partial_validation(self):
        self.data[WAN].update(connectionType="static", ipv4=MANUAL)
        for change in (dict(kind="set_wan_dns"), dict(kind="set_wan_dns", wan_gateway="198.51.100.3"),
                       dict(kind="set_wan_dns", secondary_dns=""),
                       dict(kind="set_wan_dns", secondary_dns=DNS["primary_dns"]),
                       dict(kind="set_wan_static", wan_subnet="255.255.255.255")):
            self.assertTrue(self.perform(change)[0]["isError"])
        self.assertIn("already_configured", str(self.perform(dict(kind="set_wan_dns",
                                                                  primary_dns=DNS["primary_dns"]))[0]))
        self.data["/network/lan"] = deepcopy(self.data["/network/lan"])
        self.data["/network/lan"]["ipv4"]["success"] = False
        self.assertTrue(self.perform(dict(kind="set_wan_static", wan_gateway="198.51.100.3"))[0]["isError"])
        self.assertFalse(self.writes)

    def test_preserved_dns_changed_before_approval(self):
        self.data[WAN].update(ipv4=MANUAL)
        self.stale[WAN] = dict(self.data[WAN], ipv4=dict(MANUAL, dnsServer1="192.0.2.12"))
        self.assertTrue(self.perform(dict(kind="set_wan_dns", secondary_dns="192.0.2.11"))[1]["isError"])
        self.assertFalse(self.writes)

    def test_preserved_dns_changed_after_write(self):
        self.data[WAN].update(ipv4=MANUAL)
        self.after[WAN] = dict(self.data[WAN], ipv4=dict(MANUAL, dnsServer1="192.0.2.12", dnsServer2="192.0.2.11"))
        self.assertIn("write_outcome_uncertain", str(self.perform(dict(kind="set_wan_dns",
                                                                     secondary_dns="192.0.2.11"))[1]))
        self.assertEqual(len(self.writes), 1)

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
        self.check_cli(STATIC)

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
        self.check_cli(dict(kind="set_wan_dynamic"))

    def test_auto(self):
        self.data[WAN].update(ipv4=MANUAL)
        self.after[WAN] = dict(self.data[WAN], ipv4=dict(MANUAL, dnsAuto=True))
        _, last = self.perform(dict(kind="use_automatic_dns"))
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        self.check_cli(dict(kind="use_automatic_dns"))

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

    def test_clone_cli(self):
        self.data[CLONE] = dict(active=False, mac="")
        args = ["apply-setting", "set_wan_mac_clone", *ROUTER, "--target", IP]
        result = self.launch(args)[1]
        self.assertEqual(result["status"], "preview_only")
        self.assertNotIn(IP, json.dumps(result))
        self.assertFalse(self.writes)
        self.after[CLONE] = dict(active=True, mac=MAC)
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["changes_applied"])
        self.assertEqual(self.writes, [("PUT", CLONE, self.after[CLONE])])

    def test_clone_disable_keeps_mac(self):
        self.data[CLONE] = dict(active=True, mac=MAC)
        self.after[CLONE] = dict(active=False, mac=MAC)
        first, last = self.perform(dict(kind="disable_wan_mac_clone"))
        self.assertEqual(json.loads(first["content"][0]["text"])["changed_fields"], ["active"])
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("PUT", CLONE, self.after[CLONE])])
        self.check_cli(dict(kind="disable_wan_mac_clone"))

    def test_clone_reselect(self):
        self.data[CLONE] = dict(active=True, mac="02:00:00:00:00:02")
        self.after[CLONE] = dict(active=True, mac=MAC)
        first, last = self.perform(CLONE_CHANGE)
        self.assertEqual(json.loads(first["content"][0]["text"])["changed_fields"], ["mac"])
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        self.assertNotIn(IP, str(first))
        self.assertEqual(self.writes, [("PUT", CLONE, self.after[CLONE])])

    def test_clone_rejects_invalid_or_ambiguous_target(self):
        self.data[CLONE] = dict(active=False, mac=None)
        for devices in ([], [DEV, DEV], [dict(DEV, connected=False)], [dict(DEV, macAddress="01:00:00:00:00:01")],
                        [dict(DEV, macAddress="00:00:00:00:00:00")], [DEV, dict(DEV, id=10, ipAddress="192.168.1.21")]):
            self.data["/gateway/devices"] = devices
            self.assertTrue(self.perform(CLONE_CHANGE)[0]["isError"])
        self.data["/gateway/devices"] = [DEV]
        for change in (dict(CLONE_CHANGE, lan_ipv4="192.168.1.1"), dict(CLONE_CHANGE, mac=MAC),
                       dict(CLONE_CHANGE, lan_ipv4="203.0.113.4"), dict(CLONE_CHANGE, kind="disable_wan_mac_clone")):
            self.assertTrue(self.perform(change)[0]["isError"])
        self.assertFalse(self.writes)

    def test_clone_noop_and_unknown_format(self):
        self.data[CLONE] = dict(active=True, mac=MAC)
        self.assertIn("already_configured", str(self.perform(CLONE_CHANGE)[0]))
        self.data[CLONE].update(extra=True)
        self.assertTrue(self.perform(dict(kind="disable_wan_mac_clone"))[0]["isError"])
        self.assertFalse(self.writes)

    def test_clone_stale_device(self):
        self.data[CLONE] = dict(active=False, mac="")
        for device in (dict(DEV, id=10), dict(DEV, macAddress="02:00:00:00:00:02"), dict(DEV, connected=False)):
            self.calls.clear()
            self.stale["/gateway/devices"] = [device]
            self.assertTrue(self.perform(CLONE_CHANGE)[1]["isError"])
        self.assertFalse(self.writes)

    def test_clone_other_wan_drift(self):
        self.data[CLONE] = dict(active=False, mac="")
        self.after[CLONE] = dict(active=True, mac=MAC)
        self.after[WAN] = dict(self.data[WAN], connectionType="static")
        self.assertIn("write_outcome_uncertain", str(self.perform(CLONE_CHANGE)[1]))
        self.assertEqual(len(self.writes), 1)
