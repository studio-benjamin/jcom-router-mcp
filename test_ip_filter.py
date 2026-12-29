import json
from unittest.mock import Mock

import ip_filter
from inventory import coverage, read_panel
from jcom_router import SETTING_PREVIEW
from test_existing_change import MockRouterCase, MCP, ENABLE, ROUTER, approval, call

PATH = "/service/portIpFiltering2"
IP = "192.168.1.27"
ANY = "0.0.0.0"
ADD = dict(kind="add_ip_filter", rule_name="private-label", protocol="TCP",
           source_ipv4=IP, source_start=0, source_end=0,
           destination_ipv4=ANY, destination_start=80, destination_end=90)
BODY = dict(name="private-label", active=True, protocol="tcp",
            src=dict(ipAddress=IP, startPort=0, endPort=0),
            dest=dict(ipAddress=ANY, startPort=80, endPort=90))
ROW = dict(BODY, id=3)
TABLE = dict(maxRules=32, filterMode="blacklist", rules=[ROW])
DELETE = dict(kind="delete_ip_filter", rule_id=3)
RENAME = dict(kind="rename_ip_filter", rule_id=3, rule_name="new-label")
TOGGLE = dict(kind="set_ip_filter", rule_id=3, active=False)


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[PATH] = TABLE

    def perform(self, change):
        result = self.launch(MCP + [ENABLE], call("preview_router_setting", change), approval())
        self.assertNotIn(IP, json.dumps(result))
        return result

    def test_metadata(self):
        operations = {r["name"]: r["status"] for r in coverage("service")["operations"]}
        self.assertEqual(operations["port_ipfiltering_create"], "experimental_create")
        for suffix in ("patch", "delete_one"):
            self.assertEqual(operations["port_ipfiltering_" + suffix], "experimental_change")
        schema = SETTING_PREVIEW["inputSchema"]
        for kind, fields in ip_filter.OPERATIONS.items():
            self.assertIn(kind, schema["properties"]["kind"]["enum"])
            item, = [x for x in schema["oneOf"] if x["properties"]["kind"].get("const") == kind]
            self.assertEqual(set(item["required"]), set(fields))

    def test_redaction(self):
        result = read_panel(Mock(return_value=TABLE), ip_filter.READ)
        self.assertEqual(result["settings"]["entries"][0]["rule_id"], 3)
        for value in (IP, "private-label"):
            self.assertNotIn(value, json.dumps(result))

    def test_add(self):
        self.data[PATH] = dict(TABLE, rules=[])
        self.after[PATH] = TABLE
        _, last = self.perform(ADD)
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("POST", PATH, BODY)])

    def test_cli_edit(self):
        args = ["apply-setting", "edit_ip_filter", *ROUTER, "--rule-id", "3", "--protocol", "UDP"]
        for field in ip_filter.FIELDS:
            args.extend(["--" + field.replace("_", "-"), str(ADD[field])])
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.after[PATH] = dict(TABLE, rules=[dict(ROW, protocol="udp")])
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["changes_applied"])
        self.assertEqual(self.writes, [("PUT", PATH + "/3", dict(BODY, protocol="udp"))])

    def test_toggle_table_protocol(self):
        self.verify(TOGGLE, "PUT", PATH + "/3", dict(BODY, active=False, protocol="TCP"),
                    PATH, dict(TABLE, rules=[dict(ROW, active=False)]))

    def test_mcp_rename_preserves_conditions_and_disabled_state(self):
        original = dict(ROW, active=False, protocol="TCP/UDP")
        self.data[PATH] = dict(TABLE, maxRules=1, rules=[original])
        updated = dict(original, name=RENAME["rule_name"])
        self.after[PATH] = dict(self.data[PATH], rules=[updated])
        first, last = self.perform(RENAME)
        for name in (ROW["name"], RENAME["rule_name"]):
            self.assertNotIn(name, json.dumps([first, last]))
        preview = json.loads(first["content"][0]["text"])
        self.assertTrue(preview["name_changed"])
        self.assertEqual(preview["before"], preview["after_proposed"])
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("PUT", PATH + "/3", {k: v for k, v in updated.items() if k != "id"})])
        self.assertEqual(self.calls[-2], ("GET", PATH))

    def test_cli_rename_dry_run_then_unexpected_mode(self):
        args = ["apply-setting", "rename_ip_filter", *ROUTER, "--rule-id", "3", "--rule-name", "demo"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.after[PATH] = dict(TABLE, filterMode="whitelist", rules=[dict(ROW, name="demo")])
        code, result = self.launch(args + [ENABLE, "--confirm"])
        self.assertEqual((code, result["status"]), (1, "write_outcome_uncertain"))
        self.assertEqual(self.writes, [("PUT", PATH + "/3", dict(BODY, name="demo"))])

    def test_rename_noop_and_invalid(self):
        first, last = self.perform(dict(RENAME, rule_name=ROW["name"]))
        result = json.loads(first["content"][0]["text"])
        self.assertEqual(result["status"], "already_configured")
        self.assertFalse(result["name_changed"])
        self.assertTrue(last["isError"])
        for bad in (dict(rule_name="bad/name"), dict(rule_name="x" * 33), dict(rule_name=""),
                    dict(rule_id=True), dict(active=False), dict(rule_id=99)):
            self.assertTrue(self.perform(dict(RENAME, **bad))[0]["isError"])
        self.data[PATH] = dict(TABLE, rules=[ROW, dict(ROW, id=4, name="NEW-LABEL", protocol="udp")])
        self.assertTrue(self.perform(RENAME)[0]["isError"])
        self.assertFalse(self.writes)

    def test_rename_stale_name(self):
        self.stale[PATH] = dict(TABLE, rules=[dict(ROW, name="changed")])
        self.assertTrue(self.perform(RENAME)[1]["isError"])
        self.assertFalse(self.writes)

    def test_failed_table_blocks_writes(self):
        for failure in (dict(success=False), dict(error="private"), dict(errors=["private"])):
            self.data[PATH] = dict(TABLE, **failure)
            first, _ = self.perform(RENAME)
            self.assertTrue(first["isError"])
            self.assertNotIn("private", str(first))
        self.assertFalse(self.writes)

    def test_delete_uses_distinct_path(self):
        self.after[PATH] = dict(TABLE, rules=[])
        _, last = self.perform(DELETE)
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("DELETE", "/service/portIpFiltering/3", {})])
        self.assertEqual(self.calls[-2], ("GET", PATH))

    def test_bad_input_and_overlap(self):
        for override in (dict(source_ipv4=ANY), dict(source_ipv4="192.168.1.1"),
                         dict(destination_start=True), dict(destination_end=65536),
                         dict(destination_start=0), dict(destination_start=91),
                         dict(source_ipv4="192.168.2.5"), dict(protocol="TCP/UDP", destination_start=90),
                         dict(protocol="TCP"), dict(rule_name="private-label", protocol="UDP")):
            self.assertTrue(self.perform(dict(dict(ADD, rule_name="new"), **override))[0]["isError"])
        self.assertFalse(self.writes)

    def test_noop(self):
        first, last = self.perform(dict(TOGGLE, active=True))
        self.assertEqual(json.loads(first["content"][0]["text"])["status"], "already_configured")
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_malformed(self):
        for table in (dict(TABLE, rules=[ROW, ROW]), dict(TABLE, filterMode=None),
                      dict(TABLE, rules=[dict(ROW, unknown=True)])):
            self.data[PATH] = table
            self.assertTrue(self.perform(DELETE)[0]["isError"])
        self.assertFalse(self.writes)

    def test_stale_mode(self):
        self.stale[PATH] = dict(TABLE, filterMode="whitelist")
        self.assertTrue(self.perform(DELETE)[1]["isError"])
        self.assertFalse(self.writes)

    def test_unknown_no_retry(self):
        self.fail_write = True
        self.after[PATH] = dict(TABLE, rules=[], maxRules=30)
        _, last = self.perform(DELETE)
        self.assertEqual(json.loads(last["content"][0]["text"])["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)
