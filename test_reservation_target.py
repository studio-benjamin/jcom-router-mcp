"""Exercise DHCP reservation requests via mocked CLI and MCP transports."""
import json

from test_existing_change import (MockRouterCase, DEV, RESERVATION, F, FORWARD, IP, MCP, R,
                                  ROUTER, call)

OPT = "--enable-experimental-creation"
NEW = "192.168.1.42"
CHANGE = dict(kind="reserve_ip", lan_ipv4=IP, reserved_ipv4=NEW)
DMZ = "/service/dmz"
DEVICES = "/gateway/devices"
UPNP = "/service/upnp/portmapping"
BODY = dict(macAddress=DEV["macAddress"], deviceId=DEV["id"], deviceName=DEV["name"], ipAddress=NEW)


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[R]["rules"] = []
        self.data[DMZ] = dict(active=False)
        self.after[R] = dict(self.data[R], rules=[dict(BODY, id=7)])

    def submit(self, **options):
        return self.launch(MCP + [OPT], call("apply_router_creation", dict(CHANGE, confirm=True) | options))[0]

    def current(self, **options):
        change = dict(kind="reserve_ip", lan_ipv4=IP, confirm=True, **options)
        reply, = self.launch(MCP + [OPT], call("apply_router_creation", change))
        self.assertNotIn(DEV["macAddress"], str(reply))
        self.assertNotIn(DEV["name"], str(reply))
        return json.loads(reply["content"][0]["text"])

    def test_implicit_and_explicit_current_ip_require_valid_pool(self):
        lan = self.data["/network/lan"]["ipv4"]
        for fields in (dict(startIP=NEW), dict(endIP=None), dict(errorCode=1), dict(active=False)):
            self.data["/network/lan"] = dict(ipv4=dict(lan, dhcp=dict(lan["dhcp"], **fields)))
            for extra in ({}, {"reserved_ipv4": IP}):
                result = self.current(**extra)
                self.assertEqual(result["status"], "review")
                self.assertFalse(result["write_attempted"])
            for tool in ("preview_router_change", "prepare_router_change"):
                reply, = self.launch(MCP, call(tool, dict(kind="reserve_ip", lan_ipv4=IP)))
                self.assertEqual(json.loads(reply["content"][0]["text"])["status"], "review")
        self.assertFalse(self.writes)

    def test_cli_current_ip_outside_pool(self):
        lan = self.data["/network/lan"]["ipv4"]
        self.data["/network/lan"] = dict(ipv4=dict(lan, dhcp=dict(lan["dhcp"], startIP=NEW)))
        _, result = self.launch(["apply", "reserve_ip", *ROUTER, "--target", IP, OPT, "--confirm"])
        self.assertEqual(result["status"], "review")
        self.assertFalse(self.writes)

    def test_current_ip_ambiguous_or_invalid_identity(self):
        other = dict(DEV, id=11, connected=False, ipAddress=NEW, macAddress="02:00:00:00:00:02")
        for field in ("id", "macAddress", "ipAddress"):
            self.data[DEVICES] = [DEV, dict(other, **{field: DEV[field]})]
            self.assertEqual(self.current()["status"], "review")
        for fields in (dict(id=-1), dict(macAddress="00:00:00:00:00:00"),
                       dict(macAddress="01:00:00:00:00:01"), dict(failure=True)):
            self.data[DEVICES] = [dict(DEV, **fields)]
            self.assertEqual(self.current()["status"], "review")
        self.data[DEVICES] = [DEV]
        self.data[R]["rules"] = [dict(RESERVATION, ipAddress=NEW, macAddress=other["macAddress"])]
        self.assertEqual(self.current()["status"], "review")
        self.assertFalse(self.writes)

    def test_inactive_or_failed_new_row_is_not_verified(self):
        for extra in (dict(active=False), dict(active=1), dict(errorCode=1), dict(success=False)):
            self.after[R]["rules"] = [dict(BODY, ipAddress=IP, id=7, **extra)]
            self.writes.clear()
            self.assertEqual(self.current()["status"], "write_outcome_uncertain")
            self.assertEqual(len(self.writes), 1)

    def test_mcp_new_address(self):
        result = json.loads(self.submit()["content"][0]["text"])
        self.assertEqual(result["status"], "applied_readback_verified")
        self.assertEqual(result["lan_ipv4"], IP)
        self.assertEqual(result["after_proposed"], dict(reserve_current_ip=False, reserved_ipv4=NEW))
        self.assertEqual(self.writes, [("POST", R, {"rule": BODY})])
        self.assertEqual(self.calls.count(("GET", R)), 2)
        self.assertEqual(self.calls.count(("GET", DMZ)), 2)
        self.assertEqual(result["reservation_client_state"], "at_previous_ip")

    def test_new_address_in_use_by_same_device(self):
        self.after[DEVICES] = [dict(DEV, ipAddress=NEW)]
        result = json.loads(self.submit()["content"][0]["text"])
        self.assertEqual(result["reservation_client_state"], "at_reserved_ip")
        self.assertTrue(result["changes_applied"])
        self.assertEqual(len(self.writes), 1)

    def test_ambiguous_client_or_changed_dependencies_after_post(self):
        other = dict(DEV, ipAddress=NEW, id=55, macAddress="02:00:00:00:00:55")
        for path, value in ((DEVICES, [DEV, other]), (DEVICES, [dict(DEV, connected=False)]),
                            (DEVICES, [dict(DEV, id=55)]), (DEVICES, [dict(DEV, errorCode=1)]),
                            (DEVICES, None), (DMZ, dict(active=True, destination=NEW)),
                            (F, dict(self.data[F], rules=[FORWARD])), (UPNP, [dict(ipAddress=NEW)]),
                            ("/network/lan", dict(ipv4={}))):
            with self.subTest(path=path):
                self.writes.clear()
                self.after[path] = value
                result = json.loads(self.submit()["content"][0]["text"])
                self.assertEqual(result["status"], "write_outcome_uncertain")
                self.assertEqual(result["reservation_client_state"], "unconfirmed")
                self.assertTrue(result["settings_match"])
                self.assertIsNone(result["changes_applied"])
                self.assertEqual(len(self.writes), 1)
                del self.after[path]

    def test_cli_current_client_lost_after_post(self):
        self.after[R]["rules"] = [dict(BODY, ipAddress=IP, id=7)]
        self.after[DEVICES] = []
        code, result = self.launch(["apply", "reserve_ip", *ROUTER, "--target", IP, OPT, "--confirm"])
        self.assertNotEqual(code, 0)
        self.assertEqual(result["reservation_client_state"], "unconfirmed")
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.calls.count(("GET", DMZ)), 2)

    def test_current_ip_dependency_change_or_timeout_after_post(self):
        self.after[R]["rules"] = [dict(BODY, ipAddress=IP, id=7)]
        for path, value in ((DMZ, dict(active=True, destination=NEW)),
                            (F, dict(self.data[F], rules=[FORWARD])), (UPNP, [dict(ipAddress=NEW)])):
            for after in (value, None):
                for extra in ({}, {"reserved_ipv4": IP}):
                    with self.subTest(path=path, lost=after is None, explicit=bool(extra)):
                        self.writes.clear()
                        self.after[path] = after
                        result = self.current(**extra)
                        self.assertEqual(result["status"], "write_outcome_uncertain")
                        self.assertTrue(result["settings_match"])
                        self.assertIsNone(result["changes_applied"])
                        self.assertEqual(len(self.writes), 1)
                        del self.after[path]

    def test_cli_opt_in(self):
        args = ["apply", "reserve_ip", *ROUTER, "--target", IP, "--reserved-ipv4", NEW]
        for flags in ([], [OPT], ["--confirm"]):
            result = self.launch(args + flags)[1]
            self.assertEqual(result["request_body_preview"]["rule"]["ipAddress"], NEW)
        self.assertFalse(self.writes)
        self.assertEqual(self.launch(args + [OPT, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("POST", R, {"rule": BODY})])

    def test_preview_address_only(self):
        for tool in ("preview_router_change", "prepare_router_change"):
            reply = self.launch(MCP, call(tool, CHANGE))[0]
            result = json.loads(reply["content"][0]["text"])
            self.assertEqual(result["after_proposed"]["reserved_ipv4"], NEW)
        self.assertFalse(self.writes)

    def test_reject_occupied_and_dependent(self):
        for ip in (NEW, IP):
            for path, value in (
                (DMZ, dict(active=True, destination=ip)),
                (R, dict(self.data[R], rules=[dict(RESERVATION, ipAddress=ip)])),
                (F, dict(self.data[F], rules=[dict(FORWARD, ipAddress=ip)])),
                (UPNP, [dict(ipAddress=ip)]),
                (DEVICES, [DEV, dict(DEV, id=10, connected=False, ipAddress=ip, macAddress="02:00:00:00:00:02")]),
            ):
                with self.subTest(path=path, ip=ip):
                    old, self.data[path] = self.data[path], value
                    self.assertIn("review", str(self.submit()))
                    self.data[path] = old
        self.assertFalse(self.writes)

    def test_dependency_errors_block_both_clients_before_post(self):
        other = "192.168.1.80"
        args = ["apply", "reserve_ip", *ROUTER, "--target", IP, "--reserved-ipv4", NEW, OPT, "--confirm"]
        for marker in (dict(failure=True), dict(errorCode=1), dict(errors=[]), dict(success=False)):
            for path, data in ((DMZ, dict(active=False, **marker)),
                               (F, dict(self.data[F], rules=[dict(FORWARD, ipAddress=other, **marker)])),
                               (UPNP, [dict(ipAddress=other, **marker)])):
                with self.subTest(path=path, marker=marker):
                    old, self.data[path] = self.data[path], data
                    try:
                        _, cli = self.launch(args)
                        mcp = json.loads(self.submit()["content"][0]["text"])
                        _, current_cli = self.launch(["apply", "reserve_ip", *ROUTER, "--target", IP, OPT, "--confirm"])
                        for result in (cli, mcp, current_cli, self.current()):
                            self.assertEqual(result["status"], "review")
                            self.assertFalse(result["write_attempted"])
                            self.assertIsNone(result["request_body_preview"])
                    finally:
                        self.data[path] = old
        self.assertFalse(self.writes)

    def test_reject_unverified_target(self):
        for target in ("192.168.1.1", "192.168.1.255", "192.168.2.20"):
            self.assertIn("review", str(self.submit(reserved_ipv4=target)))
        for options in (dict(reserved_ipv4=True), dict(external_port=1), dict(confirm=False)):
            self.assertTrue(self.submit(**options)["isError"])
        self.data[DMZ] = {"active": True}
        self.assertIn("review", str(self.submit()))
        self.data[DMZ] = {"active": False}
        self.data["/network/lan"] = dict(ipv4=dict(self.data["/network/lan"]["ipv4"], dhcp=dict(active=False)))
        self.assertIn("review", str(self.submit()))
        self.assertFalse(self.writes)

    def test_unexpected_readback_no_retry(self):
        self.after[R]["rules"] = [RESERVATION]
        self.assertIn("write_outcome_uncertain", str(self.submit()))
        self.assertEqual(len(self.writes), 1)

    def test_no_ambiguous_client_or_malformed_dependency(self):
        for entry in (dict(DEV, ipAddress="192.168.1.45", id=11),
                      dict(DEV, ipAddress="192.168.1.45", macAddress="02:00:00:00:00:05"),
                      dict(connected=False, id=12)):
            self.data[DEVICES] = [DEV, entry]
            self.assertIn("review", str(self.submit()))
        self.data[DEVICES] = [DEV]
        self.data[UPNP] = [dict(externalPort=50123)]
        self.assertIn("review", str(self.submit()))
        self.assertFalse(self.writes)
