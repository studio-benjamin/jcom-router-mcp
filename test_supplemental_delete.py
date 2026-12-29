import json
from unittest.mock import Mock

from existing_change import ChangeSession
from inventory import coverage, list_reads, read_panel
from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, approval, call

V4 = "/service/staticRoute"
PARENT = "/security/parentalControl/rule"
CASES = {
    "delete_parental_rule": (PARENT, "/security/parentalControl/7", None, "rules"),
    "delete_static_route_ipv4": (V4, V4 + "/7", None, "list"),
    "delete_static_route_ipv6": ("/service/staticRouteIpv6", "/service/staticRouteIpv6/7", None, "list"),
    "delete_access_control_ipv4": ("/security/accessControl?filter=ipv4", "/security/accessControl/ipv4/7", "ipv4", "rules"),
    "delete_access_control_ipv6": ("/security/accessControl?filter=ipv6", "/security/accessControl/ipv6/7", "ipv6", "rules"),
    "delete_wifi_deactivation": ("/wifi/deactivation", "/wifi/deactivation/7", None, "rules"),
}
FIRST = {"id": 7, "active": True, "name": "private-label"}
OTHER = {"id": 3, "active": False, "target": "private-label"}
SLOT = dict(id=7, active=True, day=["mon", "tue"], startTime="01:00", endTime="04:00")
INACTIVE = dict(SLOT, id=3, active=False, day=["fri"])
DELETE = {"kind": "delete_static_route_ipv4", "rule_id": 7}


def table(family, key, *rows):
    group = {key: list(rows), "active": True}
    return {family: group} if family else group


class Tests(MockRouterCase):
    def run_delete(self, change=DELETE):
        return self.launch(MCP + [ENABLE], call("preview_router_setting", change), approval(), approval())

    def test_all_paths_mcp(self):
        for kind, (path, endpoint, family, key) in CASES.items():
            with self.subTest(kind=kind):
                self.calls.clear()
                self.writes.clear()
                first_row, other_row = (SLOT, INACTIVE) if kind == "delete_wifi_deactivation" else (FIRST, OTHER)
                self.data[path] = table(family, key, first_row, other_row)
                self.after[path] = table(family, key, other_row)
                first, result, replay = self.run_delete(dict(DELETE, kind=kind))
                preview = json.loads(first["content"][0]["text"])
                self.assertEqual(preview["before"]["rule_ids"], [7, 3])
                self.assertEqual(preview["after_proposed"]["rule_ids"], [3])
                self.assertEqual(preview["before"]["rule_states"], [
                    dict(rule_id=7, active=True), dict(rule_id=3, active=False)])
                self.assertEqual(preview["after_proposed"]["rule_states"], [dict(rule_id=3, active=False)])
                self.assertEqual(json.loads(result["content"][0]["text"])["status"], "applied_readback_verified")
                self.assertTrue(replay["isError"])
                self.assertEqual(self.writes, [("DELETE", endpoint, {})])
                self.assertEqual(self.calls.count(("GET", path)), 3)

    def test_cli_paths_and_opt_in(self):
        for kind, (path, endpoint, family, key) in CASES.items():
            with self.subTest(kind=kind):
                self.writes.clear()
                self.data[path] = table(family, key, SLOT if kind == "delete_wifi_deactivation" else FIRST)
                self.after[path] = table(family, key)
                args = ["apply-setting", kind, *ROUTER, "--rule-id", "7"]
                for flags in ([], [ENABLE], ["--confirm"]):
                    self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
                self.assertFalse(self.writes)
                code, result = self.launch(args + [ENABLE, "--confirm"])
                self.assertEqual(code, 0)
                self.assertFalse(result["write_verified_on_device"])
                self.assertEqual(self.writes, [("DELETE", endpoint, {})])

    def test_schedule_delete_impact_cli_mcp(self):
        kind = "delete_wifi_deactivation"
        path = CASES[kind][0]
        overlap = dict(SLOT, id=4, day=["mon"], startTime="02:00", endTime="05:00")
        self.data[path] = dict(active=True, rules=[SLOT, overlap, INACTIVE], note="private-label")
        code, cli = self.launch(["preview-setting", kind, *ROUTER, "--rule-id", "7"])
        self.assertEqual(code, 0)
        reply, = self.launch(MCP, call("preview_router_setting", dict(kind=kind, rule_id=7)))
        for result in (cli, json.loads(reply["content"][0]["text"])):
            self.assertEqual(result["before"]["rule"], SLOT)
            self.assertEqual(result["weekly_hours"]["before"]["scheduled_total"], 7)
            self.assertEqual(result["weekly_hours"]["after"]["scheduled_total"], 3)
            self.assertEqual(result["weekly_hours"]["scheduled_added"], [])
            self.assertEqual(result["weekly_hours"]["scheduled_removed"], [
                dict(day="mon", start_time="01:00", end_time="02:00"),
                dict(day="tue", start_time="01:00", end_time="04:00")])
            self.assertNotIn("private-label", str(result))
        self.assertFalse(self.writes)

    def test_schedule_delete_invalid_or_stale_times(self):
        kind = "delete_wifi_deactivation"
        path = CASES[kind][0]
        for bad in (FIRST, dict(SLOT, day=["mon", "mon"]), dict(SLOT, startTime="private-label"),
                    dict(SLOT, endTime="00:00"), dict(SLOT, extra="private-label")):
            self.data[path] = dict(active=True, rules=[bad])
            first, _, _ = self.run_delete(dict(DELETE, kind=kind))
            self.assertTrue(first["isError"])
            self.assertNotIn("private-label", str(first))
        self.data[path] = dict(active=False, rules=[SLOT])
        self.stale[path] = dict(active=False, rules=[dict(SLOT, day=["sun"])])
        self.calls.clear()
        first, last, _ = self.run_delete(dict(DELETE, kind=kind))
        hours = json.loads(first["content"][0]["text"])["weekly_hours"]
        self.assertEqual(hours["before"]["scheduled_total"], 0)
        self.assertEqual(hours["before"]["configured_total"], 6)
        self.assertEqual(hours["after"]["configured_total"], 0)
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_route_states_cli_mcp(self):
        self.data[V4] = {"active": False, "list": [FIRST, OTHER, {"id": 9}]}
        code, cli = self.launch(["get", "staticroute_list", *ROUTER])
        self.assertEqual(code, 0)
        response, = self.launch(MCP, call("read_router_configuration", {"operation": "staticroute_list"}))
        self.assertEqual(cli, json.loads(response["content"][0]["text"]))
        self.assertFalse(cli["settings"]["active"])
        self.assertEqual(cli["settings"]["rule_states"], [
            dict(rule_id=7, active=True), dict(rule_id=3, active=False), dict(rule_id=9, active=None)])
        self.assertNotIn("active_rule_count", cli["settings"])
        self.assertFalse(self.writes)

    def test_ambiguous_or_fallback_rows_have_no_states(self):
        for data in ([FIRST], {"rules": [FIRST]}, {"list": [FIRST, FIRST]}, {"list": [{"id": True}]}):
            result = read_panel(Mock(return_value=data), "staticroute_list", firmware="2.1.5")
            self.assertNotIn("rule_states", result["settings"])

    def test_failed_or_invalid_sibling_blocks_read_and_delete(self):
        mapped = {o["experimental_delete_kind"]: o["name"] for o in list_reads()["operations"]
                  if "experimental_delete_kind" in o}
        for kind, (path, _, family, key) in CASES.items():
            for bad in (dict(success=False), dict(errors=["private-label"]), dict(errors=[]),
                        dict(errors=None), dict(error=True), dict(errorCode=1), dict(failure=True), dict(active=1)):
                with self.subTest(kind=kind, bad=bad):
                    data = table(family, key, FIRST, dict(OTHER, **bad))
                    self.data[path] = data
                    result = read_panel(Mock(return_value=data), mapped[kind], firmware="2.1.5")
                    self.assertNotIn("rule_ids", result["settings"])
                    self.assertTrue(self.run_delete(dict(DELETE, kind=kind))[0]["isError"])
        self.assertFalse(self.writes)

    def test_catalog_links_reads_to_deletes(self):
        mapped = {o["experimental_delete_kind"]: o["name"] for o in list_reads()["operations"]
                  if "experimental_delete_kind" in o}
        self.assertEqual(set(mapped), set(CASES))
        for kind, (path, _, family, key) in CASES.items():
            request = Mock(return_value=table(family, key, FIRST, OTHER))
            info = read_panel(request, mapped[kind], firmware="2.1.5")
            request.assert_called_once_with(path, auth=True, allow_list=True)
            self.assertEqual(info["settings"]["rule_ids"], [7, 3])
            self.assertEqual(info["settings"]["active_rule_count"], 1)
            self.assertNotIn("private-label", json.dumps(info))
        ops = {o["name"]: o["status"] for o in coverage()["operations"]}
        for name in ("staticroute_delete_one", "staticroute_ipv6_delete_one", "access_control_ipv4_delete_one",
                     "access_control_ipv6_delete_one", "deactivation_delete_one", "parentalcontrol_delete"):
            self.assertEqual(ops[name], "experimental_change")

    def test_parental_unknown_or_ambiguous_table(self):
        for data in ([FIRST], {"list": [FIRST]}, {"rules": [FIRST], "list": []},
                     {"rules": [FIRST, FIRST]}, {"rules": [dict(FIRST, id=True)]},
                     {"rules": [dict(FIRST, error=True)]}, {"rules": [dict(FIRST, id="7")]}):
            self.data[PARENT] = data
            panel = read_panel(Mock(return_value=data), "parentalcontrol_rule_get")
            self.assertEqual(panel["settings"], {"format_unavailable": True})
            self.assertTrue(self.run_delete(dict(DELETE, kind="delete_parental_rule"))[0]["isError"])
        self.assertFalse(self.writes)

    def test_parental_changed_rule_and_readback(self):
        self.data[PARENT] = {"rules": [FIRST, OTHER]}
        self.stale[PARENT] = {"rules": [dict(FIRST, name="changed"), OTHER]}
        change = dict(DELETE, kind="delete_parental_rule")
        self.assertTrue(self.run_delete(change)[1]["isError"])
        self.assertFalse(self.writes)
        self.stale.clear()
        self.after[PARENT] = {"rules": [dict(OTHER, active=True)]}
        result = json.loads(self.run_delete(change)[1]["content"][0]["text"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertEqual(self.writes, [("DELETE", "/security/parentalControl/7", {})])

    def test_no_guessing_table_or_id(self):
        for data in ([FIRST], {"rules": [FIRST]}, {"list": [FIRST], "rules": []}, {"list": [FIRST, FIRST]},
                     {"list": [FIRST, {"id": True}]}, {"list": [OTHER]}, {"list": [FIRST], "error": True}):
            self.data[V4] = data
            self.assertTrue(self.run_delete()[0]["isError"])
        self.assertFalse(self.writes)

    def test_bad_selector_and_wrong_firmware(self):
        for params in (dict(DELETE, rule_id=True), dict(DELETE, rule_id=-1),
                       dict(DELETE, rule_id="7"), dict(DELETE, path=V4)):
            self.assertTrue(self.run_delete(params)[0]["isError"])
        self.data["/gateway/about"]["software"]["version"] = "2.1.6"
        self.assertTrue(self.run_delete()[0]["isError"])
        self.assertNotIn(("GET", V4), self.calls)
        self.assertFalse(self.writes)

    def test_changed_private_target_blocks_send(self):
        self.data[V4] = {"list": [FIRST, OTHER]}
        self.stale[V4] = {"list": [dict(FIRST, name="replacement"), OTHER]}
        self.assertTrue(self.run_delete()[1]["isError"])
        self.assertFalse(self.writes)

    def test_changed_other_row_after_write(self):
        self.data[V4] = {"list": [FIRST, OTHER]}
        self.after[V4] = {"list": [dict(OTHER, active=True)]}
        result = json.loads(self.run_delete()[1]["content"][0]["text"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)

    def test_timeout_never_retried(self):
        self.data[V4] = {"list": [FIRST]}
        self.fail_write = True
        result = json.loads(self.run_delete()[1]["content"][0]["text"])
        self.assertFalse(result["write_response_received"])
        self.assertEqual(self.writes, [("DELETE", V4 + "/7", {})])
        self.assertEqual(self.calls.count(("GET", V4)), 3)

    def test_ticket_only_holds_digests(self):
        session = ChangeSession()
        session.evaluate(Mock(return_value={"list": [FIRST, OTHER]}), DELETE, "2.1.5")
        self.assertNotIn("private-label", repr(vars(session.pending[3])))
