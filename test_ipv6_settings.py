from copy import deepcopy
import json
from unittest.mock import Mock

import ipv6_settings
from inventory import coverage, read_screen
from jcom_router import SETTING_PREVIEW
from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, call, approval

LAN = "/network/lan"
WAN = "/network/wan"
POOL = dict(kind="set_dhcpv6_pool", start_byte="11", end_byte="FE")
MODE = dict(kind="set_ipv6_lan_mode", lan_mode="slaac")
LOCAL = dict(mode="dhcpv6", prefixLength="64", prefix="2001:db8::", ipAddress="2001:db8::1",
             dhcpv6=dict(startIP="ab10", endIP="abff"))
UPSTREAM = dict(active=True, mode="dhcpv6", prefixLength=64, requestPD=True, dnsAuto=True,
                address="2001:db8:1::2", gateway="fe80::1", dnsServer1="", dnsServer2="")


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[LAN] = dict(ipv6=deepcopy(LOCAL), ipv4={"active": True})
        self.data[WAN] = dict(interfaces=[dict(id=0, ipv6=deepcopy(UPSTREAM), name="private-label")])
        self.body = dict(active=True, lan=dict(LOCAL, prefixLength=64,
                         ipAddress="2001:0db8:0000:0000:0000:0000:0000:0001"),
                         wan=dict(UPSTREAM, address="2001:0db8:0001:0000:0000:0000:0000:0002",
                                  gateway="fe80:0000:0000:0000:0000:0000:0000:0001"))

    def perform(self, change):
        result = self.launch(MCP + [ENABLE], call("preview_router_setting", change), approval())
        self.assertNotIn("2001:", json.dumps(result))
        return result

    def test_metadata(self):
        ops = {r["name"]: r["status"] for r in coverage("network")["operations"]}
        self.assertEqual(ops["wan_lan_ipv6_change"], "experimental_change")
        self.assertEqual(ops["wan_ipv6_change"], "unverified")
        for kind, fields in ipv6_settings.FIELDS.items():
            schema, = [item for item in SETTING_PREVIEW["inputSchema"]["oneOf"]
                       if item["properties"]["kind"].get("const") == kind]
            self.assertEqual(set(schema["required"]), set(fields))

    def test_screen(self):
        request = Mock(side_effect=[self.data[LAN], self.data[WAN]])
        result = read_screen(request, "IPV6")
        self.assertNotIn("2001:", json.dumps(result))
        self.assertEqual(result["panels"]["ipv6_summary"]["start_byte"], "10")
        self.assertEqual(result["panels"]["ipv6_summary"]["address_count"], 240)
        self.assertEqual(request.call_count, 2)

    def test_pool_preserves_upper_byte(self):
        pool = dict(startIP="ab11", endIP="abfe")
        self.after[LAN] = dict(self.data[LAN], ipv6=dict(LOCAL, dhcpv6=pool))
        self.body["lan"]["dhcpv6"] = pool
        first, last = self.perform(POOL)
        self.assertIn("再起動", first["content"][0]["text"])
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("PUT", "/network/ipv6", self.body)])
        for path in (WAN, LAN):
            self.assertEqual(self.calls.count(("GET", path)), 3)

    def test_cli_mode(self):
        args = ["apply-setting", MODE["kind"], *ROUTER, "--lan-mode", "slaac"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.after[LAN] = dict(self.data[LAN], ipv6=dict(LOCAL, mode="slaac"))
        self.body["lan"]["mode"] = "slaac"
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["changes_applied"])
        self.assertEqual(self.writes, [("PUT", "/network/ipv6", self.body)])

    def test_disable_lan_not_wan(self):
        self.after[LAN] = dict(self.data[LAN], ipv6=dict(LOCAL, mode=""))
        self.body["lan"]["mode"] = ""
        _, last = self.perform(dict(MODE, lan_mode="off"))
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("PUT", "/network/ipv6", self.body)])

    def test_bad_inputs(self):
        for change in (dict(MODE, lan_mode="static"), dict(MODE, active=False),
                       dict(POOL, start_byte="ff"), dict(POOL, start_byte="fe"),
                       dict(POOL, end_byte=25), dict(POOL, start_byte="1ff"), dict(POOL, end_byte="zz")):
            self.assertTrue(self.perform(change)[0]["isError"])
        self.assertFalse(self.writes)

    def test_reject_unsupported_state(self):
        for wan in (dict(UPSTREAM, active=False), dict(UPSTREAM, mode="pass-through"),
                    dict(UPSTREAM, unknown=True), dict(UPSTREAM, gateway="private-label")):
            self.data[WAN]["interfaces"][0]["ipv6"] = wan
            self.assertTrue(self.perform(MODE)[0]["isError"])
        self.assertFalse(self.writes)

    def test_router_suffix_excluded(self):
        self.data[LAN]["ipv6"]["ipAddress"] = "2001:db8::ab05"
        self.assertTrue(self.perform(dict(POOL, start_byte="01"))[0]["isError"])
        self.assertFalse(self.writes)

    def test_noop(self):
        first, last = self.perform(dict(POOL, start_byte="10", end_byte="FF"))
        self.assertEqual(json.loads(first["content"][0]["text"])["status"], "already_configured")
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_wan_drift_before(self):
        self.stale[WAN] = deepcopy(self.data[WAN])
        self.stale[WAN]["interfaces"][0]["ipv6"]["dnsAuto"] = False
        self.assertTrue(self.perform(MODE)[1]["isError"])
        self.assertFalse(self.writes)

    def test_wan_drift_after(self):
        self.after[LAN] = dict(self.data[LAN], ipv6=dict(LOCAL, mode="slaac"))
        self.after[WAN] = deepcopy(self.data[WAN])
        self.after[WAN]["interfaces"][0]["ipv6"]["dnsAuto"] = False
        _, last = self.perform(MODE)
        self.assertEqual(json.loads(last["content"][0]["text"])["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)

    def test_lost_response_and_readback(self):
        self.fail_write = True
        self.after[WAN] = None
        _, last = self.perform(MODE)
        self.assertEqual(json.loads(last["content"][0]["text"])["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)
