import json
from unittest.mock import Mock

from inventory import read_panel, coverage
from jcom_router import SETTING_PREVIEW
from system_settings import FIELDS
from test_existing_change import MockRouterCase, MCP, ENABLE, ROUTER, approval, call

TIME = "/gateway/datetime"
LOG = "/service/log"
HOST = "private-label.test"
DATA = dict(timeZone=122, daylightSavingTime=dict(active=False, startDate=None, endDate=None),
            ntp=dict(active=True, server=[HOST]))
FILTER = dict(active=False, facility=[1], period=0)
ZONE = dict(kind="set_time_zone", zone_index=3)
ADD = dict(kind="add_ntp_server", ntp_host="other.test")
SHOW = dict(kind="set_log_filter", facility="firewall", period="last_week")


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[TIME] = dict(DATA, currentDateTime="12:00:01")
        self.data[LOG] = dict(FILTER, log=[{"msg": "private-label"}])

    def perform(self, change):
        return self.launch(MCP + [ENABLE], call("preview_router_setting", change), approval())

    def check_change(self, change, path, body, **extra):
        self.after[path] = dict(body, **extra)
        _, last = self.perform(change)
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("PUT", path, body)])
        self.assertEqual(self.calls.count(("GET", path)), 3)
        if path == TIME:
            self.check_cli(change)

    def test_zone_catalog(self):
        from system_settings import ZONES
        self.assertEqual([row["zone_index"] for row in ZONES], list(range(162)))
        self.assertEqual(ZONES[122], dict(zone_index=122, example="(GMT+09:00) Tokyo", dst_supported=False))

    def test_zone_selector_offline_cli_mcp(self):
        tool = "list_router_time_zones"
        for query, expected in (("  tokYO ", [122]), ("3", [3]), ("unlisted", [])):
            code, cli = self.launch(["time-zones", "--query", query])
            self.assertEqual(code, 0)
            reply, = self.launch(["mcp"], call(tool, {"query": query}))
            self.assertEqual(cli, json.loads(reply["content"][0]["text"]))
            self.assertEqual([row["zone_index"] for row in cli["zones"]], expected)
        listing, reply = self.launch(["mcp"], {"jsonrpc": "2.0", "method": "tools/list"}, call(tool, {}))
        self.assertTrue(next(t for t in listing["tools"] if t["name"] == tool)["annotations"]["readOnlyHint"])
        self.assertEqual(json.loads(reply["content"][0]["text"])["count"], 162)
        for args in ({"query": True}, {"query": "x" * 81}, {"query": "bad\n"}, {"zone_index": 2}):
            reply, = self.launch(["mcp"], call(tool, args))
            self.assertTrue(reply["isError"])
        self.assertFalse(self.calls)

    def test_zone_and_dst_cli(self):
        self.data[TIME] = dict(DATA, timeZone=3, daylightSavingTime=dict(DATA["daylightSavingTime"], active=True))
        args = ["apply-setting", "set_time_zone_and_dst", *ROUTER, "--zone-index", "122", "--active", "off"]
        for flags in ([], [ENABLE], ["--confirm"]):
            _, report = self.launch(args + flags)
            self.assertEqual(report["status"], "preview_only")
            self.assertTrue(report["before"]["daylight_saving"])
            self.assertFalse(report["after_proposed"]["daylight_saving"])
            self.assertNotIn(HOST, str(report))
        self.assertFalse(self.writes)
        self.after[TIME] = DATA
        self.assertEqual(self.launch(args + [ENABLE, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("PUT", TIME, DATA)])

    def test_zone_and_dst_mcp(self):
        expected = dict(DATA, timeZone=3, daylightSavingTime=dict(DATA["daylightSavingTime"], active=True))
        self.after[TIME] = expected
        change = dict(kind="set_time_zone_and_dst", zone_index=3, active=True)
        first, last, replay = self.launch(MCP + [ENABLE], call("preview_router_setting", change),
                                          approval(), approval())
        self.assertNotIn(HOST, str((first, last, replay)))
        self.assertIn("applied_readback_verified", str(last))
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("PUT", TIME, expected)])

    def test_zone_and_dst_refuses_ambiguous_or_stale(self):
        change = dict(kind="set_time_zone_and_dst", zone_index=3, active=True)
        for bad in (dict(change, zone_index=122), dict(change, active=1), dict(change, zone_index=-1),
                    dict(kind=change["kind"], zone_index=3), dict(change, ntp_host=HOST)):
            self.assertTrue(self.perform(bad)[0]["isError"])
        self.calls.clear()
        self.stale[TIME] = dict(DATA, ntp=dict(active=True, server=["changed.test"]))
        first, last = self.perform(change)
        self.assertIn("preview_id", str(first))
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_zone_and_dst_uncertain_readback(self):
        self.after[TIME] = dict(DATA, timeZone=3)
        _, reply = self.perform(dict(kind="set_time_zone_and_dst", zone_index=3, active=True))
        self.assertIn("write_outcome_uncertain", str(reply))
        self.assertEqual(len(self.writes), 1)

    def test_metadata(self):
        actions = {x["name"] for x in coverage()["operations"] if x["status"] == "experimental_change"}
        self.assertTrue({"datetime_update", "log_set_filter"} <= actions)
        for kind, fields in FIELDS.items():
            schema, = [s for s in SETTING_PREVIEW["inputSchema"]["oneOf"]
                       if s["properties"]["kind"].get("const") == kind]
            if kind == "set_log_filter":
                self.assertEqual(schema["required"], ["kind"])
                self.assertEqual(schema["minProperties"], 2)
                self.assertEqual(set(schema["propertyNames"]["enum"]), {"kind", *fields})
            else:
                self.assertEqual(set(schema["required"]), set(fields))

    def test_mask(self):
        for operation, path in (("datetime_get", TIME), ("log_get", LOG)):
            result = read_panel(Mock(return_value=self.data[path]), operation)
            self.assertNotIn("private-label", json.dumps(result))
            self.assertNotIn("format_unavailable", result["settings"])
        self.assertEqual(result["settings"]["entry_count"], 1)

    def test_zone_clock_tick(self):
        self.stale[TIME] = dict(DATA, currentDateTime="12:00:02")
        self.check_change(ZONE, TIME, dict(DATA, timeZone=3), currentDateTime="12:00:03")

    def test_dst(self):
        self.data[TIME] = dict(DATA, timeZone=3)
        expected = dict(self.data[TIME], daylightSavingTime=dict(DATA["daylightSavingTime"], active=True))
        self.check_change(dict(kind="set_daylight_saving", active=True), TIME, expected)

    def test_add(self):
        self.check_change(ADD, TIME, dict(DATA, ntp=dict(active=True, server=[HOST, "other.test"])))

    def test_edit_ntp_client_parity(self):
        self.check_setting_parity(dict(kind="edit_ntp_server", server_number=1, ntp_host="other.test"),
                                  TIME, dict(DATA, ntp=dict(active=True, server=["other.test"])))

    def test_edit_cli_dry_run(self):
        args = ["apply-setting", "edit_ntp_server", *ROUTER, "--server-number", "1", "--ntp-host", "other.test"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        expected = dict(DATA, ntp=dict(active=True, server=["other.test"]))
        self.after[TIME] = expected
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["changes_applied"])
        self.assertEqual(self.writes, [("PUT", TIME, expected)])

    def test_delete(self):
        self.data[TIME] = dict(DATA, ntp=dict(active=True, server=["other.test", HOST]))
        self.check_change(dict(kind="delete_ntp_server", server_number=1), TIME, DATA)

    def test_period_only_defaults_empty_facility(self):
        self.data[LOG] = dict(FILTER, facility=[])
        _, cli = self.launch(["get", "log_get", *ROUTER])
        settings = cli["settings"]
        self.assertIsNone(settings["facility"])
        self.assertEqual(settings["initial_facility"], "event")
        self.assertEqual(settings["admin_facility_options"], ["event", "firewall"])
        self.assertIn("last_week", settings["period_options"])
        expected = dict(active=True, facility=[1], period=2)
        self.after[LOG] = dict(expected, log=[{"msg": "private-label"}])
        args = ["apply-setting", "set_log_filter", *ROUTER, "--period", "last_week"]
        for flags in ([], [ENABLE], ["--confirm"]):
            _, report = self.launch(args + flags)
            self.assertTrue(report["facility_defaulted"])
            self.assertEqual(set(report["changed_fields"]), {"active", "period", "facility"})
            self.assertIn("event", report["warnings"][0])
        self.assertFalse(self.writes)
        self.assertEqual(self.launch(args + [ENABLE, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("PUT", LOG, expected)])

    def test_mcp_partial_filters(self):
        for fields, facility, period in ((dict(facility="firewall"), 4, 0), (dict(period="yesterday"), 1, 1)):
            self.writes.clear()
            expected = dict(active=True, facility=[facility], period=period)
            self.after[LOG] = expected
            first, last, replay = self.launch(MCP + [ENABLE], call("preview_router_setting",
                                              dict(kind="set_log_filter", **fields)), approval(), approval())
            report = json.loads(first["content"][0]["text"])
            self.assertFalse(report["facility_defaulted"])
            self.assertEqual(set(report["changed_fields"]), {"active", *fields})
            self.assertIn("applied_readback_verified", str(last))
            self.assertTrue(replay["isError"])
            self.assertEqual(self.writes, [("PUT", LOG, expected)])

    def test_partial_filter_stale_and_hidden(self):
        self.stale[LOG] = dict(FILTER, facility=[4])
        first, last = self.perform(dict(kind="set_log_filter", period="yesterday"))
        self.assertIn("preview_id", str(first))
        self.assertTrue(last["isError"])
        self.stale.clear()
        self.data[LOG] = dict(FILTER, facility=[5])
        for fields in ({}, dict(facility=None), dict(period="yesterday"), dict(facility="cable_modem")):
            self.assertTrue(self.perform(dict(kind="set_log_filter", **fields))[0]["isError"])
        self.assertFalse(self.writes)

    def test_filter_log_churn(self):
        self.stale[LOG] = dict(FILTER, log=[])
        self.check_change(SHOW, LOG, dict(active=True, facility=[4], period=2), log=[{"msg": "private-label"}])

    def test_reject(self):
        for bad in (dict(ZONE, zone_index=True), dict(ZONE, zone_index=162),
                    dict(kind="set_daylight_saving", active=True),
                    dict(kind="delete_ntp_server", server_number=1), dict(ADD, ntp_host=HOST.upper()),
                    dict(ADD, ntp_host="https://example.test"), dict(ADD, ntp_host="x" * 33),
                    dict(SHOW, facility=True), dict(SHOW, period="unknown"), dict(SHOW, active=True)):
            self.assertTrue(self.perform(bad)[0]["isError"])
        self.assertFalse(self.writes)

    def test_noop(self):
        first, last = self.perform(dict(ZONE, zone_index=122))
        self.assertEqual(json.loads(first["content"][0]["text"])["status"], "already_configured")
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_custom_dates_and_capacity(self):
        for table in (dict(DATA, daylightSavingTime=dict(active=True, startDate="custom")),
                      dict(DATA, ntp=dict(active=True, server=["a.test", "b.test", HOST]))):
            self.data[TIME] = table
            self.assertTrue(self.perform(ADD)[0]["isError"])
        self.assertFalse(self.writes)

    def test_stale_host(self):
        self.stale[TIME] = dict(DATA, ntp=dict(active=True, server=["changed.test"]))
        self.assertTrue(self.perform(ZONE)[1]["isError"])
        self.assertFalse(self.writes)

    def test_unknown_readback_no_retry(self):
        self.fail_write = True
        self.after[LOG] = dict(active=True, facility=[4], period=2, unexpected=True)
        _, last = self.perform(SHOW)
        self.assertEqual(json.loads(last["content"][0]["text"])["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)
