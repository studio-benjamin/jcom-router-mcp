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

    def test_mcp_new_address(self):
        result = json.loads(self.submit()["content"][0]["text"])
        self.assertEqual(result["status"], "applied_readback_verified")
        self.assertEqual(result["lan_ipv4"], IP)
        self.assertEqual(result["after_proposed"], dict(reserve_current_ip=False, reserved_ipv4=NEW))
        self.assertEqual(self.writes, [("POST", R, {"rule": BODY})])
        self.assertEqual(self.calls.count(("GET", R)), 2)
        self.assertEqual(self.calls.count(("GET", DMZ)), 1)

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
