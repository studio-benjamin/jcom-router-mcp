import json

from jcom_router import SETTING_PREVIEW
from parental import TABLE_FIELDS
from test_change_contract import MAC
from test_existing_change import MockRouterCase, ENABLE, MCP, ROUTER, call, approval

SITE = "/security/managedSite"
SERVICE = "/security/managedServices"
DEVICE = "/security/managedDevices"
ROW = dict(id=9, name="private-label", active=True, schedule={"always": True})
TRUST = [dict(deviceId=3, active=True, macAddress=MAC)]
MODE = dict(kind="change_managed_device_mode", effect="block")


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[SITE] = dict(active=True, rules=[dict(ROW, type="keyword")], trust=TRUST)
        self.data[SERVICE] = dict(active=True, rules=[dict(ROW, protocol="TCP", startPort=20, endPort=22)], trust=TRUST)
        self.data[DEVICE] = dict(active=False, type="allow", maxRules=20, devices=[])

    def perform(self, change):
        return self.launch(MCP + [ENABLE], call("preview_router_setting", change), approval())

    def read_impact(self):
        code, cli = self.launch(["get", "managed_devices_get", *ROUTER])
        self.assertEqual(code, 0)
        reply, = self.launch(MCP, call("read_router_screen", {"screen": "MANAGED_DEVICES"}))
        panel = json.loads(reply["content"][0]["text"])["panels"]["managed_devices_get"]
        self.assertEqual(panel, cli["settings"])
        for secret in ("private-label", MAC):
            self.assertNotIn(secret, str(panel))
        self.assertFalse(self.writes)
        return panel.get("mode_change_impact")

    def test_exception_impact_includes_inactive_and_scheduled(self):
        timed = dict(always=False, day=["mon"], time=dict(start="08:00", end="09:00"))
        self.data[DEVICE].update(active=True, type="block", devices=[
            dict(ROW, type="allow", macAddress=MAC, services=[], schedule=timed),
            dict(ROW, type="allow", id=10, active=False)])
        impact = self.read_impact()
        self.assertEqual(impact["affected_rule_ids"], {"allow": [9, 10], "block": []})
        self.assertEqual(impact["enabled_exception_count"], 1)
        self.assertEqual(impact["scheduled_exception_count"], 1)
        self.assertEqual(impact["blocked_by"], "existing_exceptions")
        self.assertIsNone(impact["preview_change"])

    def test_mode_impact_matches_existing_previews(self):
        self.data["/gateway/about"] = dict(self.data["/gateway/about"], serialNo="private-label")
        for active, current, expected in (
                (False, "allow", MODE),
                (True, "allow", dict(kind="block_all_managed_devices")),
                (True, "block", dict(kind="allow_all_managed_devices"))):
            self.data[DEVICE].update(active=active, type=current)
            impact = self.read_impact()
            self.assertEqual(impact["preview_change"], expected)
            self.assertEqual(impact["default_block_if_switched"], current == "allow")
            reply, = self.launch(MCP, call("preview_router_setting", expected))
            self.assertNotIn("isError", reply)
            self.assertEqual(json.loads(reply["content"][0]["text"])["after_proposed"]["default_type"],
                             impact["target_default"])
            self.assertFalse(self.writes)

    def test_unknown_table_never_suggests_mode_change(self):
        self.data[DEVICE]["maxRules"] = False
        self.assertIsNone(self.read_impact()["preview_change"])
        self.data[DEVICE]["devices"] = [dict(ROW, type="block")] * 2
        self.assertIsNone(self.read_impact())

    def test_schema(self):
        schema = SETTING_PREVIEW["inputSchema"]
        for kind, fields in TABLE_FIELDS.items():
            self.assertIn(kind, schema["properties"]["kind"]["enum"])
            branch, = [item for item in schema["oneOf"] if item["properties"]["kind"].get("const") == kind]
            self.assertEqual(set(branch["required"]), set(fields))

    def test_ambiguous_schedule_blocks_table_update(self):
        row = dict(ROW, type="keyword", schedule=dict(always=True, errorCode=0))
        self.data[SITE] = dict(self.data[SITE], rules=[row])
        first, last = self.perform(dict(kind="set_managed_sites_active", active=False))
        self.assertTrue(first["isError"] and last["isError"])
        self.assertFalse(self.writes)

    def test_site_and_service_preserve_trust_and_rules(self):
        for path, kind in ((SITE, "set_managed_sites_active"), (SERVICE, "set_managed_services_active")):
            self.writes.clear()
            self.after[path] = dict(self.data[path], active=False)
            first, last = self.perform(dict(kind=kind, active=False))
            self.assertEqual(json.loads(first["content"][0]["text"])["trusted_device_count"], 1)
            self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
            self.assertEqual(self.writes, [("PUT", path, self.after[path])])
            self.check_cli(dict(kind=kind, active=False))

    def test_cli_device_enable(self):
        self.data[DEVICE]["devices"] = [dict(ROW, type="block", services=[], macAddress=MAC)]
        args = ["apply-setting", "set_managed_devices_active", *ROUTER, "--active", "on", "--effect", "allow"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.after[DEVICE] = dict(self.data[DEVICE], active=True)
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["changes_applied"])
        self.assertEqual(self.writes, [("PUT", DEVICE, self.after[DEVICE])])
        self.check_mcp(dict(kind="set_managed_devices_active", active=True, effect="allow"))

    def test_mode_single_put(self):
        self.after[DEVICE] = dict(self.data[DEVICE], type="block")
        _, last = self.perform(MODE)
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("PUT", DEVICE, dict(type="block", devices=[], active=False))])
        self.check_cli(MODE)

    def test_unsafe_mode_or_invalid_args(self):
        for change in (dict(MODE, effect="invalid"), dict(MODE, active=True),
                       dict(kind="set_managed_devices_active", active=True, effect="block"),
                       dict(kind="set_managed_devices_active", active=True), dict(kind="set_managed_sites_active", active=1)):
            self.assertTrue(self.perform(change)[0]["isError"])
        self.data[DEVICE]["active"] = True
        self.assertTrue(self.perform(MODE)[0]["isError"])
        self.data[DEVICE].update(active=False, devices=[dict(ROW, type="block", services=[], macAddress=MAC)])
        self.assertTrue(self.perform(MODE)[0]["isError"])
        self.assertFalse(self.writes)

    def test_stale_trust_stops_send(self):
        self.stale[SITE] = dict(self.data[SITE], trust=[])
        self.assertTrue(self.perform(dict(kind="set_managed_sites_active", active=False))[1]["isError"])
        self.assertFalse(self.writes)

    def test_noop_and_unknown_field(self):
        self.assertIn("already_configured", str(self.perform(dict(MODE, effect="allow"))[0]))
        self.data[SITE]["rules"][0]["unknown"] = True
        self.assertTrue(self.perform(dict(kind="set_managed_sites_active", active=False))[0]["isError"])
        self.assertFalse(self.writes)

    def test_changed_readback_no_retry(self):
        self.after[SERVICE] = dict(self.data[SERVICE], active=False, rules=[])
        _, last = self.perform(dict(kind="set_managed_services_active", active=False))
        self.assertIn("write_outcome_uncertain", str(last))
        self.assertEqual(len(self.writes), 1)


ALLOW = "allow_all_managed_devices"
BLOCK = "block_all_managed_devices"
FLAG = "--enable-device-action"


class ActiveModeTests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data["/gateway/about"]["serialNo"] = "private-label"
        self.data[DEVICE] = dict(active=True, type="allow", maxRules=20, devices=[])
        self.after[DEVICE] = dict(self.data[DEVICE], type="block")
        self.exception = dict(ROW, type="block", services=[], macAddress=MAC)

    def perform(self, **extra):
        preview = call("preview_router_setting", dict(kind=BLOCK, **extra))
        first, last, replay = self.launch(MCP + [ENABLE, FLAG, BLOCK], preview, approval(), approval())
        self.assertTrue(replay["isError"])
        return first, last

    def test_mcp_block_single_put(self):
        first, last = self.perform()
        plan = json.loads(first["content"][0]["text"])
        self.assertEqual(plan["expires_in_seconds"], 30)
        self.assertIn("全端末", str(plan["warnings"]))
        self.assertEqual(plan["after_proposed"]["default_type"], "block")
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(self.writes, [("PUT", DEVICE, dict(active=True, devices=[], type="block"))])
        self.assertEqual(self.calls.count(("GET", DEVICE)), 3)
        self.check_cli(dict(kind=BLOCK), device_action=True)

    def test_cli_allow_requires_matching_permission(self):
        self.data[DEVICE], self.after[DEVICE] = self.after[DEVICE], self.data[DEVICE]
        args = ["apply-setting", ALLOW, *ROUTER]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        for flags in ([], [FLAG, BLOCK], [FLAG, ALLOW, "--http"]):
            self.assertNotEqual(self.launch(args + [ENABLE, "--confirm", *flags])[0], 0)
        self.assertFalse(self.writes)
        self.assertEqual(self.launch(args + [ENABLE, FLAG, ALLOW, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("PUT", DEVICE, dict(active=True, devices=[], type="allow"))])
        self.check_mcp(dict(kind=ALLOW), device_action=True)

    def test_ineligible_state(self):
        self.assertTrue(self.perform(active=True)[0]["isError"])
        base = self.data[DEVICE]
        for override in (dict(active=False), dict(devices=[self.exception]), dict(type="unknown"),
                         dict(maxRules=True), dict(error=True), dict(devices=None)):
            self.data[DEVICE] = dict(base, **override)
            self.assertTrue(self.perform()[0]["isError"])
        self.data[DEVICE] = self.after[DEVICE]
        self.assertIn("already_configured", str(self.perform()[0]))
        self.assertFalse(self.writes)

    def test_exception_appeared_before_approval(self):
        self.stale[DEVICE] = dict(self.data[DEVICE], devices=[self.exception])
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_exception_appeared_after_put_no_cleanup(self):
        self.after[DEVICE]["devices"] = [self.exception]
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(self.writes, [("PUT", DEVICE, dict(active=True, devices=[], type="block"))])

    def test_timeout_matching_readback(self):
        self.fail_write = True
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(self.calls.count(("GET", DEVICE)), 3)
        self.assertEqual(len(self.writes), 1)
