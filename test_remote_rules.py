import json

from inventory import coverage
from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, approval, call
from test_network_options import OPTIONS, PATH as NETWORK

PATH = "/service/allowedRemoteAccess"
RULE = dict(id=4, option=0, ipType=0, startIP="8.8.8.8", endIP="")
TABLE = dict(active=False, maxRules=4, rules=[RULE])
ADD = dict(kind="add_remote_allow_rule", remote_start="1.1.1.1", remote_end="1.1.1.5")
BODY = dict(option=1, ipType=0, startIP=ADD["remote_start"], endIP=ADD["remote_end"])
EDIT = dict(kind="edit_remote_allow_rule", rule_id=4, remote_start="2606:4700:4700::1111")
DELETE = dict(kind="delete_remote_allow_rule", rule_id=4)
RESTRICT = dict(kind="restrict_remote_access")


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data.update({NETWORK: OPTIONS, PATH: TABLE})

    def run_change(self, change):
        results = self.launch(MCP + [ENABLE], call("preview_router_setting", change), approval(), approval())
        self.assertTrue(results[2]["isError"])
        for value in (RULE["startIP"], ADD["remote_start"], EDIT["remote_start"]):
            self.assertNotIn(value, json.dumps(results))
        return results[1]

    def check_write(self, change, after, method, path, body):
        self.after[PATH] = after
        result = json.loads(self.run_change(change)["content"][0]["text"])
        self.assertEqual(result["status"], "applied_readback_verified")
        self.assertFalse(result["write_verified_on_device"])
        self.assertEqual(self.writes, [(method, path, body)])
        self.assertEqual(self.calls.count(("GET", PATH)), 3)
        self.check_cli(change)

    def test_screen_and_coverage(self):
        _, result = self.launch(["screen", "REMOTE_ACCESS", *ROUTER])
        self.assertNotIn(RULE["startIP"], json.dumps(result))
        self.assertEqual(result["panels"]["remote_access_allow_list_get"],
                         dict(allow_any=False, max_rules=4, remaining_rules=3, overlapping_rule_ids=[],
                              rules=[dict(rule_id=4, ip_version=4, range=False)]))
        ops = {o["name"]: o["status"] for o in coverage()["operations"]}
        self.assertEqual(ops["remote_access_allow_create"], "experimental_create")
        for suffix in ("delete", "update", "list_update"):
            self.assertEqual(ops["remote_access_allow_" + suffix], "experimental_change")

    def check_source(self, address):
        args = dict(screen="REMOTE_ACCESS", remote_source=address)
        code, report = self.launch(["screen", "REMOTE_ACCESS", *ROUTER, "--remote-source", address])
        self.assertEqual(code, 0)
        reply, = self.launch(MCP, call("read_router_screen", args))
        self.assertEqual(report, json.loads(reply["content"][0]["text"]))
        for value in (address, RULE["startIP"], BODY["startIP"], BODY["endIP"]):
            self.assertNotIn(value, str(report))
            self.assertNotIn(value, str(self.calls))
        self.assertFalse(self.writes)
        return report

    def test_source_check_inclusive_ranges_and_families(self):
        v6 = dict(id=8, ipType=1, option=1, startIP="2001:db8::1", endIP="2001:db8::f")
        self.data[PATH] = dict(TABLE, rules=[RULE, dict(BODY, id=5), v6])
        for address, version, matches in ((RULE["startIP"], 4, [4]), (BODY["startIP"], 4, [5]),
                                          (BODY["endIP"], 4, [5]), ("1.1.1.6", 4, []),
                                          ("2001:0db8::a", 6, [8]), ("2001:db8::10", 6, [])):
            self.calls.clear()
            report = self.check_source(address)
            check = report["panels"]["remote_access_allow_list_get"]["source_check"]
            self.assertEqual(check, dict(ip_version=version, matching_rule_ids=matches,
                                         allowed_by_list=bool(matches), external_reachability_tested=False))
            self.assertFalse(report["panels"]["networkOption_get"]["remote_access"])
            self.assertEqual(self.calls.count(("GET", PATH)), 2)
            self.assertEqual(self.calls.count(("GET", NETWORK)), 2)

    def test_existing_overlaps_and_capacity(self):
        rows = [dict(BODY, id=9), dict(BODY, id=6, startIP="1.1.1.2", endIP="1.1.1.3"),
                dict(RULE, id=1, startIP="1.1.1.5"), dict(RULE, id=2, startIP="1.1.1.6"),
                dict(id=8, ipType=1, option=1, startIP="2001:db8::1", endIP="2001:db8::ff"),
                dict(id=4, ipType=1, option=0, startIP="2001:0db8::a", endIP="")]
        self.data[PATH] = dict(TABLE, rules=rows, maxRules=len(rows))
        report = self.check_source("1.1.1.2")
        panel = report["panels"]["remote_access_allow_list_get"]
        self.assertEqual(panel["overlapping_rule_ids"], [1, 4, 6, 8, 9])
        self.assertEqual(panel["remaining_rules"], 0)
        self.assertEqual(self.calls.count(("GET", PATH)), 2)
        self.assertNotIn("2001:db8", str(report))
        self.assertEqual(panel["source_check"]["matching_rule_ids"], [9, 6])

    def test_deletion_preview_recalculates_overlap(self):
        self.data[PATH] = dict(TABLE, rules=[RULE, dict(RULE, id=5)])
        reply, = self.launch(MCP, call("preview_router_setting", DELETE))
        result = json.loads(reply["content"][0]["text"])
        self.assertEqual(result["before"]["overlapping_rule_ids"], [4, 5])
        self.assertEqual(result["after_proposed"]["overlapping_rule_ids"], [])
        self.assertEqual(result["after_proposed"]["remaining_rules"], 3)
        self.assertFalse(self.writes)

    def test_ambiguous_management_state_stops_allowlist_changes(self):
        for error in ({"failure": True}, {"errorCode": 1}, {"errors": []}):
            for key in (None, "secureAccess", "remoteAccess"):
                extra = error if key is None else {key: dict(error, active=False)}
                self.data[NETWORK] = dict(OPTIONS, **extra)
                self.reject(ADD)
        self.assertNotIn(("GET", PATH), self.calls)

    def test_allow_any_and_invalid_rules(self):
        self.data[PATH] = dict(TABLE, active=True)
        check = self.check_source("1.1.1.6")["panels"]["remote_access_allow_list_get"]["source_check"]
        self.assertTrue(check["allowed_by_list"])
        self.assertEqual(check["matching_rule_ids"], [])
        self.data[PATH] = dict(TABLE, rules=[RULE, RULE])
        report = self.check_source("1.1.1.6")
        self.assertIn("remote_access_allow_list_get", report["unavailable"])
        self.assertNotIn("source_check", str(report))

    def test_invalid_source_before_login(self):
        for value in (None, True, "localhost", "127.0.0.1", "1.1.1.0/24", "fe80::1%en0"):
            reply, = self.launch(MCP, call("read_router_screen", dict(screen="REMOTE_ACCESS", remote_source=value)))
            self.assertTrue(reply["isError"])
        for screen in ("REPORTS", "HOMEPAGE"):
            self.assertNotEqual(self.launch(["screen", screen, *ROUTER, "--remote-source", "1.1.1.1"])[0], 0)
        self.assertFalse(self.calls or self.writes)

    def test_add_accepts_assigned_id_only(self):
        self.check_write(ADD, dict(TABLE, rules=[dict(BODY, id=7), RULE]), "POST", PATH, BODY)

    def test_edit_v6(self):
        body = dict(ipType=1, option=0, startIP=EDIT["remote_start"], endIP="")
        self.check_write(EDIT, dict(TABLE, rules=[dict(body, id=4)]), "PUT", PATH + "/4", body)

    def test_delete_uses_restricted_route(self):
        self.check_write(DELETE, dict(TABLE, rules=[]), "POST", "/service/restrictedRemoteAccess/4", {})

    def test_restrict_only(self):
        self.data[PATH] = dict(TABLE, active=True)
        self.check_write(RESTRICT, TABLE, "PUT", PATH, TABLE)

    def test_cli_approval(self):
        args = ["apply-setting", ADD["kind"], *ROUTER, "--remote-start", ADD["remote_start"],
                "--remote-end", ADD["remote_end"]]
        for flags in ([], [ENABLE], ["--confirm"]):
            result = self.launch(args + flags)[1]
            self.assertEqual(result["status"], "preview_only")
            self.assertNotIn(ADD["remote_start"], json.dumps(result))
            self.assertEqual(result["after_proposed"]["remaining_rules"], 2)
        self.assertFalse(self.writes)
        self.after[PATH] = dict(TABLE, rules=[RULE, dict(BODY, id=5)])
        code, result = self.launch(args + [ENABLE, "--confirm"])
        self.assertEqual(code, 0)
        self.assertTrue(result["changes_applied"])
        self.assertEqual(self.writes, [("POST", PATH, BODY)])

    def reject(self, change):
        result, = self.launch(MCP, call("preview_router_setting", change))
        self.assertTrue(result["isError"])
        self.assertFalse(self.writes)

    def test_reject_overlap_and_invalid_args(self):
        for change in (dict(ADD, remote_start="8.8.8.1", remote_end="8.8.8.9"),
                       dict(ADD, remote_end="1.1.2.1"), dict(ADD, remote_end="1.1.1.0"),
                       dict(ADD, remote_end=EDIT["remote_start"]), dict(EDIT, remote_start="127.0.0.1"),
                       dict(EDIT, remote_start="192.168.1.2"), dict(EDIT, remote_start=True),
                       dict(DELETE, rule_id=True), dict(DELETE, rule_id=2), dict(RESTRICT, active=True),
                       dict(DELETE, remote_start="8.8.8.8"), RESTRICT):
            self.reject(change)

    def test_unknown_table_or_full(self):
        for table in (dict(TABLE, active=True), dict(TABLE, rules=[RULE, RULE]), dict(TABLE, maxRules=1),
                      dict(TABLE, rules=[dict(RULE, ipType=False)]), dict(TABLE, extra="private-label")):
            self.data[PATH] = table
            self.reject(ADD)
        self.data[PATH] = dict(TABLE, active=True, rules=[])
        self.reject(RESTRICT)

    def test_management_must_be_disabled(self):
        for key in ("remoteAccess", "secureAccess"):
            self.data[NETWORK] = dict(OPTIONS, **{key: {"active": True}})
            self.reject(DELETE)

    def test_stale_rejected(self):
        self.stale[PATH] = dict(TABLE, rules=[dict(RULE, startIP="8.8.4.4")])
        self.assertTrue(self.run_change(DELETE)["isError"])
        self.assertFalse(self.writes)

    def test_readback_detects_settings_drift(self):
        self.after[NETWORK] = dict(OPTIONS, natTcpTimer=60)
        self.after[PATH] = dict(TABLE, rules=[])
        result = json.loads(self.run_change(DELETE)["content"][0]["text"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)

    def test_timeout_no_retry(self):
        self.fail_write = True
        result = json.loads(self.run_change(ADD)["content"][0]["text"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)
