import io
import json
from unittest.mock import Mock, patch

from inventory import coverage, read_screen
from link_diagnostics import ACTIONS, HOPS, WAN, target
from test_existing_change import MockRouterCase, MCP, ENABLE, ROUTER, approval, call

IP = "1.1.1.1"
IP6 = "2606:4700:4700::1111"
STATE = {"id": 0, "ipv4": {"active": True}, "ipv6": {"active": False, "mode": "pass-through"}}
PING = {"kind": "diagnostics_ping"}
STOP = {"kind": "diagnostics_stop_ping"}
TRACE = {"kind": "diagnostics_traceroute"}
ARGS = [ENABLE, "--diagnostic-target", IP]
REPLY = {"status": "Requested", "msg": ["private-label"]}


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[WAN] = STATE
        self.result = REPLY
        self.probes = []

    def transport(self, req, timeout):
        path = req.full_url.split("/api/v1")[1]
        if path.startswith("/service/diagnostics/"):
            self.assertEqual(req.get_method(), "POST")
            self.assertEqual(req.get_header("Access-token"), "fake-token")
            self.probes.append((path, json.loads(req.data) if req.data is not None else None))
            if self.fail_write:
                raise TimeoutError()
            return io.BytesIO(json.dumps(self.result.pop(0) if isinstance(self.result, list) else self.result).encode())
        return super().transport(req, timeout)

    def test_screen_no_start_or_stop(self):
        result = self.launch(["screen", "DIAGNOSTICS", *ROUTER])[1]
        self.assertEqual(result["panels"]["diagnostics_routehops"], {"status": "Requested", "message_count": 1})
        self.assertTrue(result["panels"]["wan_get_one"]["ipv6_passthrough"])
        self.assertEqual(self.probes, [(HOPS, {})])

    def test_source_states_cli_and_mcp(self):
        self.data["/network/lan"] = {"ipv6": {"ipAddress": IP6, "linkLocalAddress": "fe80::abcd"}}
        self.data[WAN] = dict(STATE, ipv6=dict(STATE["ipv6"], address="private-label"))
        _, cli = self.launch(["screen", "DIAGNOSTICS", *ROUTER])
        reply, = self.launch(MCP, call("read_router_screen", {"screen": "DIAGNOSTICS"}))
        for report in (cli, json.loads(reply["content"][0]["text"])):
            for secret in (IP6, "fe80::abcd", "private-label"):
                self.assertNotIn(secret, json.dumps(report))
            lan = report["panels"]["lan_get"]
            wan = report["panels"]["wan_get_one"]
            self.assertEqual(lan["global_source_state"], "other_ipv6")
            self.assertEqual(lan["linklocal_source_state"], "link_local")
            self.assertEqual(wan["commufa_source_state"], "invalid")
            self.assertEqual(wan["protocol_options"], ["ipv4", "ipv6"])
        self.assertEqual(self.probes, [(HOPS, {})] * 2)
        self.assertEqual(self.calls.count(("GET", WAN)), 2)

    def test_protocol_options(self):
        for v4, v6, mode, expected in (
                (True, False, "native", ["ipv4"]), (False, True, None, ["ipv6"]),
                (False, False, "pass-through", ["ipv6"]), (True, True, None, ["ipv4", "ipv6"]),
                (False, False, "native", None), (True, False, None, None)):
            wan = {"id": 0, "ipv4": {"active": v4}, "ipv6": {"active": v6, "mode": mode}}
            request = Mock(side_effect=[{"ipv6": {"ipAddress": ""}}, wan, REPLY])
            panels = read_screen(request, "DIAGNOSTICS", firmware="2.1.5")["panels"]
            self.assertEqual(panels["wan_get_one"]["protocol_options"], expected)
            self.assertIsNone(panels["wan_get_one"]["commufa_source_state"])
            self.assertEqual(panels["lan_get"]["global_source_state"], "empty")

    def test_error_envelopes_override_apparent_success(self):
        for key in ("error", "errors", "errorCode", "failure", "success"):
            bad = {key: False}
            request = Mock(side_effect=[dict(bad, ipv6={"ipAddress": IP6}), dict(STATE, **bad),
                                        dict(REPLY, **bad)])
            report = read_screen(request, "DIAGNOSTICS", firmware="2.1.5", route_checks=5)
            self.assertEqual(report["unavailable"], ["lan_get", "wan_get_one", "diagnostics_routehops"])
            self.assertEqual(request.call_count, 3)
        self.result = {"failure": "private-label", "status": "Complete"}
        _, report = self.launch(["apply-setting", STOP["kind"], *ROUTER, ENABLE, "--confirm"])
        self.assertEqual(report["status"], "diagnostic_outcome_uncertain")
        self.assertEqual(self.probes, [(ACTIONS[STOP["kind"]], None)])

    def test_screen_version(self):
        request = Mock(return_value={"ipv6": {"ipAddress": ""}})
        result = read_screen(request, "DIAGNOSTICS", firmware="other")
        self.assertEqual(result["unavailable"], ["wan_get_one", "diagnostics_routehops"])
        request.assert_called_once_with("/network/lan", auth=True)

    def test_unknown_lan_is_not_disabled(self):
        request = Mock(return_value={})
        result = read_screen(request, "DIAGNOSTICS", firmware="2.1.5")
        self.assertIn("lan_get", result["unavailable"])
        self.assertIsNone(result["panels"]["lan_get"]["ipv6_address_present"])

    def test_mcp_preview_and_single_use(self):
        first, second, third = self.launch(MCP + ARGS, call("preview_router_setting", PING), approval(), approval())
        self.assertNotIn(IP, json.dumps([first, second]))
        self.assertTrue(third["isError"])
        self.assertEqual(json.loads(second["content"][0]["text"])["diagnostic"]["status"], "Requested")
        self.assertEqual(self.probes, [(ACTIONS[PING["kind"]], dict(target=IP, ipVersion="ipv4", count=4,
                          size=64, interval=1000, ipv6SrcAddress="global"))])
        self.assertEqual(self.calls.count(("GET", WAN)), 2)

    def test_lan_source_only_once(self):
        self.data["/network/lan"] = {"ipv6": {"linkLocalAddress": "fe80::a"}}
        args = MCP + [ENABLE, "--diagnostic-target", "fe80::b", "--ping-ipv6-source", "linklocal"]
        first, second, replay = self.launch(args, call("preview_router_setting", PING), approval(), approval())
        self.assertNotIn("fe80:", str([first, second, replay]))
        self.assertEqual(json.loads(first["content"][0]["text"])["after_proposed"]["ipv6SrcAddress"], "linklocal")
        self.assertTrue(replay["isError"])
        self.assertEqual(self.probes, [(ACTIONS[PING["kind"]], dict(target="fe80::b", ipVersion="ipv6",
                          count=4, size=64, interval=1000, ipv6SrcAddress="linklocal"))])
        self.assertEqual(self.calls.count(("GET", "/network/lan")), 2)

    def test_commufa_cli(self):
        self.data[WAN] = dict(STATE, ipv6=dict(active=True, address="fe80::a"))
        args = ["apply-setting", PING["kind"], *ROUTER, "--diagnostic-target", "fe80::b",
                "--ping-ipv6-source", "commufa"]
        for flags in ([], [ENABLE], ["--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        self.assertFalse(self.probes)
        code, result = self.launch(args + [ENABLE, "--confirm"])
        self.assertEqual(code, 0)
        self.assertNotIn("fe80:", str(result))
        self.assertEqual(len(self.probes), 1)
        self.assertEqual(self.probes[0][1]["ipv6SrcAddress"], "commufa")
        self.assertNotIn(("GET", "/network/lan"), self.calls)

    def test_link_source_drift(self):
        self.data[WAN] = dict(STATE, ipv6=dict(active=True, address="fe80::a"))
        self.stale[WAN] = dict(STATE, ipv6=dict(active=True, address="fe80::c"))
        args = MCP + [ENABLE, "--diagnostic-target", "fe80::b", "--ping-ipv6-source", "commufa"]
        first, last = self.launch(args, call("preview_router_setting", PING), approval())
        self.assertNotIn("isError", first)
        self.assertTrue(last["isError"])
        self.assertFalse(self.probes)

    def test_link_source_requires_valid_distinct_address(self):
        args = MCP + [ENABLE, "--diagnostic-target", "fe80::b", "--ping-ipv6-source", "linklocal"]
        for config in ({}, {"linkLocalAddress": IP6}, {"linkLocalAddress": "fe80::0b"},
                       {"linkLocalAddress": "fe80::a", "error": True}):
            self.data["/network/lan"] = {"ipv6": config}
            first, = self.launch(args, call("preview_router_setting", PING))
            self.assertTrue(first["isError"])
        self.assertFalse(self.probes)

    def test_link_target_restrictions(self):
        for ip in ("fe80::", "fe80::1%en0", "fe80::1/64", "fe80:1::1", "ff02::1", IP, IP6):
            self.assertNotEqual(self.launch(MCP + ["--diagnostic-target", ip,
                                                   "--ping-ipv6-source", "linklocal"])[0], 0)
        self.assertNotEqual(self.launch(MCP + ["--diagnostic-target", "fe80::b"])[0], 0)
        args = ["--diagnostic-target", "fe80::b", "--ping-ipv6-source", "linklocal"]
        self.assertNotEqual(self.launch(["preview-setting", TRACE["kind"], *ROUTER, *args])[0], 0)
        self.assertNotEqual(self.launch(MCP + args + ["--max-ttl", "8"])[0], 0)
        self.assertFalse(self.calls or self.probes)
        self.data["/network/lan"] = {"ipv6": {"linkLocalAddress": "fe80::a"}}
        for fields in (TRACE, dict(PING, ping_ipv6_source="commufa"), dict(PING, ipv6SrcAddress="global")):
            first, = self.launch(MCP + args, call("preview_router_setting", fields))
            self.assertTrue(first["isError"])
        self.assertFalse(self.probes)

    def test_cli_trace(self):
        args = ["apply-setting", TRACE["kind"], *ROUTER, "--diagnostic-target", IP6]
        for flags in ([], [ENABLE], ["--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        self.assertFalse(self.probes)
        self.result = {"status": "Complete", "msg": ["private-label"]}
        code, report = self.launch(args + [ENABLE, "--confirm"])
        self.assertEqual(code, 0)
        self.assertFalse(report["changes_applied"])
        self.assertEqual(report["diagnostic"]["status"], "Complete")
        self.assertEqual(self.probes, [(ACTIONS[TRACE["kind"]], dict(target=IP6, ipVersion="ipv6", maxTTL=20))])

    def test_no_override(self):
        for args, params in (([ENABLE], PING), (ARGS, dict(PING, target=IP6)),
                             (ARGS, dict(PING, count=100)), (ARGS, dict(PING, diagnostic_target=IP6))):
            result, = self.launch(MCP + args, call("preview_router_setting", params))
            self.assertTrue(result["isError"])
        self.assertFalse(self.probes)

    def test_reject_non_unicast(self):
        for value in ("localhost", "127.0.0.1", "192.168.1.1", "::1", "fe80::1%en0",
                      "224.0.0.1", "::ffff:1.1.1.1", "1.1.1.1/24", "1.1.1.1:80", True):
            with self.assertRaises(ValueError):
                target(value)

    def test_wan_drift(self):
        self.stale[WAN] = dict(STATE, ipv6={"active": True})
        _, last = self.launch(MCP + ARGS, call("preview_router_setting", PING), approval())
        self.assertTrue(last["isError"])
        self.assertFalse(self.probes)

    def test_timeout_no_retry(self):
        self.fail_write = True
        _, last = self.launch(MCP + ARGS, call("preview_router_setting", PING), approval())
        self.assertEqual(json.loads(last["content"][0]["text"])["status"], "diagnostic_outcome_uncertain")
        self.assertEqual(len(self.probes), 1)

    def test_mcp_stop_separate_approval_and_no_body(self):
        self.result = {"msg": "private-label"}
        first, result, replay = self.launch(MCP + [ENABLE], call("preview_router_setting", STOP),
                                            approval(), approval())
        plan = json.loads(first["content"][0]["text"])
        self.assertEqual(plan["expires_in_seconds"], 30)
        self.assertIsNone(plan["before"]["ping_running"])
        self.assertIn("他の利用者", plan["warnings"][0])
        value = json.loads(result["content"][0]["text"])
        self.assertEqual(value["status"], "ping_stop_response_received")
        self.assertFalse(value["stop_verified"])
        self.assertTrue(replay["isError"])
        self.assertEqual(self.probes, [("/service/diagnostics/ping/stop", None)])

    def test_cli_stop_dry_run_and_lost_reply(self):
        args = ["apply-setting", STOP["kind"], *ROUTER]
        for flags in ([], [ENABLE], ["--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        self.assertFalse(self.probes)
        self.fail_write = True
        code, value = self.launch(args + [ENABLE, "--confirm"])
        self.assertNotEqual(code, 0)
        self.assertEqual(value["status"], "diagnostic_outcome_uncertain")
        self.assertEqual(self.probes, [("/service/diagnostics/ping/stop", None)])

    def test_stop_reject_overrides_and_missing_confirmation(self):
        for params in (dict(STOP, target=IP), dict(STOP, count=1)):
            reply, = self.launch(MCP + ARGS, call("preview_router_setting", params))
            self.assertTrue(reply["isError"])
        for args, action in ((MCP, approval()), (MCP + [ENABLE], approval(confirm=False))):
            _, reply = self.launch(args, call("preview_router_setting", STOP), action)
            self.assertTrue(reply["isError"])
        self.assertFalse(self.probes)

    @patch("link_diagnostics.time.sleep")
    def test_route_poll_cli_stops_at_complete(self, sleep):
        self.result = [REPLY, {"status": "Complete", "msg": {"x": "private-label"}}]
        _, report = self.launch(["screen", "DIAGNOSTICS", *ROUTER, "--route-checks", "5"])
        self.assertEqual(report["panels"]["diagnostics_routehops"],
                         {"status": "Complete", "message_count": 1, "checks": 2})
        self.assertEqual(self.probes, [(HOPS, {})] * 2)
        sleep.assert_called_once_with(1)

    @patch("link_diagnostics.time.sleep")
    def test_route_poll_mcp_bounded(self, sleep):
        args = dict(screen="DIAGNOSTICS", route_checks=3)
        reply, = self.launch(MCP, call("read_router_screen", args))
        panel = json.loads(reply["content"][0]["text"])["panels"]["diagnostics_routehops"]
        self.assertEqual(panel["checks"], 3)
        self.assertEqual(panel["status"], "Requested")
        self.assertEqual(self.probes, [(HOPS, {})] * 3)
        self.assertEqual(sleep.call_count, 2)

    @patch("link_diagnostics.time.sleep")
    def test_route_poll_invalid_reply_not_retried(self, sleep):
        self.result = [REPLY, {"status": "Complete", "success": False, "msg": "private-label"}]
        _, report = self.launch(["screen", "DIAGNOSTICS", *ROUTER, "--route-checks", "5"])
        self.assertIn("diagnostics_routehops", report["unavailable"])
        self.assertEqual(self.probes, [(HOPS, {})] * 2)

    def test_route_checks_restricted_before_login(self):
        for screen, checks in (("DIAGNOSTICS", True), ("DIAGNOSTICS", 0), ("DIAGNOSTICS", 6),
                               ("DIAGNOSTICS", "2"), ("REPORTS", 2), ("HOMEPAGE", 1)):
            reply, = self.launch(MCP, call("read_router_screen", dict(screen=screen, route_checks=checks)))
            self.assertTrue(reply["isError"])
        self.assertFalse(self.calls)
        self.assertFalse(self.probes)

    def test_coverage(self):
        ops = {r["name"]: r["status"] for r in coverage()["operations"]}
        for name in ACTIONS:
            self.assertEqual(ops[name], "experimental_action")
        self.assertEqual(ops["diagnostics_routehops"], "experimental_read")
        self.assertEqual(ops["diagnostics_stop_ping"], "experimental_action")

    def test_owner_ping_options_mcp(self):
        args = MCP + ARGS + ["--ping-count", "2", "--ping-size", "96", "--ping-interval-ms", "2000",
                             "--max-ttl", "9"]
        first, reply, replay = self.launch(args, call("preview_router_setting", PING), approval(), approval())
        plan = json.loads(first["content"][0]["text"])
        options = dict(count=2, size=96, interval=2000, ipVersion="ipv4", ipv6SrcAddress="global")
        self.assertEqual(plan["after_proposed"], dict(options, target="configured_target"))
        self.assertNotIn(IP, str((first, reply, replay)))
        self.assertTrue(replay["isError"])
        self.assertEqual(self.probes, [(ACTIONS[PING["kind"]], dict(options, target=IP))])

    def test_mcp_trace_ttl(self):
        args = MCP + ARGS + ["--max-ttl", "8"]
        first, second, replay = self.launch(args, call("preview_router_setting", TRACE), approval(), approval())
        self.assertNotIn(IP, json.dumps([first, second]))
        self.assertTrue(replay["isError"])
        self.assertEqual(json.loads(second["content"][0]["text"])["diagnostic"]["status"], "Requested")
        self.assertEqual(self.probes, [(ACTIONS[TRACE["kind"]], dict(target=IP, ipVersion="ipv4", maxTTL=8))])

    def test_cli_trace_ttl(self):
        args = ["apply-setting", TRACE["kind"], *ROUTER, "--diagnostic-target", IP6, "--max-ttl", "8"]
        self.assertEqual(self.launch(args)[1]["after_proposed"]["maxTTL"], 8)
        self.assertFalse(self.probes)
        self.launch(args + [ENABLE, "--confirm"])
        self.assertEqual(self.probes, [(ACTIONS[TRACE["kind"]], dict(target=IP6, ipVersion="ipv6", maxTTL=8))])

    def test_option_bounds_and_wrong_action_before_login(self):
        for flag, low, high in (("--ping-count", 1, 256), ("--ping-size", 64, 1518),
                                 ("--ping-interval-ms", 100, 3600000), ("--max-ttl", 1, 30)):
            for value in (low - 1, high + 1):
                self.assertNotEqual(self.launch(MCP + ARGS + [flag, str(value)])[0], 0)
            self.assertNotEqual(self.launch(MCP + [flag, str(low)])[0], 0)
            wrong = PING if flag == "--max-ttl" else TRACE
            args = ["preview-setting", wrong["kind"], *ROUTER, "--diagnostic-target", IP, flag, str(low)]
            self.assertNotEqual(self.launch(args)[0], 0)
        self.assertFalse(self.calls or self.probes)

    def test_boundaries_preview_only_and_no_remote_override(self):
        for count, size, interval, ttl in ((1, 64, 100, 1), (256, 1518, 3600000, 30)):
            args = MCP + ARGS + ["--ping-count", str(count), "--ping-size", str(size),
                                 "--ping-interval-ms", str(interval), "--max-ttl", str(ttl)]
            ping, trace, invalid, bad_ttl = self.launch(args, *[
                call("preview_router_setting", fields) for fields in
                (PING, TRACE, dict(PING, ping_count=2), dict(TRACE, max_ttl=2))])
            options = json.loads(ping["content"][0]["text"])["after_proposed"]
            self.assertEqual((options["count"], options["size"], options["interval"]), (count, size, interval))
            self.assertEqual(json.loads(trace["content"][0]["text"])["after_proposed"]["maxTTL"], ttl)
            self.assertTrue(invalid["isError"] and bad_ttl["isError"])
        self.assertFalse(self.probes)
