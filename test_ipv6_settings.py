from copy import deepcopy
import json
from unittest.mock import Mock

import ipv6_settings
from inventory import coverage, read_screen
from jcom_router import SETTING_PREVIEW
from test_existing_change import DEV, IP, MockRouterCase, MCP, ROUTER, ENABLE, call, approval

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
            if kind == ipv6_settings.EDIT_POOL:
                self.assertEqual(schema["required"], ["kind"])
                self.assertEqual(schema["minProperties"], 2)
                self.assertEqual(set(schema["propertyNames"]["enum"]), {"kind", *fields})
            else:
                self.assertEqual(set(schema["required"]), set(fields))

    def test_end_only_preserves_short_start_and_upper_byte(self):
        self.data[LAN]["ipv6"]["dhcpv6"] = dict(startIP="A", endIP="ABff")
        pool = dict(startIP="A", endIP="ABfe")
        self.body["lan"]["dhcpv6"] = pool
        self.after[LAN] = dict(self.data[LAN], ipv6=dict(LOCAL, dhcpv6=pool))
        first, last = self.perform(dict(kind=ipv6_settings.EDIT_POOL, end_byte="FE"))
        summary = json.loads(first["content"][0]["text"])["after_proposed"]
        self.assertEqual((summary["start_byte"], summary["end_byte"]), ("0a", "fe"))
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(self.writes, [("PUT", "/network/ipv6", self.body)])

    def test_start_only_cli(self):
        args = ["apply-setting", ipv6_settings.EDIT_POOL, *ROUTER, "--start-byte", "20"]
        code, result = self.launch(args)
        self.assertEqual((code, result["status"]), (0, "preview_only"))
        self.assertEqual(result["after_proposed"]["address_count"], 224)
        self.assertFalse(self.writes)
        pool = dict(startIP="ab20", endIP="abff")
        self.after[LAN] = dict(self.data[LAN], ipv6=dict(LOCAL, dhcpv6=pool))
        self.body["lan"]["dhcpv6"] = pool
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["changes_applied"])
        self.assertEqual(self.writes, [("PUT", "/network/ipv6", self.body)])

    def test_partial_pool_invalid(self):
        for edit in ({}, {"end_byte": "10"}, {"start_byte": None}, {"start_byte": "ff"},
                     {"lan_mode": "slaac"}, {"end_byte": "20", "active": True}):
            self.assertTrue(self.perform(dict(kind=ipv6_settings.EDIT_POOL, **edit))[0]["isError"])
        self.data[LAN]["ipv6"]["mode"] = "slaac"
        for kind in (ipv6_settings.EDIT_POOL, ipv6_settings.ENABLE_POOL):
            self.assertTrue(self.perform(dict(kind=kind, end_byte="fe"))[0]["isError"])
        self.assertFalse(self.writes)

    def test_partial_pool_stale_omitted_end(self):
        self.stale[LAN] = deepcopy(self.data[LAN])
        self.stale[LAN]["ipv6"]["dhcpv6"]["endIP"] = "abf0"
        _, last = self.perform(dict(kind=ipv6_settings.EDIT_POOL, start_byte="20"))
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_partial_pool_unexpected_end_after_write(self):
        self.after[LAN] = deepcopy(self.data[LAN])
        self.after[LAN]["ipv6"]["dhcpv6"].update(startIP="ab20", endIP="abf0")
        _, last = self.perform(dict(kind=ipv6_settings.EDIT_POOL, start_byte="20"))
        self.assertIn("write_outcome_uncertain", str(last))
        self.assertEqual(len(self.writes), 1)

    def test_screen(self):
        request = Mock(side_effect=[self.data[LAN], self.data[WAN]])
        result = read_screen(request, "IPV6")
        self.assertNotIn("2001:", json.dumps(result))
        self.assertEqual(result["panels"]["ipv6_summary"]["start_byte"], "10")
        self.assertEqual(result["panels"]["ipv6_summary"]["address_count"], 240)
        self.assertEqual(request.call_count, 2)

    def test_target_cli_mcp_pool_boundaries(self):
        path = "/gateway/devices"
        self.data[path] = [dict(DEV, ipv6Address=["2001:db8::ab10", "2001:0db8::AB10",
                               "2001:db8::abff", "2001:db8::ac10", "fe80::1"])]
        code, cli = self.launch(["screen", "IPV6", *ROUTER, "--target", IP])
        self.assertEqual(code, 0)
        reply, = self.launch(MCP, call("read_router_screen", dict(screen="IPV6", lan_ipv4=IP)))
        self.assertEqual(json.loads(reply["content"][0]["text"]), cli)
        self.assertEqual(cli["panels"]["target_summary"], dict(address_count=4, in_pool_count=2,
                         address_states=dict(other_ipv6=3, link_local=1), lease_verified=False))
        for private in (IP, DEV["macAddress"], DEV["name"], "2001:", "fe80:"):
            self.assertNotIn(private, str(cli))
        self.assertEqual(self.calls.count(("GET", path)), 2)
        self.assertFalse(self.writes)

    def test_target_unknown_pool_and_empty_addresses(self):
        for value, mode, count in (("2001:db8::ab11", "slaac", 1), ("", "dhcpv6", 0)):
            lan = dict(self.data[LAN], ipv6=dict(LOCAL, mode=mode))
            request = Mock(side_effect=[lan, self.data[WAN], [dict(DEV, ipv6Address=value)]])
            output = read_screen(request, "IPV6", firmware="2.1.5", lan_ipv4=IP)
            target = output["panels"]["target_summary"]
            self.assertEqual(target["address_count"], count)
            self.assertEqual(target["in_pool_count"], None if mode == "slaac" else 0)

    def test_target_incomplete_or_ambiguous(self):
        row = dict(DEV, ipv6Address="2001:db8::ab10")
        for devices in ([DEV], [row, dict(row, connected=False)], [dict(row, errorCode=1)],
                        [dict(row, ipv6Address=["fe80::1", "private-label"])], RuntimeError("private-label")):
            request = Mock(side_effect=[self.data[LAN], self.data[WAN], devices])
            output = read_screen(request, "IPV6", firmware="2.1.5", lan_ipv4=IP)
            self.assertEqual(output["unavailable"], ["target_summary"])
            self.assertIn("ipv6_summary", output["panels"])
            self.assertNotIn("private-label", str(output))
        request = Mock(side_effect=[dict(self.data[LAN], failure=True), self.data[WAN]])
        output = read_screen(request, "IPV6", firmware="2.1.5", lan_ipv4=IP)
        self.assertIn("target_summary", output["unavailable"])
        self.assertEqual(request.call_count, 2)

    def test_cli_mcp_summary(self):
        code, cli = self.launch(["screen", "IPV6", *ROUTER])
        self.assertEqual(code, 0)
        reply, = self.launch(MCP, call("read_router_screen", {"screen": "IPV6"}))
        for output in (cli, json.loads(reply["content"][0]["text"])):
            self.assertNotIn("2001:", str(output))
            summary = output["panels"]["ipv6_summary"]
            self.assertTrue(summary["request_pd"])
            self.assertTrue(summary["automatic_dns"])
            self.assertEqual(summary["lan_prefix_length"], 64)
        self.assertFalse(self.writes)

    def test_address_states_offline_cli_mcp(self):
        wan = self.data[WAN]["interfaces"][0]["ipv6"]
        wan.update(address="::", dnsServer1="fd00::99", dnsServer2="private-label")
        self.data[LAN]["ipv6"].update(linkLocalAddress="fe80::123", ipAddress="")
        code, cli = self.launch(["screen", "IPV6", *ROUTER])
        self.assertEqual(code, 0)
        reply, = self.launch(MCP, call("read_router_screen", {"screen": "IPV6"}))
        for output in (cli, json.loads(reply["content"][0]["text"])):
            summary = output["panels"]["ipv6_summary"]
            self.assertEqual(summary["wan_address_states"], {
                "address": "unspecified", "gateway": "link_local",
                "dnsServer1": "unique_local", "dnsServer2": "invalid"})
            self.assertEqual(summary["lan_address_states"], {
                "ipAddress": "empty", "linkLocalAddress": "link_local", "prefix": "other_ipv6"})
            for private in ("fe80:", "2001:", "fd00:", "private-label"):
                self.assertNotIn(private, json.dumps(output))
        self.assertFalse(self.writes)

    def test_address_states_missing_or_malformed(self):
        wan = dict(UPSTREAM, address="::1", gateway="ff02::1", dnsServer1="fe80::2%private")
        del wan["dnsServer2"]
        data = dict(lan=dict(ipv6=LOCAL), wan=dict(interfaces=[dict(id=0, ipv6=wan)]))
        self.assertEqual(ipv6_settings.describe(data)["wan_address_states"],
                         {"address": "loopback", "gateway": "multicast", "dnsServer1": "invalid"})

    def test_edit_pool_checks_existing_network(self):
        for override in (dict(prefixLength=120), dict(prefix="2001:db8:2::"),
                         dict(prefix=""), dict(ipAddress="2001:db8::")):
            self.data[LAN]["ipv6"] = dict(LOCAL, **override)
            self.assertTrue(self.perform(POOL)[0]["isError"])
        self.assertFalse(self.writes)

    def test_summary_optional_fields(self):
        summary = ipv6_settings.describe(dict(lan=self.data[LAN], wan=self.data[WAN]))
        self.assertIs(summary["automatic_dns"], True)
        self.assertIs(summary["request_pd"], True)
        self.assertEqual((summary["wan_prefix_length"], summary["lan_prefix_length"]), (64, 64))
        self.data[WAN]["interfaces"][0]["ipv6"].update(dnsAuto="private-label", requestPD=1, prefixLength=True)
        self.data[LAN]["ipv6"]["prefixLength"] = "129"
        summary = ipv6_settings.describe(dict(lan=self.data[LAN], wan=self.data[WAN]))
        self.assertTrue(set(summary).isdisjoint({"automatic_dns", "request_pd", "wan_prefix_length", "lan_prefix_length"}))

    def test_ambiguous_or_failed_reads_block_full_form(self):
        self.data[WAN]["interfaces"].append(dict(id=1))
        self.assertTrue(self.perform(MODE)[0]["isError"])
        self.data[WAN]["interfaces"].pop()
        self.data[LAN]["success"] = False
        self.assertTrue(self.perform(POOL)[0]["isError"])
        self.assertFalse(self.writes)

    def test_nested_wan_error_markers_prevent_submission(self):
        interface = self.data[WAN]["interfaces"][0]
        for marker in (dict(failure=False), dict(errorCode=0), dict(errors=[])):
            self.data[WAN]["interfaces"] = [dict(interface, **marker)]
            self.assertTrue(self.perform(MODE)[0]["isError"])
        self.assertFalse(self.writes)

    def test_lost_ack_with_matching_readback(self):
        self.fail_write = True
        self.after[LAN] = dict(self.data[LAN], ipv6=dict(LOCAL, mode="slaac"))
        _, last = self.perform(MODE)
        result = json.loads(last["content"][0]["text"])
        self.assertTrue(result["settings_match"])
        self.assertIsNone(result["changes_applied"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)

    def test_seven_hextet_pool_preserves_router_representation(self):
        prefix = "2001:0DB8:0:0:0000:0:0"
        self.data[LAN]["ipv6"]["prefix"] = prefix
        pool = dict(startIP="ab11", endIP="abfe")
        self.after[LAN] = dict(self.data[LAN], ipv6=dict(LOCAL, prefix=prefix, dhcpv6=pool))
        self.body["lan"].update(prefix=prefix, dhcpv6=pool)
        first, last = self.perform(POOL)
        self.assertFalse(json.loads(first["content"][0]["text"])["after_proposed"]["router_in_pool"])
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(self.writes, [("PUT", "/network/ipv6", self.body)])

    def test_router_in_pool_cli_mcp(self):
        for address, expected in (("2001:db8::ab10", True), ("2001:db8::abff", True),
                                  ("2001:db8::1:ab10", False), ("2001:db8:1::ab10", None)):
            self.data[LAN]["ipv6"].update(prefix="2001:db8:0:0:0:0:0", ipAddress=address)
            code, report = self.launch(["screen", "IPV6", *ROUTER])
            self.assertEqual(code, 0)
            reply, = self.launch(MCP, call("read_router_screen", {"screen": "IPV6"}))
            for output in (report, json.loads(reply["content"][0]["text"])):
                self.assertNotIn("2001:", str(output))
                summary = output["panels"]["ipv6_summary"]
                self.assertIs(summary["router_in_pool"], expected)
                self.assertEqual(summary["lan_address_states"]["prefix"], "other_ipv6")
        self.assertFalse(self.writes)

    def test_ambiguous_or_non_network_prefix_cannot_apply(self):
        for prefix in ("2001:db8:0:0:0:0", "2001:db8:0:0:0:0:1", "2001:db8::1", "2001:db8::/64",
                       "2001:db8:0:0:0:0:0%zone", "2001:db8:0:0:0:0:0::"):
            self.data[LAN]["ipv6"]["prefix"] = prefix
            self.assertTrue(self.perform(POOL)[0]["isError"])
        self.assertFalse(self.writes)

    def test_prefix_drift_cancels_pool_edit(self):
        self.stale[LAN] = dict(self.data[LAN], ipv6=dict(LOCAL, prefix="2001:db8:0:0:0:0:0"))
        first, last = self.perform(POOL)
        self.assertIn("preview_id", str(first))
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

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

    def test_enable_pool_single_put(self):
        self.data[LAN]["ipv6"]["mode"] = "slaac"
        pool = dict(startIP="ab11", endIP="abfe")
        self.after[LAN] = dict(self.data[LAN], ipv6=dict(LOCAL, dhcpv6=pool))
        self.body["lan"]["dhcpv6"] = pool
        first, last = self.perform(dict(POOL, kind=ipv6_settings.ENABLE_POOL))
        preview = json.loads(first["content"][0]["text"])
        self.assertEqual(preview["before"]["lan_mode"], "slaac")
        self.assertEqual(preview["after_proposed"]["lan_mode"], "dhcpv6")
        self.assertEqual(preview["after_proposed"]["address_count"], 238)
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(self.writes, [("PUT", "/network/ipv6", self.body)])
        for path in (LAN, WAN):
            self.assertEqual(self.calls.count(("GET", path)), 3)

    def test_cli_enable_pool(self):
        self.data[LAN]["ipv6"]["mode"] = ""
        self.after[LAN] = dict(self.data[LAN], ipv6=deepcopy(LOCAL))
        args = ["apply-setting", ipv6_settings.ENABLE_POOL, *ROUTER, "--start-byte", "10", "--end-byte", "FF"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        for flags in ([ENABLE], ["--confirm"], [ENABLE, "--confirm", "--http"]):
            self.launch(args + flags)
        self.assertFalse(self.writes)
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["changes_applied"])
        self.assertEqual(self.writes, [("PUT", "/network/ipv6", self.body)])

    def test_enable_pool_guards(self):
        change = dict(POOL, kind=ipv6_settings.ENABLE_POOL)
        for override in ({}, dict(mode="pass-through"), dict(mode="slaac", dhcpv6=None),
                         dict(mode="slaac", prefix="2001:db8:1::"), dict(mode="slaac", prefixLength=120),
                         dict(mode="slaac", ipAddress="2001:db8::ab11"),
                         dict(mode="slaac", dhcpv6={"startIP": "bad-value", "endIP": "abff"})):
            self.data[LAN]["ipv6"] = dict(LOCAL, **override)
            self.assertTrue(self.perform(change)[0]["isError"])
        self.data[LAN]["ipv6"] = dict(LOCAL, mode="stateless")
        for invalid in (dict(change, start_byte="ff"), dict(change, end_byte="11"),
                        dict(change, start_byte=True), dict(change, lan_mode="dhcpv6")):
            self.assertTrue(self.perform(invalid)[0]["isError"])
        self.data[WAN]["interfaces"][0]["success"] = False
        self.assertTrue(self.perform(change)[0]["isError"])
        self.assertFalse(self.writes)

    def test_mode_only_cannot_bypass_prefix_check(self):
        self.data[LAN]["ipv6"] = dict(LOCAL, mode="slaac", prefix="2001:db8:1::")
        self.assertTrue(self.perform(dict(MODE, lan_mode="dhcpv6"))[0]["isError"])
        self.assertFalse(self.writes)

    def test_enable_pool_stale_hidden_upper_byte(self):
        self.data[LAN]["ipv6"]["mode"] = "stateless"
        self.stale[LAN] = deepcopy(self.data[LAN])
        self.stale[LAN]["ipv6"]["dhcpv6"]["startIP"] = "aa10"
        self.assertTrue(self.perform(dict(POOL, kind=ipv6_settings.ENABLE_POOL))[1]["isError"])
        self.assertFalse(self.writes)

    def test_enable_pool_partial_readback(self):
        self.data[LAN]["ipv6"]["mode"] = "stateless"
        self.after[LAN] = dict(self.data[LAN], ipv6=deepcopy(LOCAL))
        _, last = self.perform(dict(POOL, kind=ipv6_settings.ENABLE_POOL))
        self.assertIn("write_outcome_uncertain", str(last))
        self.assertEqual(len(self.writes), 1)

    def test_enable_pool_timeout_no_retry(self):
        self.data[LAN]["ipv6"]["mode"] = "slaac"
        self.after[LAN] = dict(self.data[LAN], ipv6=deepcopy(LOCAL))
        self.fail_write = True
        _, last = self.perform(dict(POOL, kind=ipv6_settings.ENABLE_POOL, start_byte="10", end_byte="ff"))
        self.assertIn("write_outcome_uncertain", str(last))
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.calls.count(("GET", LAN)), 3)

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


class ActiveTests(MockRouterCase):
    flag = ["--enable-device-action", ipv6_settings.ACTIVE]

    @staticmethod
    def wan(active):
        return dict(interfaces=[dict(id=0, ipv6=dict(UPSTREAM, active=active))])

    def setUp(self):
        super().setUp()
        self.data["/gateway/about"]["serialNo"] = "private-label"
        self.data[LAN] = dict(ipv6=deepcopy(LOCAL))
        self.data[WAN] = self.wan(True)
        self.after[WAN] = self.wan(False)

    def perform(self, active=False, **extra):
        change = dict(kind=ipv6_settings.ACTIVE, active=active, **extra)
        first, second, replay = self.launch(MCP + [ENABLE, *self.flag],
                                            call("preview_router_setting", change), approval(), approval())
        self.assertTrue(replay["isError"])
        self.assertNotIn("2001:", str((first, second)))
        return first, second

    def test_cli_requires_individual_permission(self):
        args = ["apply-setting", ipv6_settings.ACTIVE, *ROUTER, "--active", "off"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        for extra in ([], [*self.flag, "--http"]):
            self.assertNotEqual(self.launch(args + [ENABLE, "--confirm", *extra])[0], 0)
        self.assertFalse(self.writes)
        self.assertEqual(self.launch(args + [ENABLE, "--confirm", *self.flag])[0], 0)
        self.assertEqual(self.writes, [("PUT", "/network/ipv6", {"active": False})])

    def test_enable_only(self):
        self.data[WAN], self.after[WAN] = self.wan(False), self.wan(True)
        first, second = self.perform(True)
        self.assertEqual(json.loads(first["content"][0]["text"])["expires_in_seconds"], 30)
        self.assertIn("applied_readback_verified", str(second))
        self.assertEqual(self.writes, [("PUT", "/network/ipv6", {"active": True})])
        for path in (LAN, WAN):
            self.assertEqual(self.calls.count(("GET", path)), 3)

    def test_reject_ambiguous_or_invalid(self):
        self.assertIn("already_configured", str(self.perform(True)[0]))
        self.assertTrue(self.perform(0)[0]["isError"])
        self.assertTrue(self.perform(lan_mode="off")[0]["isError"])
        self.data[WAN]["interfaces"].append(dict(id=1))
        self.assertTrue(self.perform()[0]["isError"])
        self.data[WAN] = self.wan(True)
        self.data[LAN]["ipv6"]["mode"] = "pass-through"
        self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_stale_lan(self):
        self.stale[LAN] = dict(self.data[LAN], other=True)
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_unrelated_change(self):
        self.after[LAN] = dict(self.data[LAN], other=True)
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)

    def test_timeout_even_if_state_matches(self):
        self.fail_write = True
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.calls.count(("GET", WAN)), 3)
