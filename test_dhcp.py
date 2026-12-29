import json
from copy import deepcopy
from unittest.mock import Mock

import dhcp
from inventory import coverage, read_panel
from jcom_router import SETTING_PREVIEW
from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, approval, call, F, R
from test_change_contract import DATA

LAN = "/network/lan"
DEVICES = "/gateway/devices"
UPNP = "/service/upnp/portmapping"
LEASE = dict(kind="set_dhcp_lease", lease_minutes=30)
POOL = dict(kind="set_dhcp_pool", pool_start="192.168.1.10", pool_end="192.168.1.42")
OFF = dict(kind="set_dhcp_active", active=False)


def table(**fields):
    data = deepcopy(DATA["lan"])
    data["ipv4"]["dhcp"].update({"leaseTime": 3600, **fields})
    data["ipv6"] = {"active": True, "address": "private-label"}
    return data


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[LAN] = table()

    def perform(self, change):
        result = self.launch(MCP + [ENABLE], call("preview_router_setting", change), approval())
        self.assertNotIn("192.168.", json.dumps(result))
        return result

    def test_metadata(self):
        actions = coverage(screen="LANSETTING")["screens"]["LANSETTING"]["experimental_change"]
        self.assertEqual(set(actions), set(dhcp.FIELDS))
        for kind, fields in dhcp.FIELDS.items():
            item, = [s for s in SETTING_PREVIEW["inputSchema"]["oneOf"]
                     if s["properties"]["kind"].get("const") == kind]
            self.assertEqual(set(item["required"]), set(fields))
        ops = {r["name"]: r["status"] for r in coverage("network")["operations"]}
        self.assertEqual(ops["lan_update"], "experimental_change")
        self.assertEqual(ops["lan_ipv6_update"], "unverified")

    def test_summary(self):
        result = read_panel(Mock(return_value=table()), dhcp.READ)
        self.assertEqual(result["settings"]["dhcp_summary"], dict(active=True, lease_minutes=60,
                         prefix_length=24, pool_start_offset=2, pool_end_offset=254, address_count=253))
        self.assertNotIn("192.168.", json.dumps(result))

    def test_cli_lease(self):
        args = ["apply-setting", "set_dhcp_lease", *ROUTER, "--lease-minutes", "30"]
        self.assertEqual(self.launch(args)[1]["after_proposed"]["lease_minutes"], 30)
        self.assertFalse(self.writes)
        self.after[LAN] = table(leaseTime=1800)
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["changes_applied"])
        self.assertEqual(self.writes, [("PUT", LAN, dict(ipv4=self.after[LAN]["ipv4"], ipv6=None))])

    def test_pool_minimum(self):
        expected = table(startIP=POOL["pool_start"], endIP=POOL["pool_end"])
        self.after[LAN] = expected
        first, last = self.perform(POOL)
        self.assertEqual(json.loads(first["content"][0]["text"])["after_proposed"]["address_count"], 33)
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("PUT", LAN, dict(ipv4=expected["ipv4"], ipv6=None))])
        for path in (DEVICES, R, F, UPNP):
            self.assertEqual(self.calls.count(("GET", path)), 2)

    def test_toggle_off(self):
        self.after[LAN] = table(active=False)
        self.verify(OFF, "PUT", LAN, dict(ipv4=table(active=False)["ipv4"], ipv6=None), LAN, self.after[LAN])

    def test_toggle_on(self):
        self.data[LAN] = table(active=False)
        self.after[LAN] = table()
        self.verify(dict(OFF, active=True), "PUT", LAN, dict(ipv4=table()["ipv4"], ipv6=None), LAN, table())
        self.assertEqual(self.calls.count(("GET", DEVICES)), 2)

    def test_invalid_inputs(self):
        for change in (dict(POOL, pool_start="192.168.1.1"), dict(POOL, pool_end="192.168.1.41"),
                       dict(POOL, pool_start="192.168.1.0"), dict(POOL, pool_end="192.168.1.255"),
                       dict(POOL, pool_end="192.168.2.42"), dict(POOL, pool_start="192.168.1.50"),
                       dict(POOL, pool_start=1), dict(LEASE, lease_minutes=4), dict(LEASE, lease_minutes=1441),
                       dict(LEASE, lease_minutes=True), dict(OFF, active=0), dict(OFF, subnet="other")):
            self.assertTrue(self.perform(change)[0]["isError"])
        self.assertFalse(self.writes)

    def test_refuse_range_conflicts(self):
        for path in (R, DEVICES, F, UPNP):
            before = self.data[path]
            rows = [dict(ipAddress="192.168.1.50", connected=True)]
            self.data[path] = {"rules": rows} if path in (R, F) else rows
            self.assertTrue(self.perform(POOL)[0]["isError"])
            self.data[path] = before
        self.assertFalse(self.writes)

    def test_disabled_unknown_or_non_integral(self):
        for lan in (table(active=False), table(leaseTime=301), table(leaseTime=True), table(unknown=True)):
            self.data[LAN] = lan
            self.assertTrue(self.perform(LEASE)[0]["isError"])
        self.assertFalse(self.writes)

    def test_stale_devices(self):
        self.stale[DEVICES] = self.data[DEVICES] + [dict(ipAddress="192.168.1.26", connected=True)]
        first, last = self.perform(POOL)
        self.assertIn("preview_id", first["content"][0]["text"])
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_reassigned_reservation(self):
        row = self.data[R]["rules"][0]
        self.stale[R] = dict(self.data[R], rules=[dict(row, macAddress="02:00:00:00:00:02")])
        self.assertTrue(self.perform(POOL)[1]["isError"])
        self.assertFalse(self.writes)

    def test_readback_ipv6_changed(self):
        self.after[LAN] = dict(table(leaseTime=1800), ipv6=None)
        self.fail_write = True
        _, last = self.perform(LEASE)
        self.assertEqual(json.loads(last["content"][0]["text"])["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.calls[-2], ("GET", LAN))

    def test_noop(self):
        first, last = self.perform(dict(LEASE, lease_minutes=60))
        self.assertEqual(json.loads(first["content"][0]["text"])["status"], "already_configured")
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)
