"""HTTP-boundary tests for both sides of the trigger/static forwarding check."""
import json
from unittest.mock import Mock

from inventory import SCREENS, coverage, read_panel
from port_trigger import FIELDS, OPERATIONS, READ
from jcom_router import SETTING_PREVIEW
from test_change_contract import FORWARD, FWD
from test_existing_change import MockRouterCase, ENABLE, MCP, ROUTER, approval, call

PATH = "/service/portTriggering"
STATIC = "/service/portForwarding"
UPNP = "/service/upnp/portmapping"
RANGES = dict(trigger_start=3040, trigger_end=3050, trigger_protocol="TCP",
              forward_start=50000, forward_end=50010, forward_protocol="UDP")
ADD = dict(RANGES, kind="add_port_trigger", rule_name="private-label")
BODY = {"active": True, "description": "private-label",
        "triggered": {"startRange": 3040, "endRange": 3050, "protocol": "tcp"},
        "forwarded": {"startRange": 50000, "endRange": 50010, "protocol": "udp"}}
ROW = dict(BODY, id=7)
TABLE = {"active": True, "maxRules": 12, "rules": []}


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[PATH] = dict(TABLE)

    def perform(self, change):
        return self.launch(MCP + [ENABLE], call("preview_router_setting", change), approval())

    def test_lookup_both_directions_cli_mcp(self):
        both = dict(ROW["triggered"], protocol="TCP/UDP")
        self.data[PATH] = dict(TABLE, active=False, rules=[
            ROW, dict(ROW, id=8, active=False, forwarded=both),
            dict(ROW, id=9, triggered=ROW["forwarded"], forwarded=both)])
        code, report = self.launch(["screen", "PORT_TRIGGERING", *ROUTER, "--port", "3050", "--protocol", "TCP"])
        self.assertEqual(code, 0)
        args = dict(screen="PORT_TRIGGERING", port=3050, protocol="TCP")
        reply, = self.launch(MCP, call("read_router_screen", args))
        self.assertEqual(report, json.loads(reply["content"][0]["text"]))
        panel = report["panels"]["rule_matches"]
        self.assertFalse(panel["active"])
        self.assertEqual([(r["rule_id"], r["matched_ranges"]) for r in panel["matches"]],
                         [(7, ["trigger"]), (8, ["trigger", "forward"]), (9, ["forward"])])
        self.assertFalse(panel["matches"][1]["active"])
        self.assertNotIn("private-label", str(report))
        self.assertEqual(self.calls.count(("GET", PATH)), 2)
        self.assertNotIn(("GET", STATIC), self.calls)
        self.assertNotIn(("GET", UPNP), self.calls)
        self.assertFalse(self.writes)

    def test_lookup_distinguishes_no_match_from_bad_table(self):
        args = ["screen", "PORT_TRIGGERING", *ROUTER, "--port", "3040", "--protocol", "UDP"]
        self.data[PATH] = {"rules": [ROW]}
        report = self.launch(args)[1]
        self.assertEqual(report["panels"]["rule_matches"], dict(active=None, matches=[]))
        self.data[PATH] = dict(TABLE, rules=[ROW, ROW])
        report = self.launch(args)[1]
        self.assertEqual(report["unavailable"], [READ])
        self.assertFalse(report["panels"] or self.writes)

    def test_invalid_lookup_rejected_before_login(self):
        for fields in (dict(port=80), dict(protocol="TCP"), dict(port=0, protocol="TCP"),
                       dict(port=True, protocol="UDP"), dict(port=80, protocol="TCP/UDP")):
            args = dict(screen="PORT_TRIGGERING", **fields)
            reply, = self.launch(MCP, call("read_router_screen", args))
            self.assertTrue(reply["isError"])
        self.assertFalse(self.calls)

    def test_metadata(self):
        screen = SCREENS["PORT_TRIGGERING"]
        self.assertEqual({screen["experimental_creation"], *screen["experimental_change"]}, set(OPERATIONS))
        schema = SETTING_PREVIEW["inputSchema"]
        for kind, fields in OPERATIONS.items():
            self.assertIn(kind, schema["properties"]["kind"]["enum"])
            entry, = [item for item in schema["oneOf"] if item["properties"]["kind"].get("const") == kind]
            if kind == "edit_port_trigger":
                self.assertEqual(entry["required"], ["kind", "rule_id"])
                self.assertEqual(entry["minProperties"], 3)
                self.assertEqual(set(entry["propertyNames"]["enum"]), {"kind", *fields})
            else:
                self.assertEqual(set(entry["required"]), set(fields))
        apis = {r["name"]: r["status"] for r in coverage("service")["operations"]}
        self.assertEqual(apis["porttriggering_active"], "unverified")
        self.assertEqual(apis["porttriggering_create"], "experimental_create")
        for method in ("patch", "delete_one"):
            self.assertEqual(apis["porttriggering_" + method], "experimental_change")

    def test_add(self):
        self.after[PATH] = dict(TABLE, rules=[ROW])
        first, last = self.perform(ADD)
        self.assertIn("preview_id", first["content"][0]["text"])
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("POST", PATH, BODY)])
        self.assertEqual(self.calls.count(("GET", STATIC)), 3)
        self.assertEqual(self.calls.count(("GET", UPNP)), 3)
        self.assertEqual(self.calls[-4:-1], [("GET", PATH), ("GET", STATIC), ("GET", UPNP)])
        self.check_cli(ADD)

    def test_cli_dry_run_and_edit(self):
        self.data[PATH]["rules"] = [dict(ROW, triggered=dict(ROW["triggered"], startRange=3000))]
        self.after[PATH] = dict(TABLE, rules=[ROW])
        args = ["apply-setting", "edit_port_trigger", *ROUTER, "--rule-id", "7"]
        for key in FIELDS:
            args.extend(["--" + key.replace("_", "-"), str(RANGES[key])])
        result = self.launch(args)[1]
        self.assertEqual(result["before"]["trigger"]["start"], 3000)
        self.assertFalse(self.writes)
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["changes_applied"])
        self.assertEqual(self.writes, [("PUT", PATH + "/7", ROW)])

    def test_partial_edit_mcp_preserves_wire_values(self):
        row = dict(ROW, active=False, triggered=dict(ROW["triggered"], startRange="3040", protocol="TCP"))
        self.data[PATH] = dict(TABLE, rules=[row])
        updated = dict(row, forwarded=dict(row["forwarded"], endRange=50012))
        self.after[PATH] = dict(TABLE, rules=[updated])
        change = dict(kind="edit_port_trigger", rule_id=7, forward_end=50012)
        first, last, replay = self.launch(MCP + [ENABLE], call("preview_router_setting", change),
                                          approval(), approval())
        report = json.loads(first["content"][0]["text"])
        self.assertEqual(report["changed_fields"], ["forward_end"])
        self.assertEqual(report["before"]["trigger"], report["after_proposed"]["trigger"])
        self.assertFalse(report["after_proposed"]["active"])
        self.assertIn("applied_readback_verified", str(last))
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("PUT", PATH + "/7", updated)])

    def test_partial_edit_cli_opt_in(self):
        self.data[PATH] = dict(TABLE, rules=[ROW])
        updated = dict(ROW, triggered=dict(ROW["triggered"], protocol="udp"))
        self.after[PATH] = dict(TABLE, rules=[updated])
        args = ["apply-setting", "edit_port_trigger", *ROUTER, "--rule-id", "7", "--trigger-protocol", "UDP"]
        for flags in ([], [ENABLE], ["--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.assertEqual(self.launch(args + [ENABLE, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("PUT", PATH + "/7", updated)])

    def test_partial_invalid_or_conflicting(self):
        self.data[PATH] = dict(TABLE, rules=[ROW])
        self.data[UPNP] = [{"externalPort": 50011, "protocol": "UDP"}]
        for fields in ({}, dict(trigger_start=3051), dict(forward_end=49999), dict(forward_end=50011),
                       dict(trigger_end=True), dict(rule_name="new"), dict(active=False), dict(forward_start="1")):
            self.assertTrue(self.perform(dict(kind="edit_port_trigger", rule_id=7, **fields))[0]["isError"])
        self.assertFalse(self.writes)

    def test_partial_omitted_field_drift(self):
        self.data[PATH] = dict(TABLE, rules=[ROW])
        self.stale[PATH] = dict(TABLE, rules=[dict(ROW, active=False)])
        first, last = self.perform(dict(kind="edit_port_trigger", rule_id=7, forward_end=50009))
        self.assertIn("preview_id", str(first))
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_nonconflicting_external_change_before_approval(self):
        self.stale[UPNP] = [{"externalPort": 60000, "protocol": "UDP"}]
        first, last = self.perform(ADD)
        self.assertIn("preview_id", str(first))
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_external_drift_after_write(self):
        self.after[PATH] = dict(TABLE, rules=[ROW])
        self.after[STATIC] = {"rules": [{"externalPort": 60000, "protocol": "TCP"}]}
        _, last = self.perform(ADD)
        report = json.loads(last["content"][0]["text"])
        self.assertEqual(report["status"], "write_outcome_uncertain")
        self.assertFalse(report["settings_match"])
        self.assertEqual(self.writes, [("POST", PATH, BODY)])

    def test_external_error_blocks_write(self):
        self.data[UPNP] = [{"externalPort": 60000, "protocol": "TCP", "errorCode": 1}]
        self.assertTrue(self.perform(ADD)[0]["isError"])
        self.assertFalse(self.writes)

    def test_disable(self):
        self.data[PATH]["rules"] = [ROW]
        self.after[PATH] = dict(TABLE, rules=[dict(ROW, active=False)])
        _, last = self.perform(dict(kind="set_port_trigger", rule_id=7, active=False))
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("PUT", PATH + "/7", dict(ROW, active=False,
            triggered=dict(startRange="3040", endRange="3050", protocol="tcp"),
            forwarded=dict(startRange="50000", endRange="50010", protocol="udp")))])
        self.assertNotIn(("GET", STATIC), self.calls)
        self.check_cli(dict(kind="set_port_trigger", rule_id=7, active=False))

    def test_rename_preserves_disabled_rule_and_hides_names(self):
        row = dict(ROW, active=False, triggered=dict(ROW["triggered"], startRange="3040"))
        self.data[PATH] = dict(TABLE, rules=[row], maxRules=1)
        updated = dict(row, description="new-label")
        self.after[PATH] = dict(self.data[PATH], rules=[updated])
        first, last = self.perform(dict(kind="rename_port_trigger", rule_id=7, rule_name="new-label"))
        for label in ("private-label", "new-label"):
            self.assertNotIn(label, json.dumps([first, last]))
        preview = json.loads(first["content"][0]["text"])
        self.assertFalse(preview["before"]["name_matches"])
        self.assertTrue(preview["after_proposed"]["name_matches"])
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("PUT", PATH + "/7", updated)])
        self.assertEqual(self.calls[-2], ("GET", PATH))

    def test_cli_rename_dry_run_and_unexpected_readback(self):
        self.data[PATH]["rules"] = [ROW]
        args = ["apply-setting", "rename_port_trigger", *ROUTER, "--rule-id", "7", "--rule-name", "demo"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.after[PATH] = dict(TABLE, rules=[dict(ROW, description="demo", active=False)])
        code, result = self.launch(args + [ENABLE, "--confirm"])
        self.assertEqual((code, result["status"]), (1, "write_outcome_uncertain"))
        self.assertEqual(self.writes, [("PUT", PATH + "/7", dict(ROW, description="demo"))])

    def test_rename_rejects_duplicates_invalid_names_and_stale_row(self):
        self.data[PATH]["rules"] = [ROW, dict(ROW, id=8, description="Other")]
        change = dict(kind="rename_port_trigger", rule_id=7, rule_name="demo")
        for name in ("OTHER", "bad/name", "", "x"*17):
            self.assertTrue(self.perform(dict(change, rule_name=name))[0]["isError"])
        first, last = self.perform(dict(change, rule_name=ROW["description"]))
        self.assertEqual(json.loads(first["content"][0]["text"])["status"], "already_configured")
        self.assertTrue(last["isError"])
        self.calls.clear()
        self.stale[PATH] = dict(TABLE, rules=[dict(ROW, description="changed"), self.data[PATH]["rules"][1]])
        self.assertTrue(self.perform(change)[1]["isError"])
        self.assertFalse(self.writes)

    def test_delete(self):
        self.data[PATH]["rules"] = [ROW]
        self.after[PATH] = TABLE
        _, last = self.perform(dict(kind="delete_port_trigger", rule_id=7))
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("DELETE", PATH + "/7", {})])
        self.check_cli(dict(kind="delete_port_trigger", rule_id=7))

    def test_trigger_conflict_either_side(self):
        self.data[PATH]["rules"] = [ROW]
        for override in (dict(trigger_start=3050, trigger_end=3060, forward_protocol="TCP"),
                         dict(trigger_protocol="UDP", forward_start=50010, forward_end=50100),
                         dict(trigger_protocol="TCP/UDP", forward_protocol="TCP")):
            first, _ = self.perform(dict(ADD, rule_name="different", **override))
            self.assertTrue(first["isError"])
        self.assertFalse(self.writes)
        change = dict(ADD, rule_name="different", trigger_protocol="UDP", forward_protocol="TCP")
        result = self.launch(MCP, call("preview_router_setting", change))[0]
        self.assertEqual(json.loads(result["content"][0]["text"])["status"], "preview_only")

    def test_static_and_upnp_conflicts(self):
        self.data[STATIC] = {"rules": [FWD]}
        self.assertTrue(self.perform(ADD)[0]["isError"])
        self.data[STATIC] = {"rules": []}
        self.data[UPNP] = [{"externalPort": 50010, "protocol": "BOTH"}]
        self.assertTrue(self.perform(ADD)[0]["isError"])
        self.data[UPNP] = [{"externalPort": "unknown"}]
        self.assertTrue(self.perform(ADD)[0]["isError"])
        self.assertFalse(self.writes)

    def test_new_conflict_after_approval(self):
        self.stale[UPNP] = [{"externalPort": 50005, "protocol": "UDP"}]
        first, last = self.perform(ADD)
        self.assertIn("preview_id", first["content"][0]["text"])
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_reverse_static_guard(self):
        self.data[PATH]["rules"] = [ROW]
        messages = [call("prepare_router_change", FORWARD),
                    call("apply_router_creation", dict(FORWARD, rule_label="demo", confirm=True))]
        for reply in self.launch(MCP + ["--enable-experimental-creation"], *messages):
            result = json.loads(reply["content"][0]["text"])
            self.assertEqual(result["status"], "review")
            self.assertEqual(result["before"]["conflicting_rules"][0]["source"], "trigger")
        self.assertFalse(self.writes)

    def test_idempotent_and_bad_input(self):
        self.data[PATH]["rules"] = [ROW]
        first, last = self.perform(dict(RANGES, kind="edit_port_trigger", rule_id=7))
        self.assertEqual(json.loads(first["content"][0]["text"])["status"], "already_configured")
        self.assertTrue(last["isError"])
        for bad in (dict(trigger_start=True), dict(forward_end=65536), dict(trigger_protocol="ANY"),
                    dict(trigger_start=3051), dict(rule_name="x" * 17), dict(path="/bad")):
            self.assertTrue(self.perform(dict(ADD, **bad))[0]["isError"])
        self.assertFalse(self.writes)

    def test_malformed_inactive_and_full_table(self):
        for table in (dict(TABLE, active=False), dict(TABLE, maxRules=0), {"rules": [], "maxRules": 12},
                      dict(TABLE, rules=[ROW, ROW]), dict(TABLE, rules=[dict(ROW, forwarded={})])):
            self.data[PATH] = table
            self.assertTrue(self.perform(ADD)[0]["isError"])
        self.assertFalse(self.writes)

    def test_mask_description_and_normalize(self):
        row = dict(ROW, triggered=dict(ROW["triggered"], startRange="3040"))
        result = read_panel(Mock(return_value=dict(TABLE, rules=[row])), READ)
        self.assertNotIn("private-label", json.dumps(result))
        self.assertEqual(result["settings"]["entries"][0]["trigger"]["start"], 3040)

    def test_uncertain_no_retry(self):
        self.fail_write = True
        self.after[PATH] = None
        _, last = self.perform(ADD)
        result = json.loads(last["content"][0]["text"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.calls[-2], ("GET", PATH))
