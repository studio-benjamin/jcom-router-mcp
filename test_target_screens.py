import json
from unittest.mock import Mock

from inventory import read_screen
from test_existing_change import MockRouterCase, MCP, ROUTER, IP, RESERVATION, FORWARD, F, R, U, call

MAP = "/service/upnp/portmapping"
OTHER = "192.168.1.21"


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[F] = dict(active=True, rules=[FORWARD, dict(FORWARD, ipAddress=OTHER, externalPort=54321)])
        self.data[U] = dict(active=True)
        self.data[MAP] = [dict(active=True, protocol="tcp", ipAddress=IP, externalPort=12345,
                               internalPort=23456, description="private-label")]

    def target(self, screen):
        reply, = self.launch(MCP, call("read_router_screen", dict(screen=screen, lan_ipv4=IP)))
        for text in (IP, OTHER, "54321", "private-label"):
            self.assertNotIn(text, str(reply))
        self.assertFalse(self.writes)
        self.assertNotIn("isError", reply)
        return json.loads(reply["content"][0]["text"])

    def test_forward_cli(self):
        code, report = self.launch(["screen", "PORT_FORWARDING", *ROUTER, "--target", IP])
        self.assertEqual(code, 0)
        self.assertNotIn(IP, str(report))
        self.assertNotIn("54321", str(report))
        target = report["panels"]["target_summary"]
        self.assertEqual(target["matching_rows"], 1)
        self.assertEqual(target["port_rules"], [dict(source="static", enabled=True, protocol="UDP",
                         external_ports=[50000, 50000], internal_ports=[50001, 50001])])
        self.assertEqual(self.calls.count(("GET", F)), 1)
        self.assertFalse(self.writes)

    def test_upnp_disabled(self):
        self.data[U] = dict(active=False)
        target = self.target("UPNP")["panels"]["target_summary"]
        self.assertFalse(target["feature_active"])
        self.assertFalse(target["external_reachability_tested"])
        self.assertEqual(target["port_rules"], [dict(source="upnp", enabled=False, protocol="TCP",
                         external_ports=[12345, 12345], internal_ports=[23456, 23456])])
        self.assertEqual(self.calls.count(("GET", MAP)), 1)

    def test_reservation(self):
        target = self.target("RESERVED_IP")["panels"]["target_summary"]
        self.assertTrue(target["device_matches_reservation"])
        self.assertTrue(target["dhcp_active"])
        self.assertIsNone(target["reservation_active"])
        self.data[R] = dict(active=True, rules=[dict(RESERVATION, deviceId=42)])
        self.assertFalse(self.target("RESERVED_IP")["panels"]["target_summary"]["device_matches_reservation"])
        self.data[R]["rules"].append(RESERVATION)
        self.assertIsNone(self.target("RESERVED_IP")["panels"]["target_summary"]["device_matches_reservation"])

    def test_duplicate_identity_at_other_address(self):
        self.data[R] = dict(active=True, rules=[RESERVATION, dict(RESERVATION, ipAddress=OTHER)])
        report = self.target("RESERVED_IP")["panels"]["target_summary"]
        self.assertEqual(report["matching_rows"], 1)
        self.assertIsNone(report["device_matches_reservation"])

    def test_unknown_is_not_no_match(self):
        self.data[MAP] = []
        self.assertEqual(self.target("UPNP")["panels"]["target_summary"]["matching_rows"], 0)
        for data in (None, [None], [dict(ipAddress="private-label")], [dict(ipAddress=IP, success=False)]):
            self.data[MAP] = data
            report = self.target("UPNP")
            self.assertEqual(report["unavailable"], ["upnp_portmapping_get" if data is None else "target_summary"])
            self.assertEqual(report["panels"], {})

    def test_invalid_selector(self):
        for args in (dict(lan_ipv4="203.0.113.4"), dict(lan_ipv4=IP, interface_id=0)):
            result, = self.launch(MCP, call("read_router_screen", dict(screen="RESERVED_IP", **args)))
            self.assertTrue(result["isError"])
        self.assertFalse(self.calls)

    def test_firmware_guard_and_partial(self):
        request = Mock(side_effect=RuntimeError("private-label"))
        report = read_screen(request, "UPNP", firmware="other", lan_ipv4=IP)
        request.assert_not_called()
        self.assertEqual(report["unavailable"], ["target_summary"])
        report = read_screen(request, "UPNP", firmware="2.1.5", lan_ipv4=IP)
        self.assertEqual(report["unavailable"], ["upnp_get", "upnp_portmapping_get"])
        self.assertEqual(report["panels"], {})

    def test_reservation_location_from_either_address(self):
        path = "/gateway/devices"
        self.data[path] = [dict(self.data[path][0], ipAddress=OTHER)]
        old = self.target("RESERVED_IP")["panels"]["target_summary"]
        self.assertEqual(old["reserved_device_location"], "different_ip")
        self.assertIsNone(old["connected_device_reservation"])
        self.assertIsNone(old["device_matches_reservation"])
        code, report = self.launch(["screen", "RESERVED_IP", *ROUTER, "--target", OTHER])
        self.assertEqual(code, 0)
        for private in (IP, OTHER, self.data[path][0]["name"], RESERVATION["macAddress"]):
            self.assertNotIn(private, str(report))
        current = report["panels"]["target_summary"]
        self.assertEqual(current["matching_rows"], 0)
        self.assertEqual(current["connected_device_reservation"], "different_ip")
        self.assertIsNone(current["reserved_device_location"])
        for route in (R, path, "/network/lan"):
            self.assertEqual(self.calls.count(("GET", route)), 2)
        self.assertFalse(self.writes)

    def test_reservation_location_same_ip(self):
        report = self.target("RESERVED_IP")["panels"]["target_summary"]
        self.assertEqual(report["reserved_device_location"], "same_ip")
        self.assertEqual(report["connected_device_reservation"], "same_ip")

    def test_reservation_location_unknown(self):
        path = "/gateway/devices"
        client = dict(self.data[path][0], ipAddress=OTHER)
        for devices in ([dict(client, connected=False)], [dict(client, id=True)],
                        [dict(client, macAddress="02:00:00:00:00:09")],
                        [client, dict(client, id=23, ipAddress="192.168.1.45")],
                        [client, dict(client, id=33, macAddress="02:00:00:00:00:10")],
                        [dict(client, ipAddress="203.0.113.4")]):
            self.data[path] = devices
            report = self.target("RESERVED_IP")["panels"]["target_summary"]
            self.assertIsNone(report["reserved_device_location"])
        self.assertFalse(self.writes)

    def test_duplicate_reservation_id_or_mac_is_not_a_match(self):
        for extra in (dict(RESERVATION, deviceId=27, ipAddress=OTHER),
                      dict(RESERVATION, macAddress="02:00:00:00:00:07", ipAddress=OTHER)):
            self.data[R] = dict(active=True, rules=[RESERVATION, extra])
            report = self.target("RESERVED_IP")["panels"]["target_summary"]
            self.assertIsNone(report["connected_device_reservation"])
            self.assertIsNone(report["reserved_device_location"])
            self.assertIsNone(report["device_matches_reservation"])

    def test_dhcp_error_is_not_enabled(self):
        self.data["/network/lan"] = {"ipv4": {"dhcp": {"active": True, "success": False}}}
        self.assertIsNone(self.target("RESERVED_IP")["panels"]["target_summary"]["dhcp_active"])
