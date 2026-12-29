import json

from jcom_router import SETTING_PREVIEW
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

    def test_schema_exposes_only_schedule_fields(self):
        schema, = [item for item in SETTING_PREVIEW["inputSchema"]["oneOf"]
                   if item["properties"]["kind"].get("const") == "reboot_schedule"]
        self.assertEqual(schema["required"], ["kind"])
        self.assertEqual(schema["minProperties"], 2)
        self.assertEqual(set(schema["propertyNames"]["enum"]), {"kind", "active", "day", "start_time"})

    def test_mcp_partial_schedule_preserves_omitted_fields(self):
        self.data[S]["active"] = False
        for fields in (dict(day="mon"), dict(start_time="09:00"), dict(day="mon", start_time="09:00"),
                       dict(active=True, day="mon"), dict(active=True, start_time="09:00")):
            self.writes.clear()
            after = dict(active=fields.get("active", False), day=[fields.get("day", "wed")],
                         startTime=fields.get("start_time", "03:00"))
            self.after[S] = after
            request = call("preview_router_setting", dict(kind="reboot_schedule", **fields))
            first, last, replay = self.launch(MCP + [ENABLE], request, approval(), approval())
            report = json.loads(first["content"][0]["text"])
            self.assertEqual(set(report["changed_fields"]), set(fields))
            self.assertEqual(report["after_proposed"]["active"], after["active"])
            self.assertIn("applied_readback_verified", str(last))
            self.assertTrue(replay["isError"])
            self.assertEqual(self.writes, [("PUT", S, dict(after, day=after["day"][0]))])

    def test_cli_time_only(self):
        args = ["apply-setting", "reboot_schedule", *ROUTER, "--start-time", "00:00"]
        for flags in ([], [ENABLE], ["--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.after[S] = dict(self.data[S], startTime="00:00")
        self.assertEqual(self.launch(args + [ENABLE, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("PUT", S, dict(active=True, day="wed", startTime="00:00"))])

    def test_omitted_activation_drift(self):
        self.stale[S] = dict(self.data[S], active=False)
        first, last = self.launch(MCP + [ENABLE], call("preview_router_setting",
                                                       dict(kind="reboot_schedule", day="fri")), approval())
        self.assertIn("preview_id", str(first))
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_invalid_input_or_bad_response(self):
        for fields in ({}, dict(day=None), dict(start_time="09:01"), dict(active=1), dict(days=["mon"])):
            params = dict(kind="reboot_schedule", **fields)
            result, = self.launch(MCP + [ENABLE], call("preview_router_setting", params))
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
