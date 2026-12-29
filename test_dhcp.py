import io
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

    def test_pool_blocks_failed_dependencies_before_approval(self):
        for path, field in ((R, "rules"), (F, "rules"), (DEVICES, None), (UPNP, None)):
            with self.subTest(path=path):
                original = self.data[path]
                rows = [dict(ipAddress="192.168.1.20", connected=False, failure=False)]
                self.data[path] = dict(original, **{field: rows}) if field else rows
                first, last = self.perform(POOL)
                self.assertTrue(first["isError"] and last["isError"])
                self.data[path] = original
        self.assertFalse(self.writes)

    def test_metadata(self):
        actions = coverage(screen="LANSETTING")["screens"]["LANSETTING"]["experimental_change"]
        self.assertEqual(set(actions), {*dhcp.FIELDS, *dhcp.ADDRESS_FIELDS})
        for kind, fields in {**dhcp.FIELDS, **dhcp.ADDRESS_FIELDS}.items():
            item, = [s for s in SETTING_PREVIEW["inputSchema"]["oneOf"]
                     if s["properties"]["kind"].get("const") == kind]
            if kind == "set_dhcp_pool":
                self.assertEqual(item["required"], ["kind"])
                self.assertEqual(item["minProperties"], 2)
                self.assertEqual(set(item["propertyNames"]["enum"]), {"kind", *fields})
            else:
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
            self.assertEqual(self.calls.count(("GET", path)), 3)
        self.check_cli(POOL)

    def test_end_only_preserves_start(self):
        self.after[LAN] = table(endIP=POOL["pool_end"])
        first, last = self.perform(dict(kind="set_dhcp_pool", pool_end=POOL["pool_end"]))
        self.assertEqual(json.loads(first["content"][0]["text"])["after_proposed"]["pool_start_offset"], 2)
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(self.writes, [("PUT", LAN, dict(ipv4=self.after[LAN]["ipv4"], ipv6=None))])

    def test_start_only_cli(self):
        args = ["apply-setting", "set_dhcp_pool", *ROUTER, "--pool-start", POOL["pool_start"]]
        code, result = self.launch(args)
        self.assertEqual(code, 0)
        self.assertEqual(result["after_proposed"]["address_count"], 245)
        self.assertFalse(self.writes)

    def test_partial_rejected(self):
        for fields in ({}, {"pool_end": None}, {"pool_start": "192.168.1.240"}, {"active": True}):
            self.assertTrue(self.perform(dict(kind="set_dhcp_pool", **fields))[0]["isError"])
        self.assertFalse(self.writes)

    def test_pool_failed_reads(self):
        for path in (LAN, R, F):
            old = self.data[path]
            self.data[path] = dict(old, success=False)
            self.assertTrue(self.perform(POOL)[0]["isError"])
            self.data[path] = old
        self.assertFalse(self.writes)

    def test_omitted_start_changed_before_approval(self):
        self.stale[LAN] = table(startIP="192.168.1.3")
        self.assertTrue(self.perform(dict(kind="set_dhcp_pool", pool_end=POOL["pool_end"]))[1]["isError"])
        self.assertFalse(self.writes)

    def test_pool_readback_detects_changed_binding(self):
        self.after[LAN] = table(endIP=POOL["pool_end"])
        self.after[R] = dict(self.data[R], rules=[])
        _, last = self.perform(dict(kind="set_dhcp_pool", pool_end=POOL["pool_end"]))
        self.assertIn("write_outcome_uncertain", str(last))
        self.assertEqual(len(self.writes), 1)

    def test_toggle_off(self):
        self.after[LAN] = table(active=False)
        self.verify(OFF, "PUT", LAN, dict(ipv4=table(active=False)["ipv4"], ipv6=None), LAN, self.after[LAN])
        self.check_cli(OFF)

    def test_toggle_on(self):
        self.data[LAN] = table(active=False)
        self.after[LAN] = table()
        result = json.loads(self.apply(dict(OFF, active=True))["content"][0]["text"])
        self.assertEqual(result["status"], "applied_readback_verified")
        self.assertFalse(result["write_verified_on_device"])
        self.assertEqual(self.writes, [("PUT", LAN, dict(ipv4=table()["ipv4"], ipv6=None))])
        self.assertEqual(self.calls[-6:-1], [("GET", path) for path in (LAN, R, DEVICES, F, UPNP)])
        self.assertEqual(self.calls.count(("GET", DEVICES)), 3)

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


class SubnetTests(MockRouterCase):
    change = dict(kind=dhcp.NARROW, lan_prefix=24)

    def setUp(self):
        super().setUp()
        state = table(startIP="10.2.3.10", endIP="10.2.3.200")
        state["ipv4"].update(ipAddress="10.2.3.1", subnet="255.0.0.0")
        self.data.update({LAN: state, "/network/qmode": {"operation": "router"},
                          "/service/dmz": {"active": False}, DEVICES: [dict(ipAddress="10.2.3.17", connected=True)],
                          R: {"rules": [dict(ipAddress="10.2.3.17")]}})
        self.after[LAN] = deepcopy(state)
        self.after[LAN]["ipv4"]["subnet"] = "255.255.255.0"

    def perform(self, **fields):
        response = self.launch(MCP + [ENABLE], call("preview_router_setting", dict(self.change, **fields)),
                               approval(), approval())
        self.assertTrue(response[2]["isError"])
        self.assertNotIn("10.2.3.", str(response))
        self.assertNotIn("private-label", str(response))
        return response[:2]

    def test_mixed_router_state_blocks_write(self):
        for extra in (dict(connection={"password": "private-label"}), dict(mine=[]), dict(qmode="extender")):
            self.data["/network/qmode"] = dict(operation="router", **extra)
            self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_single_put_and_readback(self):
        first, last = self.perform()
        self.assertEqual(json.loads(first["content"][0]["text"])["before"]["prefix_length"], 8)
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(self.writes, [("PUT", LAN, dict(ipv4=self.after[LAN]["ipv4"], ipv6=None))])
        for path in (R, DEVICES, F, UPNP, "/network/qmode", "/service/dmz", LAN):
            self.assertEqual(self.calls.count(("GET", path)), 3)

    def test_cli_gates(self):
        args = ["apply-setting", dhcp.NARROW, *ROUTER, "--lan-prefix", "16"]
        self.assertEqual(self.launch(args)[1]["after_proposed"]["prefix_length"], 16)
        for flags in ([ENABLE], ["--confirm"], [ENABLE, "--confirm", "--http"]):
            self.launch(args + flags)
        self.assertFalse(self.writes)
        self.after[LAN]["ipv4"]["subnet"] = "255.255.0.0"
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["changes_applied"])
        self.assertEqual(len(self.writes), 1)

    def combined(self):
        self.data[LAN]["ipv4"]["dhcp"]["endIP"] = "10.2.4.200"
        self.change = dict(kind=dhcp.NARROW_POOL, lan_prefix=24, pool_start="10.2.3.10", pool_end="10.2.3.200")

    def test_combined_mcp(self):
        self.combined()
        first, last = self.perform()
        proposal = json.loads(first["content"][0]["text"])
        self.assertEqual(proposal["after_proposed"]["address_count"], 191)
        self.assertEqual(proposal["after_proposed"]["prefix_length"], 24)
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(self.writes, [("PUT", LAN, dict(ipv4=self.after[LAN]["ipv4"], ipv6=None))])
        for path in (R, DEVICES, F, UPNP, LAN):
            self.assertEqual(self.calls.count(("GET", path)), 3)

    def test_combined_cli(self):
        self.combined()
        args = ["apply-setting", dhcp.NARROW_POOL, *ROUTER, "--lan-prefix", "24",
                "--pool-start", self.change["pool_start"], "--pool-end", self.change["pool_end"]]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        for flags in ([ENABLE], ["--confirm"], [ENABLE, "--confirm", "--http"]):
            self.launch(args + flags)
        self.assertFalse(self.writes)
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["changes_applied"])
        self.assertEqual(len(self.writes), 1)

    def test_combined_rejects_invalid_ranges(self):
        self.combined()
        for override in (dict(pool_start="10.2.3.9"), dict(pool_end="10.2.4.100"),
                         dict(pool_end="10.2.3.41"), dict(lan_prefix=8), dict(pool_start=None)):
            self.assertTrue(self.perform(**override)[0]["isError"])
        self.data[LAN]["ipv4"]["dhcp"]["endIP"] = self.change["pool_end"]
        self.assertTrue(self.perform()[0]["isError"])
        del self.change["pool_end"]
        self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_combined_boundary_crossing(self):
        self.combined()
        for path in (DEVICES, R, F, UPNP):
            original = self.data[path]
            rows = [dict(ipAddress="10.2.3.201", connected=False)]
            self.data[path] = {"rules": rows} if path in (R, F) else rows
            self.assertTrue(self.perform()[0]["isError"])
            self.data[path] = original
        self.assertFalse(self.writes)

    def test_combined_stale_and_partial(self):
        self.combined()
        self.stale[DEVICES] = []
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)
        self.stale.clear()
        self.after[LAN]["ipv4"]["subnet"] = "255.0.0.0"
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)

    def test_no_expansion_or_invalid_mask(self):
        for value in (True, "24", 8, 25, 24.0):
            self.assertTrue(self.perform(lan_prefix=value)[0]["isError"])
        self.data[LAN] = deepcopy(self.after[LAN])
        self.assertTrue(self.perform(lan_prefix=16)[0]["isError"])
        self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_dependencies(self):
        for path, data in [(DEVICES, [dict(ipAddress="10.2.4.20", connected=False)]),
                           (R, {"rules": [dict(ipAddress="10.2.3.201")]}),
                           (F, {"rules": [dict(ipAddress="10.2.3.255")]}),
                           (UPNP, [dict(ipAddress="10.2.3.0")]),
                           ("/network/qmode", {"operation": "bridge"}),
                           ("/service/dmz", {"active": True}), (R, {"error": "bad", "rules": []})]:
            original = self.data[path]
            self.data[path] = data
            self.assertTrue(self.perform()[0]["isError"])
            self.data[path] = original
        self.data[LAN]["ipv4"]["dhcp"]["endIP"] = "10.2.4.200"
        self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_router_octet_and_lan_error(self):
        self.data[LAN]["ipv4"]["ipAddress"] = "10.2.2.50"
        self.assertTrue(self.perform(lan_prefix=16)[0]["isError"])
        self.data[LAN]["ipv4"]["ipAddress"] = "10.2.3.1"
        self.data[LAN]["success"] = False
        self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_dependency_drift_before_approval(self):
        self.stale[R] = {"rules": []}
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_dependency_drift_after_put(self):
        self.after[R] = {"rules": []}
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)

    def test_timeout_never_retries(self):
        self.fail_write = True
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.calls.count(("GET", LAN)), 3)


class ExpansionTests(MockRouterCase):
    change = dict(kind=dhcp.EXPAND, lan_prefix=16)
    routes = "/service/staticRoute"
    wan = "/network/wan/0"

    def setUp(self):
        super().setUp()
        state = table(startIP="10.2.3.10", endIP="10.2.3.200")
        state["ipv4"].update(ipAddress="10.2.3.1")
        v4 = dict(active=True, address="198.51.100.2", subnet="255.255.255.0", gateway="198.51.100.1",
                  dnsAuto=False, dnsServer1="192.0.2.3", dnsServer2="")
        self.data.update({LAN: state, "/network/qmode": {"operation": "router"},
                          "/service/dmz": {"active": False}, DEVICES: [], R: {"rules": []},
                          "/network/wan": {"interfaces": [dict(id=0, switchMode="router", connectivity="connected")]},
                          self.wan: dict(id=0, switchMode="router", connectionType="static", ipv4=v4),
                          self.routes: {"list": []}})
        self.after[LAN] = deepcopy(state)
        self.after[LAN]["ipv4"]["subnet"] = "255.255.0.0"

    def perform(self, **fields):
        replies = self.launch(MCP + [ENABLE], call("preview_router_setting", dict(self.change, **fields)),
                              approval(), approval())
        self.assertTrue(replies[2]["isError"])
        for hidden in ("198.51.100.", "192.0.2.", "10.2.3.", "private-label"):
            self.assertNotIn(hidden, str(replies))
        return replies[:2]

    def test_approved(self):
        first, last = self.perform()
        self.assertEqual(json.loads(first["content"][0]["text"])["after_proposed"]["prefix_length"], 16)
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(self.writes, [("PUT", LAN, dict(ipv4=self.after[LAN]["ipv4"], ipv6=None))])
        for path in (self.wan, "/network/wan", self.routes):
            self.assertEqual(self.calls.count(("GET", path)), 3)

    def test_cli(self):
        args = ["apply-setting", dhcp.EXPAND, *ROUTER, "--lan-prefix", "8"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        for flags in ([ENABLE], ["--confirm"], [ENABLE, "--confirm", "--http"]):
            self.launch(args + flags)
        self.assertFalse(self.writes)
        self.after[LAN]["ipv4"]["subnet"] = "255.0.0.0"
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["changes_applied"])
        self.assertEqual(len(self.writes), 1)

    def test_expand_ambiguous_reply_with_matching_readback(self):
        original = self.transport

        def reject(req, timeout):
            response = original(req, timeout)
            if req.get_method() == "PUT":
                return io.BytesIO(b'{"success":true,"errors":[]}')
            return response

        self.transport = reject
        result = json.loads(self.perform()[1]["content"][0]["text"])
        self.assertTrue(result["settings_match"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)

    def test_expand_pool_mcp_one_write(self):
        self.after[LAN]["ipv4"]["dhcp"].update(startIP="10.2.3.10", endIP="10.2.4.200")
        first, last = self.perform(kind=dhcp.EXPAND_POOL, pool_start="10.2.3.10", pool_end="10.2.4.200")
        self.assertNotIn("10.2.4.", str((first, last)))
        proposed = json.loads(first["content"][0]["text"])["after_proposed"]
        self.assertEqual((proposed["prefix_length"], proposed["address_count"]), (16, 447))
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(self.writes, [("PUT", LAN, dict(ipv4=self.after[LAN]["ipv4"], ipv6=None))])
        for path in (self.wan, self.routes, R, F, UPNP, DEVICES):
            self.assertEqual(self.calls.count(("GET", path)), 3)

    def test_expand_pool_cli_gates_and_unexpected_readback(self):
        args = ["apply-setting", dhcp.EXPAND_POOL, *ROUTER, "--lan-prefix", "16",
                "--pool-start", "10.2.3.10", "--pool-end", "10.2.4.200"]
        for flags in ([], [ENABLE], ["--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        self.assertNotEqual(self.launch(args + [ENABLE, "--confirm", "--http"])[0], 0)
        self.assertFalse(self.writes)
        code, report = self.launch(args + [ENABLE, "--confirm"])
        self.assertNotEqual(code, 0)
        self.assertEqual(report["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)

    def test_expand_pool_reject_shift_unchanged_and_overlap(self):
        for start, end in (("10.2.3.10", "10.2.3.200"), ("10.2.3.11", "10.2.4.200"),
                           ("10.2.3.1", "10.2.4.200"), ("10.2.3.10", "10.3.4.200")):
            self.assertTrue(self.perform(kind=dhcp.EXPAND_POOL, pool_start=start, pool_end=end)[0]["isError"])
        for path in (DEVICES, R, F, UPNP):
            old = self.data[path]
            rows = [dict(ipAddress="10.2.3.210", connected=False)]
            self.data[path] = {"rules": rows} if path in (R, F) else rows
            self.assertTrue(self.perform(kind=dhcp.EXPAND_POOL, pool_start="10.2.3.10",
                                         pool_end="10.2.4.200")[0]["isError"])
            self.data[path] = old
        self.assertFalse(self.writes)

    def test_expand_pool_reject_ambiguous_responses(self):
        for path in (LAN, "/network/wan", self.wan, self.routes, R, F, DEVICES):
            old = self.data[path]
            self.data[path] = ([dict(ipAddress="10.2.3.11", failure=True)] if path == DEVICES
                               else dict(old, errorCode=1))
            self.assertTrue(self.perform(kind=dhcp.EXPAND_POOL, pool_start="10.2.3.10",
                                         pool_end="10.2.4.200")[0]["isError"])
            self.data[path] = old
        self.assertFalse(self.writes)

    def test_expand_pool_route_drift(self):
        self.stale[self.routes] = {"list": [{"id": 1}]}
        first, last = self.perform(kind=dhcp.EXPAND_POOL, pool_start="10.2.3.10", pool_end="10.2.4.200")
        self.assertIn("preview_only", str(first))
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_restricted_prefixes(self):
        for value in (True, "16", 24, 16.0, 12):
            self.assertTrue(self.perform(lan_prefix=value)[0]["isError"])
        self.data[LAN] = table()
        self.assertTrue(self.perform()[0]["isError"])
        self.data[LAN] = table(startIP="172.16.1.2", endIP="172.16.1.200")
        self.data[LAN]["ipv4"]["ipAddress"] = "172.16.1.1"
        self.assertTrue(self.perform(lan_prefix=8)[0]["isError"])
        self.assertFalse(self.writes)
        self.after[LAN] = deepcopy(self.data[LAN])
        self.after[LAN]["ipv4"]["subnet"] = "255.255.0.0"
        self.assertIn("applied_readback_verified", str(self.perform()[1]))

    def test_stale_host_outside_original_subnet(self):
        self.data[DEVICES] = [dict(ipAddress="10.2.9.17", connected=False)]
        self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_ambiguous_wan_and_routes(self):
        for path, value in [(self.routes, {"list": [{"id": 1}]}), (self.routes, {"rules": []}),
                            (self.routes, {"list": [], "error": "hidden"}),
                            ("/network/wan", {"interfaces": self.data["/network/wan"]["interfaces"] * 2}),
                            (self.wan, dict(self.data[self.wan], connectionType="dynamic"))]:
            old = self.data[path]
            self.data[path] = value
            self.assertTrue(self.perform()[0]["isError"])
            self.data[path] = old
        self.assertFalse(self.writes)

    def test_overlap(self):
        original = self.data[self.wan]["ipv4"]
        for fields in (dict(address="10.2.8.2", gateway="10.2.8.1"), dict(dnsServer1="10.2.8.2"),
                       dict(dnsServer2="10.2.9.4"), dict(dnsAuto=True), dict(subnet=None)):
            self.data[self.wan]["ipv4"] = dict(original, **fields)
            self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_drift(self):
        self.stale[self.routes] = {"list": [{"id": 1}]}
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)
        self.stale.clear()
        self.after[self.routes] = {"list": [{"id": 1}]}
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)

    def test_timeout(self):
        self.fail_write = True
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.calls.count(("GET", LAN)), 3)


    def prepare_migration(self):
        self.data["/gateway/about"]["serialNo"] = "private-label"
        self.change = dict(kind=dhcp.MIGRATE, router_ipv4="172.20.3.1", lan_prefix=16,
                           pool_start="172.20.3.10", pool_end="172.20.3.110")
        self.data[DEVICES] = [dict(ipAddress="10.2.3.15", connected=True)]
        self.after[LAN]["ipv4"].update(ipAddress="172.20.3.1")
        self.after[LAN]["ipv4"]["dhcp"].update(startIP="172.20.3.10", endIP="172.20.3.110")

    def migrate(self, **extra):
        first, last, replay = self.launch(MCP + [ENABLE, "--enable-device-action", dhcp.MIGRATE],
            call("preview_router_setting", dict(self.change, **extra)), approval(), approval())
        self.assertTrue(replay["isError"])
        for hidden in ("198.51.100.", "192.0.2.", "10.2.3.", "172.20.", "private-label"):
            self.assertNotIn(hidden, str((first, last, replay)))
        return first, last

    def test_migration_mcp(self):
        self.prepare_migration()
        first, last = self.migrate()
        plan = json.loads(first["content"][0]["text"])
        self.assertEqual(plan["expires_in_seconds"], 30)
        self.assertTrue(plan["after_proposed"]["subnet_changed"])
        self.assertEqual(plan["after_proposed"]["address_count"], 101)
        result = json.loads(last["content"][0]["text"])
        self.assertEqual(result["status"], "applied_readback_verified")
        self.assertFalse(result["new_address_verified"])
        self.assertFalse(result["restart_requested"])
        self.assertEqual(self.writes, [("PUT", LAN, dict(ipv4=self.after[LAN]["ipv4"], ipv6=None))])
        for path in (LAN, DEVICES, self.wan, self.routes, R, F, UPNP):
            self.assertEqual(self.calls.count(("GET", path)), 3)

    def test_migration_cli(self):
        self.prepare_migration()
        args = ["apply-setting", dhcp.MIGRATE, *ROUTER, "--router-ipv4", "172.20.3.1",
                "--lan-prefix", "16", "--pool-start", "172.20.3.10", "--pool-end", "172.20.3.110"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        flags = [ENABLE, "--confirm", "--enable-device-action"]
        self.launch(args + flags + [dhcp.ADDRESS])
        self.launch(args + flags + [dhcp.MIGRATE, "--http"])
        self.assertFalse(self.writes)
        self.assertEqual(self.launch(args + flags + [dhcp.MIGRATE])[0], 0)
        self.assertEqual(len(self.writes), 1)

    def assert_blocked(self, first, last):
        result = json.loads(first["content"][0]["text"])
        self.assertEqual(result["status"], "review")
        self.assertFalse(result["can_apply"] or result["write_attempted"])
        self.assertNotIn("preview_id", result)
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)
        return result["impact"]

    def dynamic_wan(self):
        self.data["/network/wan"]["interfaces"][0]["connectionType"] = "dynamic"
        self.data[self.wan].update(connectionType="dynamic",
                                   ipv4=dict(active=True, dnsAuto=True, address="private-label"))

    def test_dynamic_expansion_review(self):
        self.dynamic_wan()
        for extra in ({}, dict(kind=dhcp.EXPAND_POOL, pool_start="10.2.3.10", pool_end="10.2.4.200")):
            impact = self.assert_blocked(*self.perform(**extra))
            self.assertEqual(impact["blocked_by"], ["dynamic_wan_lease_unverified"])
        self.data[self.wan]["ipv4"]["error"] = "private-label"
        self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_migration_aggregates_blockers(self):
        self.prepare_migration()
        self.dynamic_wan()
        row = dict(ipAddress="10.2.3.240", name="private-label")
        self.data[DEVICES].append(row)
        self.data.update({R: {"rules": [row]}, F: {"rules": [row, row]}, UPNP: [row]})
        impact = self.assert_blocked(*self.migrate())
        self.assertEqual(impact["row_counts"], dict(devices_list=2, outside_current_pool=1,
                         reservedip_list=1, portforwarding_list=2, upnp_portmapping_get=1))
        self.assertCountEqual(impact["blocked_by"], ["dynamic_wan_lease_unverified", "reservedip_list",
                              "devices_outside_current_pool", "portforwarding_list", "upnp_portmapping_get"])
        self.data[UPNP] = [{"error": "private-label"}]
        self.assertTrue(self.migrate()[0]["isError"])
        self.assertFalse(self.writes)

    def test_migration_cli_review(self):
        self.prepare_migration()
        self.data[F] = {"rules": [dict(ipAddress="10.2.3.20")]}
        args = ["apply-setting", dhcp.MIGRATE, *ROUTER, "--router-ipv4", "172.20.3.1",
                "--lan-prefix", "16", "--pool-start", "172.20.3.10", "--pool-end", "172.20.3.110"]
        for flags, expected in (([], 0), ([ENABLE, "--confirm", "--enable-device-action", dhcp.MIGRATE], 1)):
            code, plan = self.launch(args + flags)
            self.assertEqual(code, expected)
            self.assertEqual(plan["impact"]["blocked_by"], ["portforwarding_list"])
            self.assertNotIn("172.20.", str(plan))
            self.assertNotIn("10.2.", str(plan))
        self.assertFalse(self.writes)

    def test_new_blocker_invalidates_migration_approval(self):
        self.prepare_migration()
        self.stale[R] = {"rules": [dict(ipAddress="10.2.3.20")]}
        first, last = self.migrate()
        self.assertIn("preview_id", str(first))
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_migration_rejects_conflicts(self):
        self.prepare_migration()
        for extra in (dict(lan_prefix=8), dict(lan_prefix=True), dict(pool_end="172.20.3.32"),
                      dict(pool_start="10.2.3.10"), dict(router_ipv4="172.20.3.15"),
                      dict(router_ipv4="10.2.3.2", pool_start="10.2.3.10", pool_end="10.2.3.110")):
            self.assertTrue(self.migrate(**extra)[0]["isError"])
        for path, value in ((R, {"rules": [{"ipAddress": "10.2.3.20"}]}),
                            (F, {"rules": [{"ipAddress": "10.2.3.20"}]}),
                            (UPNP, [{"ipAddress": "10.2.3.20"}]), (DEVICES, [{"ipAddress": "10.2.3.240"}]),
                            (self.wan, dict(self.data[self.wan], connectionType="dynamic"))):
            previous = self.data[path]
            self.data[path] = value
            first, last = self.migrate()
            if path == self.wan:
                self.assertTrue(first["isError"])
            else:
                self.assert_blocked(first, last)
            self.data[path] = previous
        self.data[self.wan]["ipv4"]["dnsServer1"] = "172.20.1.2"
        self.assertTrue(self.migrate()[0]["isError"])
        self.assertFalse(self.writes)

    def test_migration_drift_and_partial_readback(self):
        self.prepare_migration()
        self.stale[DEVICES] = []
        self.assertTrue(self.migrate()[1]["isError"])
        self.assertFalse(self.writes)
        self.stale.clear()
        self.after[LAN]["ipv4"]["dhcp"]["endIP"] = "172.20.3.120"
        self.assertIn("write_outcome_uncertain", str(self.migrate()[1]))
        self.assertEqual(len(self.writes), 1)


class RouterAddressTests(MockRouterCase):
    change = dict(kind=dhcp.ADDRESS, router_ipv4="10.2.3.2")
    flag = "--enable-device-action"

    def setUp(self):
        super().setUp()
        self.data["/gateway/about"]["serialNo"] = "private-label"
        state = table(startIP="10.2.3.10", endIP="10.2.3.200")
        state["ipv4"].update(ipAddress="10.2.3.1")
        self.data.update({LAN: state, "/network/qmode": {"operation": "router"},
                          DEVICES: [dict(ipAddress="10.2.3.17", connected=True)],
                          R: {"rules": [dict(ipAddress="10.2.3.17")]}})
        self.after[LAN] = deepcopy(state)
        self.after[LAN]["ipv4"]["ipAddress"] = self.change["router_ipv4"]

    def perform(self, **extra):
        first, last, replay = self.launch(MCP + [ENABLE, self.flag, dhcp.ADDRESS],
            call("preview_router_setting", dict(self.change, **extra)), approval(), approval())
        self.assertTrue(replay["isError"])
        self.assertNotIn("10.2.3.", str((first, last, replay)))
        return first, last

    def test_mcp_address_only(self):
        first, last = self.perform()
        preview = json.loads(first["content"][0]["text"])
        self.assertEqual(preview["expires_in_seconds"], 30)
        self.assertEqual(preview["before"]["router_offset"], 1)
        self.assertEqual(preview["after_proposed"]["router_offset"], 2)
        result = json.loads(last["content"][0]["text"])
        self.assertEqual(result["status"], "applied_readback_verified")
        self.assertFalse(result["restart_requested"])
        self.assertFalse(result["new_address_verified"])
        self.assertEqual(self.writes, [("PUT", LAN, dict(ipv4=self.after[LAN]["ipv4"], ipv6=None))])
        for path in (R, DEVICES, F, UPNP, LAN):
            self.assertEqual(self.calls.count(("GET", path)), 3)

    def test_cli_gates(self):
        args = ["apply-setting", dhcp.ADDRESS, *ROUTER, "--router-ipv4", self.change["router_ipv4"]]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        for flags in ([ENABLE, "--confirm"], [ENABLE, self.flag, dhcp.ADDRESS],
                      [ENABLE, self.flag, dhcp.ADDRESS, "--http", "--confirm"]):
            self.launch(args + flags)
        self.assertFalse(self.writes)
        self.assertEqual(self.launch(args + [ENABLE, self.flag, dhcp.ADDRESS, "--confirm"])[0], 0)
        self.assertEqual(len(self.writes), 1)

    def test_reject_invalid_and_conflicting(self):
        for target in (None, 2, "10.2.3.1", "10.2.3.0", "10.2.3.255", "10.2.3.10", "10.2.4.2"):
            self.assertTrue(self.perform(router_ipv4=target)[0]["isError"])
        self.assertTrue(self.perform(lan_prefix=16)[0]["isError"])
        for path in (R, DEVICES, F, UPNP):
            original = self.data[path]
            rows = [dict(ipAddress="10.2.3.2", connected=False)]
            self.data[path] = {"rules": rows} if path in (R, F) else rows
            self.assertTrue(self.perform()[0]["isError"])
            self.data[path] = original
        self.assertFalse(self.writes)

    def test_stale_device_list(self):
        self.stale[DEVICES] = []
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_new_device_at_old_address(self):
        self.after["/gateway/about"] = dict(self.data["/gateway/about"], serialNo="other")
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(self.calls.count(("GET", LAN)), 2)
        self.assertEqual(len(self.writes), 1)

    def test_lost_response(self):
        self.fail_write = True
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(self.calls.count(("GET", LAN)), 3)
        self.assertEqual(len(self.writes), 1)
