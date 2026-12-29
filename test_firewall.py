from copy import deepcopy
import json
from unittest.mock import Mock

import firewall
from existing_change import ChangeSession
from inventory import coverage, read_panel
from jcom_router import SETTING_PREVIEW
from test_existing_change import MockRouterCase, MCP, ENABLE, ROUTER, approval, call

V4 = "/security/firewall/ipv4"
V6 = "/security/firewall/ipv6"
RULE = {"serviceType": "private-label"}
BLOCKS = {"HTTP": True, "ICMP": False, "P2P": True, "IDENT": False, "Multicast": False}
TABLE4 = dict(active=True, level="advanced", blocks=dict(BLOCKS, ipFlood=True),
              rules={"high": [RULE], "advanced": []})
TABLE6 = dict(active=True, level="default", blocks=BLOCKS, rules=[RULE])
CHANGE = dict(kind="set_firewall_ipv4", block="ICMP", blocked=True)
LEVEL = dict(kind="set_firewall_ipv6", level="advanced")


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[V4] = deepcopy(TABLE4)
        self.data[V6] = deepcopy(TABLE6)

    def perform(self, change):
        return self.launch(MCP + [ENABLE], call("preview_router_setting", change), approval())

    def test_selected_port_lookup_cli_mcp(self):
        rule = dict(RULE, id=7, protocol="TCP/UDP", startPort=80, endPort=90)
        self.data[V4]["rules"] = {"advanced": [rule, dict(rule, id=8, protocol="UDP"),
                                               dict(rule, id=9, startPort=0, endPort=0)],
                                  "high": [dict(rule, id=10)]}
        self.data[V6] = dict(TABLE6, active=False, rules=[dict(rule, protocol="TCP"), RULE])
        code, cli = self.launch(["screen", "FIREWALL", *ROUTER, "--port", "90", "--protocol", "TCP"])
        self.assertEqual(code, 0)
        args = dict(screen="FIREWALL", port=90, protocol="TCP")
        reply, = self.launch(MCP, call("read_router_screen", args))
        self.assertEqual(cli, json.loads(reply["content"][0]["text"]))
        v4, v6 = cli["panels"]["ipv4"], cli["panels"]["ipv6"]
        self.assertEqual(v4["matches"], [dict(protocol="TCP/UDP", ports=[80, 90], rule_id=7)])
        self.assertEqual(v4["unknown_count"], 1)
        public = dict(protocol="TCP/UDP", ports=[80, 90])
        self.assertEqual(v4["level_comparison"], {
            "high": dict(matches=[public], unknown_count=0), "medium": None, "low": None,
            "advanced": dict(matches=[public], unknown_count=1)})
        self.assertNotIn("level_comparison", v6)
        for path in (V4, V6):
            self.assertEqual(self.calls.count(("GET", path)), 2)
        self.assertFalse(v6["active"])
        self.assertEqual(v6["matches"], [dict(protocol="TCP", ports=[80, 90])])
        self.assertEqual(v6["unknown_count"], 1)
        self.assertNotIn("private-label", str(cli))
        self.assertNotIn(("GET", "/security/firewall"), self.calls)
        self.assertFalse(self.writes)

    def test_port_comparison_without_selected_table(self):
        rule = dict(RULE, id=7, protocol="udp", startPort=53, endPort=53)
        self.data[V4] = dict(TABLE4, active=False, level="low",
                             rules={"advanced": [rule], "medium": [], "high": [RULE]})
        args = dict(screen="FIREWALL", port=53, protocol="UDP")
        reply, = self.launch(MCP + [ENABLE], call("read_router_screen", args))
        report = json.loads(reply["content"][0]["text"])
        self.assertEqual(report["unavailable"], ["firewall_ipv4_get"])
        v4 = report["panels"]["ipv4"]
        self.assertIsNone(v4["matches"])
        self.assertIsNone(v4["unknown_count"])
        self.assertFalse(v4["active"])
        self.assertEqual(v4["level_comparison"], {
            "low": None, "medium": dict(matches=[], unknown_count=0),
            "high": dict(matches=[], unknown_count=1),
            "advanced": dict(matches=[dict(protocol="UDP", ports=[53, 53])], unknown_count=0)})
        self.assertNotIn("rule_id", str(v4))
        self.assertNotIn("private-label", str(report))
        self.assertFalse(self.writes)

    def test_port_comparison_rejects_failed_unselected_rule(self):
        self.data[V4]["rules"]["high"] = [dict(RULE, errorCode=1)]
        _, report = self.launch(["screen", "FIREWALL", *ROUTER, "--port", "80", "--protocol", "TCP"])
        self.assertNotIn("ipv4", report["panels"])
        self.assertEqual(report["unavailable"], ["firewall_ipv4_get"])
        self.assertFalse(self.writes)

    def test_lookup_missing_rules_is_not_empty(self):
        self.data[V4]["rules"] = {}
        self.data[V6]["rules"] = []
        _, cli = self.launch(["screen", "FIREWALL", *ROUTER, "--port", "1", "--protocol", "UDP"])
        self.assertEqual(cli["unavailable"], ["firewall_ipv4_get"])
        self.assertEqual(cli["panels"]["ipv6"]["matches"], [])
        self.assertNotIn("ipv4", cli["panels"])

    def test_lookup_invalid_before_login(self):
        for options in (dict(port=80), dict(protocol="TCP"), dict(protocol="TCP", port=True),
                        dict(protocol="TCP", port=65536), dict(protocol="BOTH", port=1)):
            reply, = self.launch(MCP, call("read_router_screen", dict(screen="FIREWALL", **options)))
            self.assertTrue(reply["isError"])
        self.assertFalse(self.calls)

    def test_metadata_and_masking(self):
        operations = {r["name"]: r["status"] for r in coverage("security")["operations"]}
        for family in firewall.LEVELS:
            self.assertEqual(operations["firewall_" + family + "_update"], "experimental_change")
            schemas = [x for x in SETTING_PREVIEW["inputSchema"]["oneOf"]
                       if x["properties"]["kind"].get("const") == "set_firewall_" + family]
            self.assertEqual(len(schemas), 3)
            self.assertEqual(set(schemas[1]["properties"]["level"]["enum"]), set(firewall.LEVELS[family]))
            self.assertEqual(schemas[2]["properties"]["block"]["enum"], list(firewall.FAMILY_BLOCKS[family]))
        self.assertEqual(operations["firewall_update"], "unverified")
        result = read_panel(Mock(return_value=TABLE4), "firewall_ipv4_get")
        self.assertNotIn("private-label", json.dumps(result))
        self.assertEqual(result["settings"]["level"], "advanced")

    def test_mcp_one_block(self):
        blocks = dict(TABLE4["blocks"], ICMP=True)
        self.after[V4] = dict(TABLE4, blocks=blocks)
        first, last = self.perform(CHANGE)
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("PUT", V4, dict(active=True, level="advanced", blocks=blocks))])
        self.assertEqual(self.calls.count(("GET", V4)), 3)
        self.check_cli(CHANGE)
        self.assertNotIn(("GET", V6), self.calls)

    def test_cli_level_dry_run_and_apply(self):
        args = ["apply-setting", "set_firewall_ipv6", *ROUTER, "--level", "advanced"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.after[V6] = dict(TABLE6, level="advanced")
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["changes_applied"])
        self.assertEqual(self.writes, [("PUT", V6, dict(active=True, level="advanced", blocks=BLOCKS))])

    def test_cli_block_off(self):
        args = ["preview-setting", "set_firewall_ipv4", *ROUTER, "--block", "HTTP", "--blocked", "off"]
        self.assertFalse(self.launch(args)[1]["after_proposed"]["blocks"]["HTTP"])
        self.assertFalse(self.writes)

    def test_toggle_and_warning(self):
        self.after[V6] = dict(TABLE6, active=False)
        first, last = self.perform(dict(kind="set_firewall_ipv6", active=False))
        self.assertIn("無効", json.loads(first["content"][0]["text"])["warnings"][-1])
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("PUT", V6, dict(active=False, level="default", blocks=BLOCKS))])

    def test_wrong_mode_and_invalid(self):
        for change in (dict(LEVEL, level="high"), dict(CHANGE, kind="set_firewall_ipv6"),
                       dict(CHANGE, active=True), dict(CHANGE, block="ipSpoofing"), dict(CHANGE, blocked=1),
                       dict(kind="set_firewall_ipv4", level="default"), dict(LEVEL, rules=[])):
            self.assertTrue(self.perform(change)[0]["isError"])
        self.data[V4]["active"] = False
        self.assertTrue(self.perform(CHANGE)[0]["isError"])
        self.assertFalse(self.writes)

    def test_custom_requires_known_controls(self):
        self.data[V6] = dict(TABLE6, blocks={})
        self.assertTrue(self.perform(LEVEL)[0]["isError"])
        self.assertFalse(self.writes)

    def test_noop(self):
        first, last = self.perform(dict(CHANGE, blocked=False))
        self.assertEqual(json.loads(first["content"][0]["text"])["status"], "already_configured")
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_unrecognized(self):
        for table in (dict(TABLE4, password="private-label"), dict(TABLE4, rules=[]),
                      dict(TABLE4, blocks={"ICMP": 0}), dict(TABLE4, blocks={})):
            self.data[V4] = table
            self.assertTrue(self.perform(CHANGE)[0]["isError"])
        self.assertFalse(self.writes)

    def test_stale_hidden_rule(self):
        self.stale[V4] = dict(TABLE4, rules={"high": [], "advanced": []})
        self.assertTrue(self.perform(CHANGE)[1]["isError"])
        self.assertFalse(self.writes)

    def test_readback_rule_drift_no_retry(self):
        self.fail_write = True
        self.after[V6] = dict(TABLE6, rules=[], level="advanced")
        _, last = self.perform(LEVEL)
        self.assertEqual(json.loads(last["content"][0]["text"])["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.calls[-2], ("GET", V6))

    def test_ipv4_extended_blocks(self):
        self.data[V4]["blocks"]["ipSpoofing"] = False
        for field in firewall.EXPERIMENTAL:
            with self.subTest(field=field):
                self.writes.clear()
                blocks = dict(self.data[V4]["blocks"])
                blocks[field] = not blocks[field]
                self.after[V4] = dict(TABLE4, blocks=blocks)
                first, last = self.perform(dict(CHANGE, block=field, blocked=blocks[field]))
                self.assertIn("未確認", first["content"][0]["text"])
                self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
                self.assertEqual(self.writes, [("PUT", V4, dict(active=True, level="advanced", blocks=blocks))])

    def test_ipv6_multicast_cli(self):
        self.data[V6]["level"] = "advanced"
        args = ["apply-setting", "set_firewall_ipv6", *ROUTER, "--block", "Multicast", "--blocked", "on"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        blocks = dict(BLOCKS, Multicast=True)
        self.after[V6] = dict(self.data[V6], blocks=blocks)
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["settings_match"])
        self.assertEqual(self.writes, [("PUT", V6, dict(active=True, level="advanced", blocks=blocks))])

    def test_reject_ipv4_only_on_ipv6(self):
        self.data[V6]["level"] = "advanced"
        for field in ("ipFlood", "ipSpoofing"):
            self.assertTrue(self.perform(dict(CHANGE, kind="set_firewall_ipv6", block=field))[0]["isError"])
        self.assertFalse(self.writes)

    def test_private_rules_not_retained_and_negative_ack(self):
        session = ChangeSession()
        after = dict(TABLE4, blocks=dict(TABLE4["blocks"], Multicast=True))
        request = Mock(side_effect=[TABLE4, TABLE4, {"success": False}, after])
        change = dict(CHANGE, block="Multicast")
        first = session.evaluate(request, change, "2.1.5")
        self.assertNotIn("private-label", repr(session.pending))
        saved, plan, deadline = session.consume(first["preview_id"], True)
        result = session.evaluate(request, saved, "2.1.5", approved=(plan, deadline))
        self.assertTrue(result["settings_match"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertEqual(request.call_count, 4)

    def test_timeout_with_matching_readback(self):
        self.fail_write = True
        self.after[V4] = dict(TABLE4, blocks=dict(TABLE4["blocks"], ipFlood=False))
        _, last = self.perform(dict(CHANGE, block="ipFlood", blocked=False))
        result = json.loads(last["content"][0]["text"])
        self.assertTrue(result["settings_match"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)


class RuleDisplayTests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data["/security/firewall"] = {"active": True}
        self.first = dict(RULE, id=3, protocol="tcp", startPort=80, endPort=81, address="private-label")
        self.data[V4] = dict(TABLE4, rules={"high": [dict(self.first, id=9, startPort=22, endPort=22)],
                                          "advanced": [self.first]})
        self.data[V6] = dict(TABLE6, rules=[dict(self.first, protocol="udp", startPort=53, endPort=53)])

    def test_ipv4_service_display_uses_known_definitions_only(self):
        rule = dict(self.first, serviceType="HTTP", endPort=80)
        rows = [rule, dict(rule, protocol="UDP"), dict(rule, endPort=81),
                dict(rule, serviceType="private-label"), dict(rule, serviceType=["HTTP"])]
        self.data[V4] = dict(TABLE4, rules={"advanced": rows})
        code, cli = self.launch(["get", "firewall_ipv4_get", *ROUTER])
        self.assertEqual(code, 0)
        reply, = self.launch(MCP, call("read_router_screen", {"screen": "FIREWALL"}))
        panel = json.loads(reply["content"][0]["text"])["panels"]["firewall_ipv4_get"]
        self.assertEqual(panel, cli["settings"])
        for group in (panel["selected_rules"], panel["level_comparison"]["advanced"]["rules"]):
            self.assertEqual([r.get("service_preset") for r in group], ["HTTP", None, None, None, None])
        self.assertNotIn("private-label", str(panel))
        self.assertFalse(self.writes)

    def test_cli_mcp_redacted_selected_tables(self):
        code, cli = self.launch(["screen", "FIREWALL", *ROUTER])
        self.assertEqual(code, 0)
        reply, = self.launch(MCP, call("read_router_screen", {"screen": "FIREWALL"}))
        self.assertEqual(json.loads(reply["content"][0]["text"]), cli)
        v4, v6 = (cli["panels"][key] for key in ("firewall_ipv4_get", "firewall_ipv6_get"))
        self.assertEqual(v4["selected_rules"], [dict(rule_id=3, protocol="TCP", ports=[80, 81])])
        self.assertEqual(v6["selected_rules"], [dict(protocol="UDP", ports=[53, 53])])
        self.assertEqual(v4["level_policy"], dict(lan_to_wan="allow_all", wan_to_lan="ids_optional_blocks"))
        self.assertEqual(v6["level_policy"]["wan_to_lan"], "ids_block_unrelated")
        for path in (V4, V6):
            self.assertEqual(self.calls.count(("GET", path)), 2)
        self.assertFalse(self.writes)

    def test_compare_levels_without_changing_disabled_firewall(self):
        self.data[V4] = dict(TABLE4, active=False, level="low", rules={
            "high": [dict(self.first, serviceType="private-label")], "medium": [],
            "advanced": [dict(self.first, id=7, protocol="private-label", startPort=-1)]})
        _, cli = self.launch(["screen", "FIREWALL", *ROUTER])
        reply, = self.launch(MCP, call("read_router_screen", {"screen": "FIREWALL"}))
        self.assertEqual(json.loads(reply["content"][0]["text"]), cli)
        self.assertNotIn("private-label", str(reply))
        panel = cli["panels"]["firewall_ipv4_get"]
        self.assertFalse(panel["active"])
        self.assertEqual(panel["level"], "low")
        levels = panel["level_comparison"]
        self.assertEqual(set(levels), {"high", "medium", "low", "advanced"})
        self.assertEqual(levels["high"]["rules"], [{"protocol": "TCP", "ports": [80, 81]}])
        self.assertEqual(levels["advanced"]["rules"], [{"protocol": None, "ports": None}])
        self.assertEqual(levels["medium"]["rules"], [])
        self.assertIsNone(levels["low"]["rules"])
        self.assertEqual(levels["medium"]["lan_to_wan"], "ids_block_unrelated")
        v6 = cli["panels"]["firewall_ipv6_get"]["level_comparison"]
        self.assertEqual(set(v6), {"default", "advanced"})
        self.assertEqual(v6["advanced"]["wan_to_lan"], "ids_optional_blocks")
        self.assertNotIn("rules", v6["default"])
        for path in (V4, V6):
            self.assertEqual(self.calls.count(("GET", path)), 2)
        self.assertFalse(self.writes)

    def test_preview_uses_proposed_level_and_no_other_rows(self):
        code, reply = self.launch(["preview-setting", "set_firewall_ipv4", *ROUTER, "--level", "high"])
        self.assertEqual(code, 0)
        after = reply["after_proposed"]
        self.assertNotIn("level_comparison", after)
        self.assertEqual(after["selected_rules"], [dict(protocol="TCP", ports=[22, 22])])
        self.assertEqual(after["level_policy"]["lan_to_wan"], "allow_listed_services")
        self.assertEqual(reply["before"]["selected_rules"][0]["rule_id"], 3)
        self.assertFalse(self.writes)

    def test_absent_empty_disabled_and_unknown_values(self):
        for rules, expected in (({}, None), ({"low": []}, []),
                                ({"low": [dict(RULE, protocol="ICMP", startPort=0, endPort=0)]},
                                 [dict(protocol="ICMP", ports=[])]),
                                ({"low": [dict(RULE, protocol="private-label", startPort=True, endPort=5)]},
                                 [dict(protocol=None, ports=None)])):
            summary = firewall.describe(dict(TABLE4, active=False, level="low", rules=rules), "ipv4")
            self.assertFalse(summary["active"])
            self.assertEqual(summary["selected_rules"], expected)
            self.assertEqual(summary["level_policy"]["wan_to_lan"], "ids_block_listed_services")

    def test_ids_suppressed_when_shared_between_levels(self):
        self.data[V4]["rules"]["high"][0]["id"] = 3
        summary = firewall.describe(self.data[V4], "ipv4")
        self.assertNotIn("advanced_rule_ids", summary)
        self.assertNotIn("rule_id", summary["selected_rules"][0])

    def test_failed_rule_is_not_an_empty_list_or_valid_preview(self):
        self.first["success"] = False
        panel = read_panel(Mock(return_value=self.data[V4]), "firewall_ipv4_get")
        self.assertEqual(panel["settings"], {"format_unavailable": True})
        first, last = self.launch(MCP + [ENABLE], call("preview_router_setting", CHANGE), approval())
        self.assertTrue(first["isError"] and last["isError"])
        self.assertFalse(self.writes)
