import json
from unittest.mock import Mock

from inventory import coverage, read_panel, read_screen
from test_existing_change import MockRouterCase, MCP, ENABLE, ROUTER, approval, call

PATH = "/wifi/0/ssid"
BANDS = {"interfaces": ["2.4g", "5g", "6g"]}
MAIN = dict(type="primary", index=0, active=True, name="private-label")
GUEST = dict(type="guest", index=1, active=False, securityType="WPA2-PSK",
             password="private-label", name="private-label")
CHANGE = dict(kind="set_guest_wifi", interface_id=0, ssid_index=1, active=True)


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data["/wifi"] = BANDS
        self.data["/wifi/0/radio"] = dict(active=True)
        self.data[PATH] = [MAIN, GUEST]
        self.data["/wifi/1/ssid"] = [MAIN]
        self.data["/wifi/1/radio"] = dict(active=True, olsWifi={"airMode": 2}, name="private-label")

    def perform(self, change=CHANGE):
        return self.launch(MCP + [ENABLE], call("preview_router_setting", change), approval())

    def test_metadata(self):
        apis = {r["name"]: r["status"] for r in coverage("wifi")["operations"]}
        self.assertEqual({k for k, v in apis.items() if v == "experimental_read"},
                         {"ssid_get", "ssid_list_all", "radio_get", "scan_result", "ssid_accesscontrol_get",
                          "deactivation_get", "webaccess_get", "easymesh_get"})
        self.assertEqual(apis["ssid_active"], "experimental_change")

    def test_guest_mcp(self):
        result, = self.launch(MCP, call("read_router_screen", {"screen": "GUESTWIRELESS"}))
        report = json.loads(result["content"][0]["text"])
        first, second = report["panels"]["ssid_list_all"]
        self.assertEqual(first["guests"], [dict(active=False, ssid_index=1, security="WPA2-PSK")])
        self.assertEqual(second["guests"], [])
        self.assertEqual(first["radio"], dict(active=True))
        self.assertEqual(second["radio"], dict(active=True, air_mode=2, wlan_restricted=True))
        self.assertNotIn("private-label", str(report))
        self.assertNotIn(("GET", "/wifi/2/radio"), self.calls)
        self.assertNotIn(("GET", "/wifi/2/ssid"), self.calls)
        self.assertFalse(self.writes)

    def test_cli_guest_list_survives_failed_radio(self):
        self.data["/wifi/0/radio"] = dict(active=True, errorCode=1)
        _, report = self.launch(["screen", "GUESTWIRELESS", *ROUTER])
        first, second = report["panels"]["ssid_list_all"]
        self.assertNotIn("radio", first)
        self.assertEqual(first["guests"][0]["ssid_index"], 1)
        self.assertTrue(second["radio"]["wlan_restricted"])
        self.assertIn("radio_get[0]", report["unavailable"])
        self.assertFalse(self.writes)

    def selected_guest(self, index=1):
        args = dict(screen="GUESTWIRELESS", interface_id=0, ssid_index=index)
        result, = self.launch(MCP, call("read_router_screen", args))
        self.assertFalse(result.get("isError"))
        self.assertFalse(self.writes)
        return json.loads(result["content"][0]["text"])

    def test_guest_detail_mcp_redacted(self):
        self.data[PATH + "/1"] = dict(GUEST, hiddenSSID=True, APIsolate=True, internetOnly=False,
                                      security={"type": "WPA2-PSK", "personal": {"password": "private-label"}})
        self.data[PATH + "/1/accessControl"] = dict(active=True, allow=False, maxRules=10,
                                                    rules=[{"id": 1, "macAddress": "private-label"}])
        result = self.selected_guest()
        self.assertEqual(result["unavailable"], [])
        scope = dict(interface_id=0, band="2.4g", ssid_index=1)
        self.assertEqual(result["panels"]["ssid_get"], dict(scope, active=False, security="WPA2-PSK",
                                                            hiddenSSID=True, APIsolate=True, internetOnly=False))
        self.assertEqual(result["panels"]["ssid_accesscontrol_get"],
                         dict(scope, active=True, allow=False, max_rules=10, rule_count=1, rule_ids=[1],
                              remaining_rules=9, last_allow_rule_protected=False, clear_count=None))
        self.assertEqual(self.calls.count(("GET", PATH + "/1/accessControl")), 1)

    def test_guest_encryption_uses_only_selected_branch(self):
        self.data[PATH + "/1/accessControl"] = dict(active=False, allow=False, maxRules=10, rules=[])
        for mode, branch, cipher in (("WPA2-Enterprise", "enterprise", "AES"),
                                     ("WPA2/WPA-Enterprise", "enterprise", "AES/TKIP"),
                                     ("WPA2/WPA-PSK", "personal", "TKIP")):
            self.data[PATH][1] = dict(GUEST, securityType=mode)
            security = dict(type=mode, personal=dict(encryption="private-label"),
                            enterprise=dict(encryption="private-label"))
            security[branch] = dict(encryption=cipher, radius=dict(server="private-label", secret="private-label"),
                                    password="private-label")
            self.data[PATH + "/1"] = dict(GUEST, security=security)
            self.assertEqual(self.selected_guest()["panels"]["ssid_get"]["encryption"], cipher)

    def test_guest_radius_checks_only_enterprise(self):
        self.data[PATH + "/1/accessControl"] = dict(active=False, allow=False, maxRules=10, rules=[])
        for mode in ("WPA2/WPA-Enterprise", "WPA2-PSK", "NONE"):
            self.data[PATH][1] = dict(GUEST, securityType=mode)
            radius = dict(server="192.0.2.25", port="1812", key="secret-value")
            security = dict(type=mode, enterprise=dict(radius=radius))
            self.data[PATH + "/1"] = dict(GUEST, security=security)
            result = self.selected_guest()["panels"]["ssid_get"]
            if mode.endswith("Enterprise"):
                self.assertEqual(result["radius"], dict(server_format_ok=True, port_format_ok=True,
                                                        uses_default_port=True))
            else:
                self.assertNotIn("radius", result)
            for sensitive in ("192.0.2.25", "1812", "secret-value"):
                self.assertNotIn(sensitive, str(result))

    def test_failed_guest_detail_stops_access_lookup(self):
        self.data[PATH + "/1"] = dict(GUEST, errors=["private-label"], security=dict(type="WPA2-PSK"))
        result = self.selected_guest()
        self.assertIn("ssid_get", result["unavailable"])
        self.assertNotIn(("GET", PATH + "/1/accessControl"), self.calls)

    def test_primary_access_cli(self):
        self.data["/wifi"] = {"interfaces": ["2.4g"]}
        self.data["/wifi/wps"] = {}
        self.data["/wifi/bandsteering"] = {}
        self.data[PATH + "/0"] = MAIN
        self.data[PATH + "/0/accessControl"] = dict(active=False, allow=True, maxRules=8, rules=[])
        _, result = self.launch(["screen", "PRIMARYWIRELESS", *ROUTER, "--interface-id", "0", "--ssid-index", "0"])
        self.assertEqual(result["panels"]["ssid_accesscontrol_get"],
                         dict(interface_id=0, ssid_index=0, band="2.4g", active=False, allow=True,
                              max_rules=8, rule_count=0, rule_ids=[], remaining_rules=8,
                              last_allow_rule_protected=False, clear_count=None))
        self.assertEqual(self.calls.count(("GET", PATH + "/0")), 1)
        self.assertFalse(self.writes)

    def test_guest_absent_or_changed_never_follows_access_path(self):
        self.assertIn("ssid_get", self.selected_guest(99)["unavailable"])
        self.assertNotIn(("GET", PATH + "/99"), self.calls)
        for detail in (MAIN, dict(GUEST, index=True), dict(GUEST, active=True),
                       dict(GUEST, security={"type": "NONE"})):
            self.data[PATH + "/1"] = detail
            self.assertIn("ssid_accesscontrol_get", self.selected_guest()["unavailable"])
        self.assertNotIn(("GET", PATH + "/1/accessControl"), self.calls)

    def test_guest_bad_access_data_keeps_ssid_detail(self):
        self.data[PATH + "/1"] = dict(GUEST, security={"type": "WPA2-PSK"})
        for changes in ({"active": 1}, {"allow": 1}, {"maxRules": True}, {"rules": ["private-label"]},
                        {"rules": [{}, {}]}, {"success": False}):
            acl = dict(active=True, allow=False, maxRules=1, rules=[])
            acl.update(changes)
            self.data[PATH + "/1/accessControl"] = acl
            result = self.selected_guest()
            self.assertEqual(result["unavailable"], ["ssid_accesscontrol_get"])
            self.assertIn("ssid_get", result["panels"])

    def test_reject_invalid_selectors_before_login(self):
        for args in (dict(screen="GUESTWIRELESS", interface_id=2, ssid_index=1),
                     dict(screen="GUESTWIRELESS", interface_id=0, ssid_index=True),
                     dict(screen="GUESTWIRELESS", interface_id=0, ssid_index=0),
                     dict(screen="PRIMARYWIRELESS", interface_id=0, ssid_index=1),
                     dict(screen="PRIMARYWIRELESS", ssid_index=0),
                     dict(screen="GUESTWIRELESS", interface_id=0),
                     dict(screen="REPORTS", ssid_index=1)):
            result, = self.launch(MCP, call("read_router_screen", args))
            self.assertTrue(result["isError"])
        self.assertFalse(self.calls)

    def test_guest_detail_wrong_firmware(self):
        request = Mock(return_value=BANDS)
        result = read_screen(request, "GUESTWIRELESS", firmware="2.1.6", interface_id=0, ssid_index=1)
        self.assertIn("ssid_accesscontrol_get", result["unavailable"])
        request.assert_called_once_with("/wifi", auth=True, allow_list=True)

    def test_primary_cli(self):
        self.data["/wifi/wps"] = {}
        self.data["/wifi/bandsteering"] = {}
        for i in range(3):
            self.data[f"/wifi/{i}/ssid/0"] = dict(MAIN, security={"type": "WPA3-SAE", "personal": "private-label"})
        panels = self.launch(["screen", "PRIMARYWIRELESS", *ROUTER])[1]["panels"]
        self.assertEqual(len(panels["ssid_get"]), 3)
        self.assertEqual(panels["ssid_get"][2]["security"], "WPA3-SAE")
        self.assertFalse(self.writes)

    def test_approval_does_not_store_credentials(self):
        from existing_change import ChangeSession
        session = ChangeSession()
        session.evaluate(Mock(side_effect=[BANDS, [MAIN, GUEST], dict(active=True, name="private-label")]), CHANGE, "2.1.5")
        self.assertNotIn("private-label", repr(vars(session.pending[3])))

    def test_radio_partial(self):
        request = Mock(side_effect=[BANDS, {"active": True, "basic": {"channel": {"set": "6"},
                          "bandwidth": {"set": "private-label"}}, "advanced": {"mumimo": True}},
                          RuntimeError("private-label"), {}])
        report = read_screen(request, "ADVANCED_SETTING", firmware="2.1.5")
        self.assertEqual(report["panels"]["radio_get"], [dict(active=True, channel=6, mumimo=True,
                                                                interface_id=0, band="2.4g")])
        self.assertEqual(report["unavailable"], ["radio_get[1]", "radio_get[2]"])
        self.assertNotIn("private-label", json.dumps(report))

    def test_unsupported_firmware_or_structure(self):
        for data, version in ((BANDS, "other"), ({"interfaces": ["unknown"]}, "2.1.5"),
                              ({"interfaces": ["5g"] * 50}, "2.1.5")):
            request = Mock(return_value=data)
            report = read_screen(request, "GUESTWIRELESS", firmware=version)
            expected = ["ssid_list_all"] if data == BANDS else ["interface_get", "ssid_list_all"]
            self.assertEqual(report["unavailable"], expected)
            self.assertEqual(request.call_count, 1)

    def test_enable(self):
        self.after[PATH] = [MAIN, dict(GUEST, active=True)]
        _, last = self.perform()
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("POST", PATH + "/1/active", {"active": True})])
        self.assertEqual(self.calls.count(("GET", PATH)), 3)

    def test_guest_activation_requires_available_radio(self):
        for radio in (dict(active=False), dict(active=True, errorCode=1),
                      dict(active=True, olsWifi={"airMode": 3}), dict(active=True, olsWifi={})):
            self.data["/wifi/0/radio"] = radio
            self.assertTrue(self.perform()[0]["isError"])
        self.data["/wifi/1/ssid"] = [MAIN, GUEST]
        self.data["/wifi/1/radio"] = dict(active=True, olsWifi={"airMode": 2})
        self.assertTrue(self.perform(dict(CHANGE, interface_id=1))[0]["isError"])
        self.assertFalse(self.writes)

    def test_guest_radio_drift_before_approval(self):
        self.stale["/wifi/0/radio"] = dict(active=True, olsWifi={"airMode": 2})
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_guest_radio_drift_after_post(self):
        self.data["/wifi/0/radio"] = dict(active=True, olsWifi={"airMode": 2})
        self.after[PATH] = [MAIN, dict(GUEST, active=True)]
        self.after["/wifi/0/radio"] = dict(active=True, olsWifi={"airMode": 4})
        result = json.loads(self.perform()[1]["content"][0]["text"])
        self.assertFalse(result["settings_match"])
        self.assertIsNone(result["changes_applied"])
        self.assertEqual(len(self.writes), 1)

    def test_cli_disable(self):
        self.data["/wifi/0/radio"] = dict(active=True, olsWifi={"airMode": 3})
        self.data[PATH] = [MAIN, dict(GUEST, active=True)]
        self.after[PATH] = [MAIN, GUEST]
        args = ["apply-setting", "set_guest_wifi", *ROUTER, "--interface-id", "0",
                "--ssid-index", "1", "--active", "off"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["changes_applied"])
        self.assertEqual(self.writes, [("POST", PATH + "/1/active", {"active": False})])

    def test_reject_non_guest_or_unprotected(self):
        for rows in ([MAIN], [MAIN, GUEST, GUEST], [dict(GUEST, type="primary")],
                     [dict(GUEST, securityType="NONE")], [dict(GUEST, securityType="unknown")]):
            self.data[PATH] = rows
            self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_reject_unexpected_inputs(self):
        for args in (dict(interface_id=2), dict(ssid_index=0), dict(ssid_index=True),
                     dict(interface_id=False), dict(active=1), dict(password="private-label")):
            self.assertTrue(self.perform(dict(CHANGE, **args))[0]["isError"])
        self.assertFalse(self.writes)

    def test_stale_hidden_change(self):
        self.stale[PATH] = [MAIN, dict(GUEST, name="changed")]
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_readback_other_change(self):
        self.after[PATH] = [dict(MAIN, active=False), dict(GUEST, active=True)]
        self.fail_write = True
        _, last = self.perform()
        self.assertEqual(json.loads(last["content"][0]["text"])["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)


class SteeringTests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data["/wifi"] = BANDS
        self.data["/wifi/wps"] = {}
        self.data["/wifi/bandsteering"] = dict(active=True, name="private-label", hiddenSSID=False,
                                               security=dict(type="WPA2-PSK", personal=dict(password="secret-value")))
        self.data["/wifi/0/ssid/0"] = dict(MAIN, security=dict(type="wpa2-psk"))
        self.data["/wifi/1/ssid/0"] = dict(MAIN, name="PRIVATE-LABEL", security=dict(type="WPA3-SAE"))
        self.data["/wifi/2/ssid/0"] = dict(MAIN, name="", security=dict(type="unknown"))

    def test_radius_cli_and_mcp_redacted_comparison(self):
        def enterprise(server, port):
            return dict(type="WPA2-Enterprise", enterprise=dict(
                encryption="AES", radius=dict(server=server, port=port, key="secret-value")))

        self.data["/wifi/bandsteering"]["security"] = enterprise("192.0.2.10", 1812)
        self.data["/wifi/0/ssid/0"]["security"] = enterprise("192.0.2.10", "19123")
        self.data["/wifi/1/ssid/0"]["security"] = enterprise("192.0.2.11", "1812")
        self.data["/wifi/2/ssid/0"]["security"] = enterprise("bad-host", True)
        code, report = self.launch(["screen", "PRIMARYWIRELESS", *ROUTER])
        self.assertEqual(code, 0)
        reply, = self.launch(MCP, call("read_router_screen", dict(screen="PRIMARYWIRELESS")))
        self.assertEqual(report, json.loads(reply["content"][0]["text"]))
        rows = report["panels"]["ssid_get"]
        self.assertEqual([row["radius"]["uses_default_port"] for row in rows], [False, True, None])
        self.assertEqual([row["steering_match"]["radius_server"] for row in rows], [True, False, None])
        self.assertEqual([row["steering_match"]["radius_port"] for row in rows], [False, True, None])
        for sensitive in ("192.0.2.", "bad-host", "secret-value", "19123", "1812"):
            self.assertNotIn(sensitive, str(report))
        self.assertFalse(self.writes)

    def test_radius_invalid_and_missing(self):
        for server, port in (("192.0.2.0", 0), ("192.0.2.255", 65536), ("::1", "１２３"), (True, False)):
            radius = dict(server=server, port=port)
            profile = dict(active=True, security=dict(type="WPA2-Enterprise", enterprise=dict(radius=radius)))
            result = read_panel(Mock(return_value=profile), "ssid_bandsteering_get")["settings"]
            self.assertEqual(result["radius"], dict(server_format_ok=False, port_format_ok=False,
                                                    uses_default_port=None))
        for invalid in (None, [], {"error": "private-label"}, {"success": False}):
            profile["security"]["enterprise"]["radius"] = invalid
            result = read_panel(Mock(return_value=profile), "ssid_bandsteering_get")["settings"]
            self.assertNotIn("radius", result)

    def test_cli_comparison(self):
        code, report = self.launch(["screen", "PRIMARYWIRELESS", *ROUTER])
        self.assertEqual(code, 0)
        self.assertNotIn("secret-value", str(report))
        self.assertNotIn("PRIVATE-LABEL", str(report))
        self.assertEqual(report["panels"]["ssid_bandsteering_get"],
                         dict(active=True, security="WPA2-PSK", hiddenSSID=False))
        self.assertEqual([row["steering_match"] for row in report["panels"]["ssid_get"]],
                         [dict(ssid_name=v, security_type=v, hiddenSSID=None) for v in (True, False, None)])
        for path in ("/wifi/bandsteering", "/wifi/0/ssid/0", "/wifi/1/ssid/0", "/wifi/2/ssid/0"):
            self.assertEqual(self.calls.count(("GET", path)), 1)
        self.assertFalse(self.writes)

    def test_shared_visibility_and_isolation_comparison(self):
        self.data["/wifi/bandsteering"].update(active=False, APIsolate=True, internetOnly=False)
        self.data["/wifi/0/ssid/0"].update(hiddenSSID=True, APIsolate=True, internetOnly=0)
        reply, = self.launch(MCP, call("read_router_screen", dict(screen="PRIMARYWIRELESS")))
        match = json.loads(reply["content"][0]["text"])["panels"]["ssid_get"][0]["steering_match"]
        self.assertIs(match["hiddenSSID"], False)
        self.assertIs(match["APIsolate"], True)
        self.assertIsNone(match["internetOnly"])
        self.assertFalse(self.writes)

    def test_disable_impact_two_bands_cli_mcp(self):
        self.data["/wifi"] = {"interfaces": ["2.4g", "5g"]}
        self.data["/wifi/bandsteering"].update(APIsolate=True, internetOnly=False)
        self.data["/wifi/0/ssid/0"].update(hiddenSSID=False, APIsolate=True, internetOnly=True)
        code, cli = self.launch(["screen", "PRIMARYWIRELESS", *ROUTER])
        reply, = self.launch(MCP, call("read_router_screen", dict(screen="PRIMARYWIRELESS")))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(reply["content"][0]["text"]), cli)
        impact = cli["panels"]["steering_disable_impact"]
        self.assertEqual(impact["ui_settings_write_count"], 3)
        self.assertTrue(impact["ui_requests_wifi_restart"])
        self.assertFalse(impact["can_apply"] or impact["credentials_compared"])
        first, second = impact["primary_ssid_updates"]
        self.assertEqual(first["different_fields"], ["internetOnly"])
        self.assertEqual(first["unknown_fields"], ["encryption"])
        self.assertEqual(second["different_fields"], ["ssid_name", "security_type"])
        for secret in ("private-label", "PRIVATE-LABEL", "secret-value", "preview_id"):
            self.assertNotIn(secret, str(cli))
        self.assertEqual(self.calls.count(("GET", "/wifi/bandsteering")), 2)
        self.assertFalse(self.writes)

    def test_disable_impact_missing_third_band_details(self):
        self.data["/wifi/2/ssid/0"] = dict(MAIN, errorCode=1)
        self.data["/wifi/bandsteering"]["security"] = dict(type="WPA2-Enterprise")
        _, report = self.launch(["screen", "PRIMARYWIRELESS", *ROUTER])
        impact = report["panels"]["steering_disable_impact"]
        self.assertEqual(impact["ui_settings_write_count"], 4)
        third = impact["primary_ssid_updates"][2]
        self.assertEqual(third["band"], "6g")
        self.assertFalse(third["detail_available"])
        self.assertEqual(third["different_fields"], [])
        self.assertIn("radius_server", third["unknown_fields"])
        self.assertIn("ssid_get[2]", report["unavailable"])
        self.assertFalse(self.writes)

    def test_disable_impact_unsupported_or_failed_profile(self):
        self.data["/wifi"] = {"interfaces": ["2.4g"]}
        _, single = self.launch(["screen", "PRIMARYWIRELESS", *ROUTER])
        self.assertIn("steering_disable_impact", single["unavailable"])
        self.data["/wifi/bandsteering"]["failure"] = True
        _, failed = self.launch(["screen", "PRIMARYWIRELESS", *ROUTER])
        self.assertNotIn("steering_disable_impact", failed["panels"])
        self.assertIn("ssid_bandsteering_get", failed["unavailable"])
        self.assertFalse(self.writes)

    def test_disabled_profile_mcp(self):
        self.data["/wifi/bandsteering"]["active"] = False
        reply, = self.launch(MCP, call("read_router_screen", dict(screen="PRIMARYWIRELESS")))
        panels = json.loads(reply["content"][0]["text"])["panels"]
        self.assertFalse(panels["ssid_bandsteering_get"]["active"])
        self.assertNotIn("steering_disable_impact", panels)
        self.assertFalse(panels["ssid_get"][1]["steering_match"]["ssid_name"])
        self.assertNotIn("secret-value", str(reply))
        self.assertFalse(self.writes)

    def test_bad_profile_preserves_primary_details(self):
        for invalid in (dict(active=1), dict(active=True, success=False), dict(active=True, errors=["private-label"])):
            self.data["/wifi/bandsteering"] = invalid
            _, report = self.launch(["screen", "PRIMARYWIRELESS", *ROUTER])
            self.assertIn("ssid_bandsteering_get", report["unavailable"])
            self.assertEqual(len(report["panels"]["ssid_get"]), 3)
            self.assertNotIn("steering_match", str(report))
        self.assertFalse(self.writes)

    def test_standalone_panel_redaction(self):
        request = Mock(return_value=self.data["/wifi/bandsteering"])
        report = read_panel(request, "ssid_bandsteering_get")
        self.assertEqual(report["settings"], dict(active=True, security="WPA2-PSK", hiddenSSID=False))
        self.assertNotIn("private-label", str(report))
        self.assertNotIn("secret-value", str(report))
        request.assert_called_once_with("/wifi/bandsteering", auth=True, allow_list=True)

    def test_encryption_comparison_cli_mcp(self):
        self.data["/wifi/bandsteering"]["security"]["personal"]["encryption"] = "AES"
        for i, cipher in enumerate(("AES", "AES/TKIP", "private-label")):
            self.data[f"/wifi/{i}/ssid/0"]["security"] = dict(
                type="WPA2/WPA-PSK", personal=dict(encryption=cipher, password="private-label"))
        _, report = self.launch(["screen", "PRIMARYWIRELESS", *ROUTER])
        reply, = self.launch(MCP, call("read_router_screen", dict(screen="PRIMARYWIRELESS")))
        self.assertEqual(json.loads(reply["content"][0]["text"])["panels"], report["panels"])
        self.assertNotIn("secret-value", str(report))
        rows = report["panels"]["ssid_get"]
        self.assertEqual([r.get("encryption") for r in rows], ["AES", "AES/TKIP", None])
        self.assertEqual([r["steering_match"].get("encryption") for r in rows], [True, False, None])
        self.assertFalse(self.writes)

    def test_do_not_infer_cipher_from_stale_or_failed_fields(self):
        for mode, branch in (("NONE", {}), ("unknown", {}), ("WPA2-PSK", dict(success=False)),
                             ("WPA2-PSK", dict(errors=["private-label"]))):
            profile = dict(active=True, security=dict(type=mode, personal=dict(encryption="AES", **branch)))
            report = read_panel(Mock(return_value=profile), "ssid_bandsteering_get")
            self.assertNotIn("encryption", report["settings"])
