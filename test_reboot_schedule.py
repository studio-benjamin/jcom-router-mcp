import json

from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, S, call, approval, preview

TOGGLE = dict(kind="reboot_schedule", active=False)
CLI = ["apply-setting", "reboot_schedule", *ROUTER, "--active", "off"]


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[S] = dict(active=True, day=["wed"], startTime="03:00")

    def test_read_cli_and_mcp(self):
        code, cli = self.launch(["get", "reboot_schedule_get", *ROUTER])
        reply, = self.launch(MCP, call("read_router_screen", {"screen": "FACTORY_RESET"}))
        self.assertEqual(code, 0)
        settings = json.loads(reply["content"][0]["text"])["panels"]["reboot_schedule_get"]
        self.assertEqual(cli["settings"], settings)
        self.assertEqual(settings, dict(active=True, day="wed", start_time="03:00"))
        self.assertFalse(self.writes)

    def test_cli_dry_run_and_explicit_apply(self):
        for flags in ([], [ENABLE], ["--confirm"]):
            _, report = self.launch(CLI + flags)
            self.assertEqual(report["status"], "preview_only")
            self.assertEqual(report["after_proposed"], dict(active=False, day="wed", start_time="03:00"))
        self.assertFalse(self.writes)
        self.after[S] = dict(self.data[S], active=False)
        code, report = self.launch(CLI + [ENABLE, "--confirm"])
        self.assertEqual(code, 0)
        self.assertEqual(report["status"], "applied_readback_verified")
        self.assertEqual(self.writes, [("PUT", S, dict(active=False, day="wed", startTime="03:00"))])

    def test_mcp_enable_preserves_disabled_time(self):
        self.data[S] = dict(active=False, day=["sun"], startTime="00:00")
        self.verify(dict(TOGGLE, active=True), "PUT", S, dict(active=True, day="sun", startTime="00:00"),
                    S, dict(self.data[S], active=True))

    def test_missing_pair_or_bad_response(self):
        for params in (dict(TOGGLE, day="mon"), dict(TOGGLE, start_time="09:00")):
            result, = self.launch(MCP + [ENABLE], preview(params))
            self.assertTrue(result["isError"])
        for fields in (dict(day=[]), dict(day=["mon", "wed"]), dict(startTime="03:30"),
                       dict(success=False), dict(error="private-label")):
            self.data[S] = dict(active=True, day=["wed"], startTime="03:00") | fields
            _, result = self.launch(["screen", "FACTORY_RESET", *ROUTER])
            self.assertEqual(result["unavailable"], ["reboot_schedule_get"])
            first, last = self.launch(MCP + [ENABLE], preview(TOGGLE), approval())
            self.assertTrue(first["isError"] and last["isError"])
        self.assertFalse(self.writes)

    def test_drift_and_noop(self):
        self.stale[S] = dict(self.data[S], startTime="04:00")
        self.assertTrue(self.apply(TOGGLE)["isError"])
        self.stale.clear()
        self.data[S]["active"] = False
        _, report = self.launch(CLI + [ENABLE, "--confirm"])
        self.assertEqual(report["status"], "already_configured")
        self.assertFalse(self.writes)

    def test_unexpected_readback_no_retry(self):
        self.after[S] = dict(self.data[S], active=False, day=["mon"])
        report = json.loads(self.apply(TOGGLE)["content"][0]["text"])
        self.assertEqual(report["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)
