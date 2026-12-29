import json

from jcom_router import SETTING_PREVIEW
from parental import EDIT_FIELDS
from test_change_contract import MAC, DEV, IP
from test_existing_change import MockRouterCase, ENABLE, MCP, ROUTER, call, approval

SITE = "/security/managedSite"
SERVICE = "/security/managedServices"
DEVICE = "/security/managedDevices"
TIMES = dict(always=False, day=["mon"], time=dict(start="10:00", end="18:00"))
BASE = dict(id=5, name="private-label", active=False, schedule=TIMES)
SITE_CHANGE = dict(kind="edit_managed_site", rule_id=5, site_type="site", rule_name="https://example.invalid")
SERVICE_CHANGE = dict(kind="edit_managed_service", rule_id=5, rule_name="new-label", protocol="UDP",
                      start_port=4560, end_port=4565)
DEVICE_CHANGE = dict(kind="edit_managed_device", rule_id=5, lan_ipv4=IP, effect="block")


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[SITE] = dict(active=True, rules=[dict(BASE, type="keyword")], trust=[])
        self.data[SERVICE] = dict(active=True, rules=[dict(BASE, protocol="TCP", startPort=100, endPort=120)])
        self.data[DEVICE] = dict(active=True, type="allow", devices=[
            dict(BASE, type="block", macAddress="02:00:00:00:00:05", services=[2])])

    def perform(self, change):
        results = self.launch(MCP + [ENABLE], call("preview_router_setting", change), approval())
        for hidden in (IP, "example.invalid", "new-label", "02:00:00"):
            self.assertNotIn(hidden, str(results))
        return results

    def verify_edit(self, change, path, **changes):
        key = "devices" if path == DEVICE else "rules"
        row = dict(self.data[path][key][0], **changes)
        self.after[path] = dict(self.data[path], **{key: [row]})
        first, last = self.perform(change)
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("PUT", path + "/5", {k: v for k, v in row.items() if k != "id"})])
        return json.loads(first["content"][0]["text"])

    def test_schema(self):
        for kind, fields in EDIT_FIELDS.items():
            schema = SETTING_PREVIEW["inputSchema"]
            self.assertIn(kind, schema["properties"]["kind"]["enum"])
            branch, = [x for x in schema["oneOf"] if x["properties"]["kind"].get("const") == kind]
            if kind == "edit_managed_service":
                self.assertEqual(set(branch["required"]), {"kind", "rule_id"})
                self.assertEqual(branch["minProperties"], 3)
                self.assertEqual(set(branch["propertyNames"]["enum"]), {"kind", *fields})
            else:
                self.assertEqual(set(branch["required"]), set(fields))

    def test_site(self):
        first = self.verify_edit(SITE_CHANGE, SITE, type="site", name=SITE_CHANGE["rule_name"])
        self.assertEqual(first["changed_fields"], ["name", "type"])

    def test_service(self):
        self.verify_edit(SERVICE_CHANGE, SERVICE, name="new-label", protocol="udp", startPort=4560, endPort=4565)
        self.check_cli(SERVICE_CHANGE)

    def test_device_preserves_services(self):
        self.verify_edit(DEVICE_CHANGE, DEVICE, name=DEV["name"], macAddress=MAC)
        self.check_cli(DEVICE_CHANGE)

    def test_always_retains_time(self):
        schedule = dict(TIMES, always=True, day=["sun", "tue", "wed", "thu", "fri", "sat", "mon"])
        self.verify_edit(dict(kind="schedule_managed_device", rule_id=5, always=True), DEVICE, schedule=schedule)

    def test_cli(self):
        args = ["apply-setting", "edit_managed_site", *ROUTER, "--rule-id", "5",
                "--site-type", "keyword", "--rule-name", "new-label"]
        result = self.launch(args)[1]
        self.assertEqual(result["status"], "preview_only")
        self.assertNotIn("new-label", str(result))
        self.assertFalse(self.writes)
        self.after[SITE] = dict(self.data[SITE], rules=[dict(BASE, type="keyword", name="new-label")])
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["changes_applied"])

    def test_conflicts(self):
        self.data[SITE]["rules"].append(dict(BASE, id=6, type="site", name="https://EXAMPLE.invalid/"))
        self.data[SERVICE]["rules"].append(dict(BASE, id=6, protocol="TCP/UDP", startPort=4565, endPort=4570))
        self.data[DEVICE]["devices"].append(dict(BASE, id=6, type="block", services=[], macAddress=MAC))
        for change in (SITE_CHANGE, DEVICE_CHANGE, SERVICE_CHANGE):
            self.assertTrue(self.perform(change)[0]["isError"])
        self.assertFalse(self.writes)

    def test_stale_device(self):
        self.stale["/gateway/devices"] = [dict(DEV, id=77)]
        self.assertTrue(self.perform(DEVICE_CHANGE)[1]["isError"])
        self.assertFalse(self.writes)

    def test_bad_arguments(self):
        for change in (dict(SITE_CHANGE, rule_id=True), dict(SITE_CHANGE, active=True),
                       dict(DEVICE_CHANGE, effect="allow"), dict(SERVICE_CHANGE, start_port=0),
                       dict(kind="schedule_managed_site", rule_id=5, always=True, days=["mon"])):
            self.assertTrue(self.perform(change)[0]["isError"])
        self.assertFalse(self.writes)

    def test_noop(self):
        change = dict(SERVICE_CHANGE, rule_name="private-label", protocol="TCP", start_port=100, end_port=120)
        self.assertIn("already_configured", str(self.perform(change)[0]))
        self.assertFalse(self.writes)

    def test_other_changes(self):
        self.after[SITE] = dict(active=False, rules=[dict(BASE, type="site", name=SITE_CHANGE["rule_name"])], trust=[])
        self.assertIn("write_outcome_uncertain", str(self.perform(SITE_CHANGE)[1]))
        self.assertEqual(len(self.writes), 1)

    def test_site_end_only_preserves_day_order(self):
        days = ["sun", "mon"]
        self.data[SITE]["rules"][0]["schedule"] = dict(TIMES, day=days)
        schedule = dict(TIMES, day=days, time=dict(start="10:00", end="20:00"))
        first = self.verify_edit(dict(kind="schedule_managed_site", rule_id=5, end_time="20:00"),
                                 SITE, schedule=schedule)
        self.assertEqual(first["after_proposed"]["schedule"]["time"], schedule["time"])

    def test_service_days_only(self):
        self.verify_edit(dict(kind="schedule_managed_service", rule_id=5, days=["fri"]),
                         SERVICE, schedule=dict(TIMES, day=["fri"]))

    def test_device_start_only_cli(self):
        args = ["apply-setting", "schedule_managed_device", *ROUTER, "--rule-id", "5", "--start-time", "09:00"]
        result = self.launch(args)[1]
        expected = dict(TIMES, time=dict(start="09:00", end="18:00"))
        self.assertEqual(result["after_proposed"]["schedule"], expected)
        self.assertFalse(self.writes)

    def test_reject_partial_always_and_invalid_merged_times(self):
        row = self.data[SITE]["rules"][0]
        for current, args in ((dict(TIMES, always=True), ["--end-time", "20:00"]),
                              (TIMES, ["--start-time", "18:00"]), (TIMES, ["--end-time", "09:00"]),
                              (TIMES, [])):
            row["schedule"] = current
            code, result = self.launch(["apply-setting", "schedule_managed_site", *ROUTER,
                                        "--rule-id", "5", *args, ENABLE, "--confirm"])
            self.assertNotEqual(code, 0)
            self.assertFalse(self.writes)

    def test_partial_rejects_changed_omitted_days(self):
        row = dict(self.data[SITE]["rules"][0], schedule=dict(TIMES, day=["fri"]))
        self.stale[SITE] = dict(self.data[SITE], rules=[row])
        first, last = self.perform(dict(kind="schedule_managed_site", rule_id=5, end_time="19:00"))
        self.assertIn("preview_id", first["content"][0]["text"])
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_service_end_only(self):
        first = self.verify_edit(dict(kind="edit_managed_service", rule_id=5, end_port=140),
                                 SERVICE, endPort=140)
        self.assertEqual(first["changed_fields"], ["endPort"])
        self.assertNotIn("private-label", str(first))

    def test_service_protocol_only_cli(self):
        args = ["apply-setting", "edit_managed_service", *ROUTER, "--rule-id", "5", "--protocol", "UDP"]
        code, result = self.launch(args)
        self.assertEqual(code, 0)
        self.assertEqual(result["changed_fields"], ["protocol"])
        self.assertEqual(result["after_proposed"]["start_port"], 100)
        self.assertFalse(self.writes)

    def test_service_partial_invalid_or_conflict(self):
        self.data[SERVICE]["rules"].append(dict(BASE, name="other", id=6, protocol="UDP",
                                                startPort=120, endPort=150))
        for patch in ({}, dict(protocol="TCP/UDP"), dict(end_port=99), dict(start_port=True),
                      dict(rule_name="other"), dict(active=True), dict(end_port=None)):
            change = dict(kind="edit_managed_service", rule_id=5, **patch)
            self.assertTrue(self.perform(change)[0]["isError"])
        self.assertFalse(self.writes)

    def test_service_partial_stale_hidden_name(self):
        row = dict(self.data[SERVICE]["rules"][0], name="other")
        self.stale[SERVICE] = dict(self.data[SERVICE], rules=[row])
        self.assertTrue(self.perform(dict(kind="edit_managed_service", rule_id=5, start_port=110))[1]["isError"])
        self.assertFalse(self.writes)
