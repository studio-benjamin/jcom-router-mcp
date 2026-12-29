"""Per-rule switch requests at the mocked HTTP boundary."""
import json

from jcom_router import RULE_PREVIEW
from test_existing_change import (MockRouterCase, MCP, ROUTER, ENABLE, F, R, FORWARD, IP,
                                  DELETE_F, RESERVATION, preview, approval)
from test_forward_targets import GROUP
from test_port_trigger import PATH, ROW, UPNP

ON = dict(DELETE_F, kind="enable_forward")
OFF = dict(DELETE_F, kind="disable_forward")


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[F]["rules"] = [dict(FORWARD, active=False)]

    def test_cli_enable_single(self):
        args = ["apply-rule", "enable_forward", *ROUTER, "--target", IP,
                "--external-port", "50000", "--protocol", "UDP"]
        for flags in ([], [ENABLE], ["--confirm"]):
            code, result = self.launch(args + flags)
            self.assertEqual((code, result["status"]), (0, "preview_only"))
            self.assertFalse(result["before"]["active"])
            self.assertTrue(result["after_proposed"]["active"])
            self.assertFalse(self.writes)
        self.after[F] = dict(self.data[F], rules=[FORWARD])
        code, result = self.launch(args + [ENABLE, "--confirm"])
        self.assertEqual((code, result["status"]), (0, "applied_readback_verified"))
        self.assertEqual(self.writes, [("PUT", F + "/4", dict(active=True, serviceType="example",
            protocol="udp", ipAddress=IP, externalPort=dict(start="50000", end="50000"),
            localPort=dict(start="50001", end="50001")))])
        self.assertEqual(self.calls[-7:-1], [("GET", path) for path in (
                F, R, "/gateway/devices", "/network/lan", "/service/upnp/portmapping", "/service/portTriggering")])

    def test_unrelated_trigger_change_invalidates_approval(self):
        self.stale[PATH] = {"rules": [], "active": True}
        self.assertTrue(self.apply(ON)["isError"])
        self.assertFalse(self.writes)

    def test_upnp_drift_after_enable_does_not_retry(self):
        self.after[F] = dict(self.data[F], rules=[FORWARD])
        self.after[UPNP] = [{"externalPort": 50000, "protocol": "UDP"}]
        result = json.loads(self.apply(ON)["content"][0]["text"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertFalse(result["settings_match"])
        self.assertIsNone(result["changes_applied"])
        self.assertEqual(len(self.writes), 1)

    def test_enable_readback_lost_reservation(self):
        self.after[F] = dict(self.data[F], rules=[FORWARD])
        self.after[R] = None
        result = json.loads(self.apply(ON)["content"][0]["text"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertIsNone(result["changes_applied"])
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.calls[-3:-1], [("GET", F), ("GET", R)])

    def test_mcp_disable_range_without_reservation(self):
        self.data[F]["rules"] = [GROUP]
        self.data[R]["rules"] = []
        ports = dict(start="50000", end="50010")
        body = dict(active=False, serviceType=GROUP["serviceType"], ipAddress=IP,
                    protocol="udp", localPort=ports, externalPort=ports)
        self.verify(dict(OFF, external_port_end=50010), "PUT", F + "/4", body,
                    F, dict(self.data[F], rules=[dict(GROUP, active=False)]))
        self.check_cli(dict(OFF, external_port_end=50010))

    def test_conflicts_or_inactive_reservation(self):
        for path, value in (("/network/lan", dict(self.data["/network/lan"], success=False)),
                            (R, dict(self.data[R], rules=[])),
                            (R, dict(self.data[R], rules=[dict(RESERVATION, active=False)])),
                            (PATH, {"rules": [ROW]}), (UPNP, [{"externalPort": 50000, "protocol": "UDP"}]),
                            (F, dict(self.data[F], active=False)),
                            (F, dict(self.data[F], rules=self.data[F]["rules"] + [dict(FORWARD, id=5)]))):
            previous = self.data[path]
            self.data[path] = value
            first, last = self.launch(MCP + [ENABLE], preview(ON), approval())
            self.assertIn("review", str(first))
            self.assertTrue(last["isError"])
            self.data[path] = previous
        self.assertFalse(self.writes)

    def test_new_duplicate_device_id_cancels_enable(self):
        path = "/gateway/devices"
        device, = self.data[path]
        self.stale[path] = [device, dict(device, connected=False, ipAddress="192.168.1.22",
                                         macAddress="02:00:00:00:00:09")]
        self.assertTrue(self.apply(ON)["isError"])
        self.assertFalse(self.writes)

    def test_range_enable_rechecks_trigger_before_send(self):
        self.data[F]["rules"] = [dict(GROUP, active=False)]
        self.stale[PATH] = {"rules": [ROW]}
        self.assertTrue(self.apply(dict(ON, external_port_end=50010))["isError"])
        self.assertFalse(self.writes)

    def test_noop_or_partial_selection(self):
        for change, expected in ((OFF, "already_configured"), (dict(ON, external_port_end=50001), "review")):
            first, last = self.launch(MCP + [ENABLE], preview(change), approval())
            self.assertIn(expected, str(first))
            self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_failed_response_even_if_table_matches(self):
        self.fail_write = True
        self.after[F] = dict(self.data[F], rules=[FORWARD])
        _, last, replay = self.launch(MCP + [ENABLE], preview(ON), approval(), approval())
        result = json.loads(last["content"][0]["text"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertTrue(result["settings_match"])
        self.assertTrue(replay["isError"])
        self.assertEqual(len(self.writes), 1)

    def test_https_and_write_access_required(self):
        args = ["apply-rule", "enable_forward", *ROUTER, "--target", IP,
                "--external-port", "50000", "--protocol", "UDP", ENABLE, "--confirm"]
        self.assertNotEqual(self.launch(args + ["--http"])[0], 0)
        self.data["/gateway/users/login"]["readOnly"] = True
        self.assertNotEqual(self.launch(args)[0], 0)
        self.assertFalse(self.writes)

    def test_schema(self):
        for change in (ON, OFF):
            variants = [set(case["required"]) for case in RULE_PREVIEW["inputSchema"]["oneOf"]
                        if case["properties"]["kind"]["const"] == change["kind"]]
            self.assertCountEqual(variants, [set(change), set(change) | {"external_port_end"}])
