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

    def test_anonymous_tables(self):
        self.data[F] = dict(active=False, maxRules=8, rules=[FORWARD, dict(FORWARD, id=5)])
        for path, screen, operation in ((F, "PORT_FORWARDING", "portforwarding_list"),
                                        (R, "RESERVED_IP", "reservedip_list"),
                                        (MAP, "UPNP", "upnp_portmapping_get")):
            code, cli = self.launch(["get", operation, *ROUTER])
            reply, = self.launch(MCP, call("read_router_screen", {"screen": screen}))
            self.assertEqual(code, 0)
            settings = json.loads(reply["content"][0]["text"])["panels"][operation]
            self.assertEqual(cli["settings"], settings)
            self.assertEqual(self.calls.count(("GET", path)), 2)
            for secret in (IP, RESERVATION["macAddress"], "private-label", FORWARD["serviceType"]):
                self.assertNotIn(secret, json.dumps(settings))
            first = settings["entries"][0]
            if path == F:
                self.assertEqual(settings["max_rules"], 8)
                self.assertEqual([r["rule_id"] for r in settings["entries"]], [4, 5])
                self.assertEqual([r["destination_group"] for r in settings["entries"]], [1, 1])
                self.assertTrue(first["active"])
                self.assertFalse(first["enabled"])
                self.assertEqual(first["internal_ports"], [50001, 50001])
            elif path == MAP:
                self.assertEqual(first["external_ports"], [12345, 12345])
                self.assertIsNone(first["enabled"])
                self.assertNotIn("rule_id", first)
            else:
                self.assertFalse(first["duplicate_mac"])
                self.assertFalse(first["duplicate_ip"])
        self.assertFalse(self.writes)

    def test_duplicate_and_incomplete_reservations(self):
        self.data[R]["rules"] = [RESERVATION, dict(RESERVATION, ipAddress=OTHER),
                                 dict(RESERVATION, id=8, macAddress="private-label")]
        _, cli = self.launch(["get", "reservedip_list", *ROUTER])
        first, second, third = cli["settings"]["entries"]
        self.assertTrue(first["duplicate_ip"])
        self.assertTrue(second["duplicate_mac"])
        self.assertIsNone(third["duplicate_mac"])
        self.assertNotIn("rule_id", first)
        self.assertEqual([first["destination_group"], second["destination_group"], third["destination_group"]],
                         [1, 2, 1])
        self.assertNotIn("private-label", str(cli))

    def test_invalid_mapping_table_does_not_mean_empty(self):
        for bad in ({"active": False}, [None], [dict(success=False)]):
            self.data[MAP] = bad
            _, report = self.launch(["screen", "UPNP", *ROUTER])
            self.assertIn("upnp_portmapping_get", report["unavailable"])
            self.assertEqual(report["panels"]["upnp_portmapping_get"], {"format_unavailable": True})
        self.assertFalse(self.writes)

    def test_forward_cli(self):
        code, report = self.launch(["screen", "PORT_FORWARDING", *ROUTER, "--target", IP])
        self.assertEqual(code, 0)
        self.assertNotIn(IP, str(report))
        self.assertNotIn("54321", str(report))
        target = report["panels"]["target_summary"]
        self.assertEqual(target["matching_rows"], 1)
        self.assertEqual(target["port_rules"], [dict(source="static", enabled=True, protocol="UDP",
                         external_ports=[50000, 50000], internal_ports=[50001, 50001])])
        self.assertEqual(target["destination_binding"], "matched")
        for path in (F, R, "/gateway/devices"):
            self.assertEqual(self.calls.count(("GET", path)), 1)
        self.assertFalse(self.writes)

    def test_forward_binding_mcp(self):
        path = "/gateway/devices"
        client = self.data[path][0]
        for devices, rules, expected in (
            ([], [RESERVATION], "device_not_found"),
            ([dict(client, connected=False)], [RESERVATION], "disconnected"),
            ([client], [], "no_reservation"),
            ([client], [dict(RESERVATION, active=False)], "reservation_inactive"),
            ([client], [dict(RESERVATION, deviceId=42)], "identity_mismatch"),
            ([client, dict(client, ipAddress=OTHER)], [RESERVATION], "ambiguous"),
            ([client], [RESERVATION, dict(RESERVATION, ipAddress=OTHER)], "ambiguous"),
            ([client], [dict(RESERVATION, errorCode=1)], "unavailable"),
            ([{}], [], "unavailable"),
        ):
            with self.subTest(expected=expected):
                self.data[path] = devices
                self.data[R] = dict(active=True, rules=rules)
                report = self.target("PORT_FORWARDING")
                self.assertNotIn(client["macAddress"], str(report))
                self.assertEqual(report["panels"]["target_summary"]["destination_binding"], expected)
                self.assertEqual(report["unavailable"], ["destination_binding"] if expected == "unavailable" else [])

    def test_forward_partial_lookup_keeps_ports(self):
        request = Mock(side_effect=[self.data[F], RuntimeError("private-label"), self.data[R]])
        report = read_screen(request, "PORT_FORWARDING", firmware="2.1.5", lan_ipv4=IP)
        self.assertEqual(report["unavailable"], ["devices_list"])
        target = report["panels"]["target_summary"]
        self.assertEqual(target["destination_binding"], "unavailable")
        self.assertEqual(target["matching_rows"], 1)
        self.assertNotIn("private-label", str(report))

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


class ManagedTargets(MockRouterCase):
    def setUp(self):
        super().setUp()
        from test_change_contract import DEV
        self.client = DEV.copy()
        self.devices = "/gateway/devices"
        self.data[self.devices] = [self.client]
        self.path = "/security/managedDevices"
        self.row = dict(id=7, active=True, type="block", macAddress=DEV["macAddress"], name="private-label",
                        schedule=dict(always=False, day=["mon"], time=dict(start="07:00", end="09:00")))
        other = dict(self.row, id=97, macAddress="02:00:00:00:00:22")
        self.data[self.path] = dict(active=False, type="allow", devices=[self.row, other])

    def compare(self, screen):
        code, report = self.launch(["screen", screen, *ROUTER, "--target", IP])
        self.assertEqual(code, 0)
        reply, = self.launch(MCP, call("read_router_screen", dict(screen=screen, lan_ipv4=IP)))
        self.assertEqual(report, json.loads(reply["content"][0]["text"]))
        for value in (IP, self.client["macAddress"], self.client["name"], "private-label", "97"):
            self.assertNotIn(value, str(report))
        self.assertFalse(self.writes)
        return report

    def test_device_schedule_without_unrelated_rules(self):
        target = self.compare("MANAGED_DEVICES")["panels"]["target_summary"]
        self.assertEqual(target, dict(feature_active=False, default_type="allow", matching_rows=1,
                                     exceptions=[dict(rule_id=7, active=True, type="block", schedule=self.row["schedule"])]))
        for path in (self.devices, self.path):
            self.assertEqual(self.calls.count(("GET", path)), 2)

    def test_device_no_exception(self):
        self.data[self.path]["devices"].pop(0)
        target = self.compare("MANAGED_DEVICES")["panels"]["target_summary"]
        self.assertEqual(target["matching_rows"], 0)
        self.assertEqual(target["exceptions"], [])

    def test_trust_counts_cli_and_mcp(self):
        entry = dict(deviceId=98765, active=True, name="private-label", macAddress=self.client["macAddress"])
        for screen, path, operation in (("MANAGED_SITES", "/security/managedSite", "managed_sites_get"),
                                        ("MANAGED_SERVICES", "/security/managedServices", "managed_services_get")):
            self.data[path] = dict(active=False, rules=[], trust=[entry, dict(deviceId=42, active=False)])
            code, cli = self.launch(["get", operation, *ROUTER])
            reply, = self.launch(MCP, call("read_router_screen", dict(screen=screen)))
            self.assertEqual(code, 0)
            settings = json.loads(reply["content"][0]["text"])["panels"][operation]
            self.assertEqual(cli["settings"], settings)
            self.assertEqual(settings["trust_summary"], dict(total=2, enabled=1, disabled=1))
            for secret in ("98765", "private-label", entry["macAddress"]):
                self.assertNotIn(secret, str(settings))
        self.assertFalse(self.writes)

    def test_missing_or_ambiguous_trust_is_not_empty(self):
        row = dict(deviceId=1, active=True, macAddress=self.client["macAddress"])
        for trust in (None, [row, row], [row, dict(row, deviceId=2)], [dict(row, active=1)],
                      [dict(row, errorCode=1)], []):
            self.data["/security/managedSite"] = dict(active=True, rules=[], trust=trust)
            code, cli = self.launch(["get", "managed_sites_get", *ROUTER])
            self.assertEqual(code, 0)
            self.assertEqual(cli["settings"]["entries"], [])
            self.assertEqual(cli["settings"]["trust_summary"],
                             dict(total=0, enabled=0, disabled=0) if trust == [] else None)
        self.assertFalse(self.writes)

    def test_site_and_service_trust(self):
        for screen, path in (("MANAGED_SITES", "/security/managedSite"),
                             ("MANAGED_SERVICES", "/security/managedServices")):
            for flag in (True, False, None):
                trust = [] if flag is None else [dict(deviceId=self.client["id"], active=flag)]
                self.data[path] = dict(active=True, rules=[], trust=trust)
                target = self.compare(screen)["panels"]["target_summary"]
                self.assertEqual(target, dict(feature_active=True, matching_rows=int(flag is not None), trust_active=flag))

    def test_ambiguous_or_failed_exception_is_unknown(self):
        table = self.data[self.path]
        for rows in ([self.row, dict(self.row, id=8)], [dict(self.row, deviceId=48)],
                     [dict(self.row, macAddress="invalid")], [dict(self.row, schedule=dict(always=True, success=False))]):
            table["devices"] = rows
            self.assertEqual(self.compare("MANAGED_DEVICES")["unavailable"], ["target_summary"])

    def test_trust_conflict_blocks_read_and_change(self):
        entry = dict(deviceId=self.client["id"], active=False)
        for rows in ([entry, entry], [entry, dict(entry, deviceId=99, macAddress=self.client["macAddress"])],
                     [dict(entry, success=False)], [dict(entry, macAddress="02:00:00:00:00:11")]):
            self.data["/security/managedSite"] = dict(active=True, trust=rows, rules=[])
            report = self.compare("MANAGED_SITES")
            self.assertEqual(report["unavailable"], ["target_summary"])
            self.assertFalse(report["panels"])
            code, _ = self.launch(["apply-setting", "trust_managed_site", *ROUTER, "--target", IP,
                                   "--active", "on", "--enable-experimental-changes", "--confirm"])
            self.assertEqual(code, 1)
            self.assertFalse(self.writes)

    def test_missing_or_disconnected_client_is_not_zero(self):
        for rows in ([], [dict(self.client, connected=False)], [self.client, dict(self.client, connected=False)],
                     [dict(self.client, errors=["private-label"])]):
            self.data[self.devices] = rows
            self.assertEqual(self.compare("MANAGED_DEVICES")["unavailable"], ["target_summary"])
