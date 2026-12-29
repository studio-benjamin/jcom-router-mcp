import json

from test_existing_change import (MockRouterCase, MCP, ROUTER, ENABLE, DEV, IP, R,
                                  RESERVATION, preview, approval, call)

PATH = "/service/dmz"
ON = {"kind": "set_dmz", "active": True, "lan_ipv4": IP}
OFF = {"kind": "set_dmz", "active": False}
ENABLED = {"active": True, "destination": IP}
DISABLED = {"active": False, "destination": IP}


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[PATH] = {"active": False}

    def test_enable_mcp_bound_and_redacted(self):
        self.after[PATH] = ENABLED
        results = self.launch(MCP + [ENABLE], preview(ON), approval(), approval())
        self.assertNotIn(IP, json.dumps(results))
        self.assertTrue(results[2]["isError"])
        self.assertTrue(json.loads(results[1]["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("PUT", PATH, ENABLED)])
        self.assertEqual(self.calls.count(("GET", R)), 3)

    def test_disable_cli_keeps_destination_without_reservation(self):
        self.data[PATH] = ENABLED
        self.data[R] = {}
        args = ["apply-setting", "set_dmz", *ROUTER, "--active", "off"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.after[PATH] = DISABLED
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["changes_applied"])
        self.assertEqual(self.writes, [("PUT", PATH, DISABLED)])

    def test_invalid_or_unknown(self):
        for change in (dict(OFF, lan_ipv4=IP), dict(ON, active=1), dict(ON, lan_ipv4="192.168.1.1"),
                       dict(ON, destination=IP), dict(ON, lan_ipv4="192.168.2.20"),
                       dict(OFF, active=True)):
            result, = self.launch(MCP, preview(change))
            self.assertTrue(result["isError"])
        for data in ({"active": 0}, {"active": True}, dict(ENABLED, extra="private-label")):
            self.data[PATH] = data
            result, = self.launch(MCP, preview(OFF))
            self.assertTrue(result["isError"])
        self.assertFalse(self.writes)

    def test_reject_missing_duplicate_and_disabled_reservations(self):
        for rows in ([], [RESERVATION, RESERVATION], [dict(RESERVATION, deviceId=99)],
                     [dict(RESERVATION, active=False)], [dict(RESERVATION, macAddress="02:00:00:00:00:02")]):
            self.data[R] = dict(self.data[R], rules=rows)
            result, = self.launch(MCP, preview(ON))
            self.assertTrue(result["isError"])
        self.assertFalse(self.writes)

    def test_dhcp_disabled_or_ambiguous_device(self):
        self.data["/gateway/devices"] = [DEV, dict(DEV, id=10, connected=False, macAddress="02:00:00:00:00:03")]
        result, = self.launch(MCP, preview(ON))
        self.assertTrue(result["isError"])
        self.data["/gateway/devices"] = [DEV]
        self.data["/network/lan"] = {"ipv4": dict(self.data["/network/lan"]["ipv4"], dhcp={"active": False})}
        result, = self.launch(MCP, preview(ON))
        self.assertTrue(result["isError"])
        self.assertFalse(self.writes)

    def test_changed_identity_before_apply(self):
        self.stale["/gateway/devices"] = [dict(DEV, id=42)]
        self.stale[R] = dict(self.data[R], rules=[dict(RESERVATION, deviceId=42)])
        self.assertTrue(self.apply(ON)["isError"])
        self.assertFalse(self.writes)

    def test_lost_binding_after_write(self):
        self.after[PATH] = ENABLED
        self.after[R] = dict(self.data[R], rules=[])
        result = json.loads(self.apply(ON)["content"][0]["text"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)

    def test_noop_or_missing_approval(self):
        result, = self.launch(MCP, preview(OFF))
        self.assertNotIn("preview_id", json.loads(result["content"][0]["text"]))
        for args, action in ((MCP, approval()), (MCP + [ENABLE], approval(confirm=False))):
            _, result = self.launch(args, preview(ON), action)
            self.assertTrue(result["isError"])
        self.assertFalse(self.writes)

    def screen(self):
        reply, = self.launch(MCP, call("read_router_screen", dict(screen="DMZ", lan_ipv4=IP)))
        self.assertNotIn(IP, json.dumps(reply))
        self.assertFalse(self.writes)
        return json.loads(reply["content"][0]["text"])

    def test_read_current_target(self):
        self.data[PATH] = ENABLED
        report = self.screen()
        self.assertEqual(report["panels"]["dmz_target"], dict(matches_active_destination=True,
                         binding="connected_and_reserved", external_reachability_tested=False))
        for path in (PATH, "/network/lan", "/gateway/devices", R):
            self.assertEqual(self.calls.count(("GET", path)), 1)

    def test_cli_inactive_destination(self):
        self.data[PATH] = DISABLED
        code, report = self.launch(["screen", "DMZ", *ROUTER, "--target", IP])
        self.assertEqual(code, 0)
        self.assertNotIn(IP, str(report))
        target = report["panels"]["dmz_target"]
        self.assertFalse(target["matches_active_destination"])
        self.assertEqual(target["binding"], "connected_and_reserved")
        self.assertFalse(self.writes)

    def test_active_destination_without_binding(self):
        self.data[PATH] = ENABLED
        self.data[R] = dict(self.data[R], rules=[])
        target = self.screen()["panels"]["dmz_target"]
        self.assertTrue(target["matches_active_destination"])
        self.assertEqual(target["binding"], "reservation_unconfirmed")
        self.data["/gateway/devices"] = []
        self.assertEqual(self.screen()["panels"]["dmz_target"]["binding"], "device_unconfirmed")

    def test_reservation_status_cli_and_mcp(self):
        self.data[PATH] = ENABLED
        for status, active, rows in (
                ("table_inactive", False, [RESERVATION]), ("not_found", True, []),
                ("ambiguous", True, [RESERVATION, RESERVATION]),
                ("identity_mismatch", True, [dict(RESERVATION, deviceId=99)]),
                ("different_ip", True, [dict(RESERVATION, ipAddress="192.168.1.21")]),
                ("rule_inactive", True, [dict(RESERVATION, active=False)])):
            with self.subTest(status=status):
                self.data[R] = dict(self.data[R], active=active, rules=rows)
                target = self.screen()["panels"]["dmz_target"]
                _, cli = self.launch(["screen", "DMZ", *ROUTER, "--current-destination"])
                current = cli["panels"]["dmz_current"]
                for report in (target, current):
                    self.assertEqual(report["binding"], "reservation_unconfirmed")
                    self.assertEqual(report["reservation_status"], status)
                    for secret in (IP, DEV["macAddress"], "192.168.1.21"):
                        self.assertNotIn(secret, str(report))
        self.assertFalse(self.writes)

    def test_incomplete_tables_never_confirm_or_enable(self):
        lan = self.data["/network/lan"]
        ipv4 = lan["ipv4"]
        for path, bad in (
                ("/network/lan", dict(lan, errorCode=1)),
                ("/network/lan", dict(lan, ipv4=dict(ipv4, errors=[]))),
                ("/network/lan", dict(lan, ipv4=dict(ipv4, dhcp={"active": True, "failure": True}))),
                ("/gateway/devices", [dict(DEV, success=False)]),
                ("/gateway/devices", [DEV, {"error": "private-label"}]),
                (R, dict(self.data[R], rules=[RESERVATION, {"failure": True}])),
                (R, dict(self.data[R], rules=[dict(RESERVATION, deviceId=True)])),
                (R, dict(self.data[R], rules=[dict(RESERVATION, active=1)]))):
            original = self.data[path]
            self.data[path] = bad
            self.assertEqual(self.screen()["panels"]["dmz_target"]["binding"], "unavailable")
            first, last = self.launch(MCP + [ENABLE], preview(ON), approval())
            self.assertTrue(first["isError"] and last["isError"])
            self.data[path] = original
        self.assertFalse(self.writes)

    def test_error_in_readback_reservation_never_retries(self):
        self.after[PATH] = ENABLED
        self.after[R] = dict(self.data[R], rules=[dict(RESERVATION, errorCode=1)])
        _, result, replay = self.launch(MCP + [ENABLE], preview(ON), approval(), approval())
        self.assertEqual(json.loads(result["content"][0]["text"])["status"], "write_outcome_uncertain")
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("PUT", PATH, ENABLED)])

    def test_failed_read_cannot_confirm_binding_or_enable(self):
        self.data[R] = dict(self.data[R], success=False)
        report = self.screen()
        self.assertIn("dmz_target", report["unavailable"])
        self.assertEqual(report["panels"]["dmz_target"]["binding"], "unavailable")
        result, = self.launch(MCP, preview(ON))
        self.assertTrue(result["isError"])
        self.assertFalse(self.writes)

    def test_invalid_target_before_login(self):
        result, = self.launch(MCP, call("read_router_screen", dict(screen="DMZ", lan_ipv4="203.0.113.1")))
        self.assertTrue(result["isError"])
        self.assertFalse(self.calls)

    def test_current_destination_redacted_cli_mcp(self):
        self.data[PATH] = ENABLED
        code, report = self.launch(["screen", "DMZ", *ROUTER, "--current-destination"])
        self.assertEqual(code, 0)
        reply, = self.launch(MCP, call("read_router_screen", dict(screen="DMZ", current_destination=True)))
        self.assertEqual(report, json.loads(reply["content"][0]["text"]))
        self.assertEqual(report["panels"]["dmz_current"],
                         dict(binding="connected_and_reserved", external_reachability_tested=False))
        for secret in (IP, DEV["macAddress"]):
            self.assertNotIn(secret, str(report))
        for path in (PATH, "/network/lan", "/gateway/devices", R):
            self.assertEqual(self.calls.count(("GET", path)), 2)
        self.assertFalse(self.writes)

    def test_current_destination_inactive_or_invalid(self):
        for data in (DISABLED, {"active": True}, {"active": True, "destination": "bad"}):
            self.data[PATH] = data
            code, report = self.launch(["screen", "DMZ", *ROUTER, "--current-destination"])
            if data["active"]:
                self.assertIn("dmz_current", report["unavailable"])
            else:
                self.assertEqual(report["panels"]["dmz_current"]["binding"], "inactive")
            self.assertNotIn(IP, str(report))
        for path in ("/network/lan", "/gateway/devices", R):
            self.assertNotIn(("GET", path), self.calls)
        self.assertFalse(self.writes)

    def test_current_destination_unconfirmed(self):
        self.data[PATH] = ENABLED
        self.data[R] = dict(self.data[R], rules=[])
        args = ["screen", "DMZ", *ROUTER, "--current-destination"]
        self.assertEqual(self.launch(args)[1]["panels"]["dmz_current"]["binding"], "reservation_unconfirmed")
        self.data[R] = dict(self.data[R], success=False)
        self.assertIn("dmz_current", self.launch(args)[1]["unavailable"])
        self.assertFalse(self.writes)

    def test_current_destination_invalid_before_login(self):
        for args in (dict(screen="DMZ", current_destination=True, lan_ipv4=IP),
                     dict(screen="DMZ", current_destination=1), dict(screen="DMZ", current_destination=False),
                     dict(screen="REPORTS", current_destination=True)):
            reply, = self.launch(MCP, call("read_router_screen", args))
            self.assertTrue(reply["isError"])
        self.assertNotEqual(self.launch(["screen", "DMZ", *ROUTER, "--current-destination", "--target", IP])[0], 0)
        self.assertFalse(self.calls or self.writes)

    def test_default_screen_no_extra_reads(self):
        self.launch(["screen", "DMZ", *ROUTER])
        self.assertNotIn(("GET", R), self.calls)
        self.assertNotIn(("GET", "/gateway/devices"), self.calls)

    def test_timeout_even_when_matching(self):
        self.after[PATH] = ENABLED
        self.fail_write = True
        result = json.loads(self.apply(ON)["content"][0]["text"])
        self.assertTrue(result["settings_match"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)
