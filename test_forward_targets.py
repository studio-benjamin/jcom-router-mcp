import json

from test_existing_change import (MockRouterCase, MCP, ROUTER, ENABLE, DEV, RESERVATION,
                                  F, R, DELETE_F, FORWARD, preview, approval)
from test_port_trigger import PATH, ROW, UPNP

DEVICES = "/gateway/devices"
NEW = "192.168.1.21"
DEVICE = dict(DEV, ipAddress=NEW, id=10, macAddress="02:00:00:00:00:02")
RESERVED = dict(RESERVATION, ipAddress=NEW, deviceId=10, macAddress=DEVICE["macAddress"], id=8)
CHANGE = dict(DELETE_F, kind="retarget_forward", new_lan_ipv4=NEW)
RANGE = dict(start=50000, end=50010)
GROUP = dict(FORWARD, externalPort=RANGE, localPort=RANGE)
DELETE = dict(DELETE_F, external_port_end=50010)


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[F]["rules"] = [FORWARD]
        self.data[R]["rules"] = [RESERVATION, RESERVED]
        self.data[DEVICES] = [DEV, DEVICE]
        self.updated = dict(FORWARD, ipAddress=NEW)
        self.after[F] = dict(self.data[F], rules=[self.updated])

    def test_retarget_only_ip(self):
        self.verify(CHANGE, "PUT", F + "/4", self.updated, F, self.after[F])
        self.assertEqual(self.calls.count(("GET", PATH)), 3)
        self.check_cli(CHANGE)

    def test_retarget_checks_new_client_after_write(self):
        self.after[DEVICES] = [DEV, dict(DEVICE, connected=False)]
        result = json.loads(self.apply(CHANGE)["content"][0]["text"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertIsNone(result["changes_applied"])
        self.assertFalse(result["settings_match"])
        self.assertNotIn(DEVICE["macAddress"], str(result))
        self.assertEqual(self.writes, [("PUT", F + "/4", self.updated)])

    def test_retarget_changed_reservation_metadata_before_write(self):
        self.stale[R] = dict(self.data[R], maxRules=999)
        self.assertTrue(self.apply(CHANGE)["isError"])
        self.assertFalse(self.writes)

    def test_retarget_reassigned_client_and_reservation_after_write(self):
        self.after[DEVICES] = [DEV, dict(DEVICE, id=11)]
        self.after[R] = dict(self.data[R], rules=[RESERVATION, dict(RESERVED, deviceId=11)])
        result = json.loads(self.apply(CHANGE)["content"][0]["text"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertIsNone(result["changes_applied"])
        self.assertEqual(len(self.writes), 1)

    def test_refuse_stale_device_even_with_matching_reservation(self):
        self.stale[DEVICES] = [DEV, dict(DEVICE, id=11)]
        self.stale[R] = dict(self.data[R], rules=[RESERVATION, dict(RESERVED, deviceId=11)])
        self.assertTrue(self.apply(CHANGE)["isError"])
        self.assertFalse(self.writes)

    def test_reject_conflicts_and_missing_reservation(self):
        for path, value in [(PATH, dict(rules=[ROW])), (UPNP, [dict(externalPort=50000, protocol="UDP")]),
                            (R, dict(self.data[R], rules=[RESERVATION])), (DEVICES, [DEV])]:
            old, self.data[path] = self.data[path], value
            first, last = self.launch(MCP + [ENABLE], preview(CHANGE), approval())
            self.assertEqual(json.loads(first["content"][0]["text"])["status"], "review")
            self.assertTrue(last["isError"])
            self.data[path] = old
        self.assertFalse(self.writes)

    def test_timeout_even_if_matching(self):
        self.fail_write = True
        result = json.loads(self.apply(CHANGE)["content"][0]["text"])
        self.assertTrue(result["settings_match"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)

    def test_range_cli(self):
        self.data[F]["rules"] = [GROUP]
        args = ["apply-rule", "delete_forward", *ROUTER, "--target", FORWARD["ipAddress"],
                "--external-port", "50000", "--external-port-end", "50010", "--protocol", "UDP"]
        plan = self.launch(args)[1]
        self.assertEqual(plan["before"]["internal_port_end"], 50010)
        self.assertFalse(self.writes)
        self.after[F] = dict(self.data[F], rules=[])
        self.assertEqual(self.launch(args + [ENABLE, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("POST", F + "/4", {})])

    def test_range_requires_exact_match(self):
        self.data[F]["rules"] = [GROUP]
        for change in (DELETE_F, dict(DELETE, external_port_end=50009), dict(DELETE, external_port_end=True),
                       dict(DELETE, external_port_end=49999), dict(CHANGE, external_port_end=50009)):
            _, last = self.launch(MCP + [ENABLE], preview(change), approval())
            self.assertTrue(last["isError"])
        self.assertFalse(self.writes)
