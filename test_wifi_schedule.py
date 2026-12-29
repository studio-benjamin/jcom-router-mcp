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

    def test_reject_conflicts(self):
        for change in (dict(CREATE, end_time="04:00"), dict(CREATE, days=["mon", "mon"]),
                       dict(CREATE, start_time="22:00"), dict(CREATE, rule_id=3), dict(UPDATE, rule_id=8),
                       dict(UPDATE, rule_id=True), dict(CREATE, active=1), dict(CREATE, days=["private-label"])):
            self.assertTrue(self.perform(change)[0]["isError"])
        for table in (dict(TABLE, maxRules=1), dict(TABLE, rules=[]), dict(TABLE, rules=[ROW, ROW]),
                      dict(TABLE, rules=[dict(ROW, day="mon")]), dict(TABLE, rules=[dict(ROW, extra=1)])):
            self.data[PATH] = table
            self.assertTrue(self.perform()[0]["isError"])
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
