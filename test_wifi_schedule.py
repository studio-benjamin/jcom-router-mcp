import json
from unittest.mock import Mock

from inventory import coverage, read_panel
from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, approval, call
from wifi_schedule import ADD, EDIT, READ

PATH = "/wifi/deactivation"
FLAG = "--enable-device-action"
ROW = dict(id=3, active=True, day=["tue"], startTime="03:00", endTime="05:00")
TABLE = dict(active=True, rules=[ROW], maxRules=3, private="private-label")
BODY = dict(active=False, day=["mon", "tue"], startTime="01:00", endTime="03:00")
CREATE = dict(kind=ADD, active=False, days=["mon", "tue"], start_time="01:00", end_time="03:00")
UPDATE = dict(CREATE, kind=EDIT, rule_id=3)


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data["/gateway/about"]["serialNo"] = "private-label"
        self.data[PATH] = TABLE
        self.after[PATH] = dict(TABLE, rules=[ROW, dict(BODY, id=8)])

    def perform(self, change=CREATE):
        return self.launch(MCP + [ENABLE, FLAG, change["kind"]],
                           call("preview_router_setting", change), approval(), approval())

    def test_mcp_add_or_edit(self):
        for change, method, path, key in ((CREATE, "POST", PATH, 8), (UPDATE, "PUT", PATH + "/3", 3)):
            self.writes.clear()
            self.calls.clear()
            if method == "PUT":
                self.after[PATH] = dict(TABLE, rules=[dict(BODY, id=3)])
            first, reply, replay = self.perform(change)
            self.assertEqual(json.loads(first["content"][0]["text"])["expires_in_seconds"], 30)
            result = json.loads(reply["content"][0]["text"])
            self.assertEqual(result["status"], "applied_readback_verified")
            self.assertEqual(result["rule_id"], key)
            self.assertFalse(result["write_verified_on_device"])
            self.assertEqual(self.writes, [(method, path, BODY)])
            self.assertTrue(replay["isError"])
            self.assertEqual(self.calls.count(("GET", PATH)), 3)

    def test_cli(self):
        args = ["apply-setting", ADD, *ROUTER, "--days", "mon", "tue", "--active", "off",
                "--start-time", "01:00", "--end-time", "03:00"]
        for flags in ([], [ENABLE, FLAG, ADD], [FLAG, ADD, "--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        for flags in ([], [FLAG, EDIT], [FLAG, ADD, "--http"]):
            self.assertNotEqual(self.launch(args + [ENABLE, "--confirm"] + flags)[0], 0)
        self.assertFalse(self.writes)
        self.assertEqual(self.launch(args + [ENABLE, FLAG, ADD, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("POST", PATH, BODY)])

    def test_partial_edits_preserve_all_omitted_fields(self):
        for fields, expected in (
                (dict(active=False), dict(ROW, active=False)),
                (dict(days=["wed", "fri"]), dict(ROW, day=["wed", "fri"])),
                (dict(start_time="02:00"), dict(ROW, startTime="02:00")),
                (dict(end_time="06:00"), dict(ROW, endTime="06:00")),
                (dict(active=False, days=["mon"]), dict(ROW, active=False, day=["mon"]))):
            with self.subTest(fields=fields):
                self.writes.clear()
                self.after[PATH] = dict(TABLE, rules=[expected])
                first, reply, replay = self.perform(dict(kind=EDIT, rule_id=3, **fields))
                info = json.loads(first["content"][0]["text"])
                self.assertEqual(set(info["changed_fields"]), set(fields))
                self.assertEqual(info["expires_in_seconds"], 30)
                self.assertEqual(info["before"]["rule"], ROW)
                body = {k: v for k, v in expected.items() if k != "id"}
                self.assertEqual(info["after_proposed"], body)
                self.assertEqual(self.writes, [("PUT", PATH + "/3", body)])
                self.assertTrue(json.loads(reply["content"][0]["text"])["changes_applied"])
                self.assertTrue(replay["isError"])

    def test_partial_cli_requires_opt_in(self):
        args = ["apply-setting", EDIT, *ROUTER, "--rule-id", "3", "--active", "off"]
        for flags in ([], [ENABLE, FLAG, EDIT], [FLAG, EDIT, "--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.after[PATH] = dict(TABLE, rules=[dict(ROW, active=False)])
        code, result = self.launch(args + [ENABLE, FLAG, EDIT, "--confirm"])
        self.assertEqual(code, 0)
        self.assertEqual(result["changed_fields"], ["active"])
        self.assertEqual(self.writes, [("PUT", PATH + "/3", dict(active=False, day=["tue"],
                                                                 startTime="03:00", endTime="05:00"))])

    def test_partial_rejects_conflicts_and_unknown_keys(self):
        other = dict(ROW, id=7, active=False, startTime="05:00", endTime="07:00")
        self.data[PATH] = dict(TABLE, rules=[ROW, other])
        for fields in ({}, dict(active=True), dict(active=None), dict(active=False, day="mon"),
                       dict(start_time="05:00"), dict(end_time="06:00"), dict(days=[])):
            self.assertTrue(self.perform(dict(kind=EDIT, rule_id=3, **fields))[0]["isError"])
        self.assertFalse(self.writes)

    def test_empty_error_field_blocks_create_and_edit(self):
        for value in ([], None, False):
            self.data[PATH] = dict(TABLE, errors=value)
            for change in (CREATE, UPDATE):
                self.assertTrue(self.perform(change)[0]["isError"])
        self.assertFalse(self.writes)

    def test_partial_rechecks_omitted_fields(self):
        change = dict(kind=EDIT, rule_id=3, active=False)
        self.stale[PATH] = dict(TABLE, rules=[dict(ROW, endTime="06:00")])
        self.assertTrue(self.perform(change)[1]["isError"])
        self.assertFalse(self.writes)
        self.stale.clear()
        self.after[PATH] = dict(TABLE, rules=[dict(ROW, active=False, endTime="06:00")])
        result = json.loads(self.perform(change)[1]["content"][0]["text"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)

    def test_reject_conflicts(self):
        for change in (dict(CREATE, end_time="04:00"), dict(CREATE, days=["mon", "mon"]),
                       dict(CREATE, start_time="22:00"), dict(CREATE, rule_id=3), dict(UPDATE, rule_id=8),
                       dict(UPDATE, rule_id=True), dict(CREATE, active=1), dict(CREATE, days=["private-label"])):
            self.assertTrue(self.perform(change)[0]["isError"])
        for table in (dict(TABLE, maxRules=1), dict(TABLE, rules=[], maxRules=0), dict(TABLE, rules=[ROW, ROW]),
                      dict(TABLE, rules=[dict(ROW, day="mon")]), dict(TABLE, rules=[dict(ROW, extra=1)])):
            self.data[PATH] = table
            self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_first_schedule_review_only(self):
        self.data[PATH] = dict(TABLE, rules=[])
        change = dict(CREATE, active=True)
        first, reply, replay = self.perform(change)
        self.assertTrue(reply["isError"] and replay["isError"])
        code, cli = self.launch(["apply-setting", ADD, *ROUTER, "--days", "mon", "tue", "--active", "on",
                                 "--start-time", "01:00", "--end-time", "03:00", ENABLE, FLAG, ADD, "--confirm"])
        self.assertEqual(code, 1)
        for plan in (cli, json.loads(first["content"][0]["text"])):
            self.assertEqual(plan["status"], "review")
            self.assertNotIn("preview_id", plan)
            self.assertFalse(plan["write_attempted"] or plan["can_apply"])
            self.assertEqual(plan["weekly_hours"]["before"]["scheduled_total"], 0)
            self.assertEqual(plan["weekly_hours"]["after"]["scheduled_total"], 4)
            self.assertNotIn("private-label", str(plan))
        self.assertFalse(self.writes)

    def test_weekly_hours_union_and_global_switch(self):
        rows = [ROW, dict(ROW, id=4, startTime="04:00", endTime="07:00"),
                dict(ROW, id=5, active=False, day=["wed"])]
        self.data[PATH] = dict(TABLE, rules=rows, active=False)
        code, cli = self.launch(["get", READ, *ROUTER])
        reply, = self.launch(MCP, call("read_router_configuration", dict(operation=READ)))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(reply["content"][0]["text"]), cli)
        hours = cli["settings"]["weekly_hours"]
        self.assertEqual(hours["configured_by_day"]["tue"], 4)
        self.assertEqual(hours["configured_total"], 4)
        self.assertEqual(hours["scheduled_total"], 0)
        self.assertFalse(self.writes)

    def test_lookup_excludes_shared_hours(self):
        wide = dict(ROW, startTime="00:00", endTime="07:00")
        self.data[PATH] = dict(TABLE, rules=[wide, dict(ROW, id=4), dict(ROW, id=5, active=False)])
        code, cli = self.launch(["get", READ, "--rule-id", "3", *ROUTER])
        reply, = self.launch(MCP, call("read_router_configuration", dict(operation=READ, rule_id=3)))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(reply["content"][0]["text"]), cli)
        self.assertEqual(cli["settings"], dict(rule_id=3, found=True, active=True, table_active=True,
                         schedule=wide, exclusive_windows=[
                             dict(day="tue", start_time="00:00", end_time="03:00"),
                             dict(day="tue", start_time="05:00", end_time="07:00")]))
        self.assertEqual(self.calls.count(("GET", PATH)), 2)
        self.assertFalse(self.writes)

    def test_lookup_unknown_and_disabled(self):
        def lookup(data):
            return read_panel(Mock(return_value=data), READ, firmware="2.1.5", rule_id=3)
        for data in (dict(TABLE, rules=[ROW, ROW]), dict(TABLE, rules=[dict(ROW, name="private-label")]),
                     dict(TABLE, rules=[dict(ROW, startTime="03:30")]), dict(TABLE, errorCode=1)):
            self.assertEqual(lookup(data)["unavailable"], [READ])
        self.assertFalse(lookup(dict(TABLE, rules=[]))["settings"]["found"])
        for data in (dict(TABLE, active=False), dict(TABLE, rules=[dict(ROW, active=False)])):
            self.assertEqual(lookup(data)["settings"]["exclusive_windows"], [])

    def test_shift_without_weekly_total_change(self):
        first, = self.launch(MCP, call("preview_router_setting", dict(kind=EDIT, rule_id=3,
                                                                     start_time="04:00", end_time="06:00")))
        hours = json.loads(first["content"][0]["text"])["weekly_hours"]
        self.assertEqual(hours["before"], hours["after"])
        self.assertEqual(hours["scheduled_added"], [dict(day="tue", start_time="05:00", end_time="06:00")])
        self.assertEqual(hours["scheduled_removed"], [dict(day="tue", start_time="03:00", end_time="04:00")])
        self.assertFalse(self.writes)

    def test_disabled_table_no_effective_change(self):
        self.data[PATH] = dict(TABLE, active=False)
        _, plan = self.launch(["preview-setting", EDIT, *ROUTER, "--rule-id", "3", "--days", "mon"])
        for key in ("scheduled_added", "scheduled_removed"):
            self.assertEqual(plan["weekly_hours"][key], [])
        self.assertFalse(self.writes)

    def test_initial_read_and_partial_edit_hours(self):
        empty = read_panel(Mock(return_value=dict(TABLE, rules=[])), READ, firmware="2.1.5")
        self.assertEqual(empty["settings"]["schedules"], [])
        self.assertEqual(empty["settings"]["weekly_hours"]["scheduled_total"], 0)
        _, plan = self.launch(["preview-setting", EDIT, *ROUTER, "--rule-id", "3", "--days", "mon", "fri"])
        self.assertEqual(plan["weekly_hours"]["before"]["scheduled_total"], 2)
        self.assertEqual(plan["weekly_hours"]["after"]["scheduled_total"], 4)
        self.assertFalse(self.writes)

    def test_empty_on_approval_cancels_add(self):
        self.stale[PATH] = dict(TABLE, rules=[])
        first, reply, replay = self.perform()
        self.assertIn("preview_id", str(first))
        self.assertTrue(reply["isError"] and replay["isError"])
        self.assertFalse(self.writes)

    def test_stale(self):
        self.stale[PATH] = dict(TABLE, active=False)
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_uncertain(self):
        good = self.after[PATH]
        for self.fail_write, after in ((True, good), (False, None), (False, TABLE),
                                       (False, dict(good, active=False)),
                                       (False, dict(good, rules=[ROW, dict(BODY, id=3)])),
                                       (False, dict(good, rules=[dict(ROW, active=False), dict(BODY, id=8)]))):
            self.writes.clear()
            self.after[PATH] = after
            result = json.loads(self.perform()[1]["content"][0]["text"])
            self.assertEqual(result["status"], "write_outcome_uncertain")
            self.assertEqual(self.writes, [("POST", PATH, BODY)])

    def test_catalog_and_read(self):
        ops = {o["name"]: o["status"] for o in coverage("wifi")["operations"]}
        self.assertEqual(ops["deactivation_create"], "experimental_create")
        self.assertEqual(ops["deactivation_update"], "experimental_change")
        self.assertEqual(ops["deactivation_activate"], "unverified")
        result = read_panel(Mock(return_value=TABLE), READ, firmware="2.1.5")
        self.assertEqual(result["settings"]["schedules"], [ROW])
        self.assertNotIn("private-label", repr(result))
