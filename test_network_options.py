import json
from unittest.mock import Mock

from inventory import coverage, read_screen
from test_existing_change import MockRouterCase, MCP, ENABLE, ROUTER, call, F, U

PATH = "/service/networkOption"
OPTIONS = dict(ipsecPassthrough=False, l2tpPassthrough=True, pptpPassthrough=False,
               multicast=False, remoteAccess=dict(active=False, port=8443), wanBlocking=True,
               icmpv6Blocking=False, natTcpTimer=1500, natUdpTimer=1500)
CHANGE = dict(kind="set_vpn_passthrough", vpn="ipsec", active=True)
DEFAULT = "/gateway/users/web/checkDefault"
LEVEL = "/gateway/users/web/securityLevel?name="


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data.update({PATH: OPTIONS, U: {"active": True}, "/service/dmz": {"active": False},
                          F: {"rules": [{"active": True, "name": "private-label"}, {"active": False}]},
                          "/wifi": {"interfaces": ["2.4g", "5g"]},
                          "/wifi/0/ssid/0": {"active": True, "security": {"type": "WPA2-PSK"}},
                          "/wifi/1/ssid/0": {"active": True, "name": "private-label", "security": {"type": "NONE"}},
                          DEFAULT: {"defaultUsed": False}, LEVEL + "user": {"level": "strong"}})

    def transport(self, req, timeout):
        if req.full_url.endswith(DEFAULT):
            self.assertEqual(req.get_method(), "POST")
            self.assertEqual(req.get_header("Access-token"), "fake-token")
            self.assertEqual(json.loads(req.data), {"userName": self.expected_account})
        return super().transport(req, timeout)

    expected_account = "user"

    def test_coverage(self):
        ops = {o["name"]: o["status"] for o in coverage()["operations"]}
        self.assertEqual(ops["networkOption_update"], "experimental_change")
        self.assertEqual(ops["user_check_default"], "experimental_read")
        self.assertEqual(ops["security_level_passoword_get"], "experimental_read")

    def test_check_cli(self):
        report = self.launch(["screen", "CHECK", *ROUTER])[1]
        self.assertFalse(report["changes_applied"])
        self.assertEqual(report["unavailable"], [])
        panels = report["panels"]
        self.assertEqual(panels["networkOption_get"], {"wan_ping_blocked": True, "remote_access": False})
        self.assertEqual(panels["portforwarding_list"]["active_rule_count"], 1)
        self.assertEqual(panels["ssid_get"][1]["security"], "NONE")
        self.assertEqual(panels["user_check_default"], {"default_used": False})
        self.assertEqual(panels["security_level_passoword_get"], {"level": "strong"})
        self.assertEqual([c for c in self.calls if c[0] != "GET" and not c[1].endswith(("/login", "/logout"))],
                         [("POST", DEFAULT)])
        self.assertFalse(self.writes)

    def test_check_review_screens_cli_mcp(self):
        self.data[LEVEL + "user"] = {"level": "weak"}
        self.data[DEFAULT] = {"defaultUsed": True}
        self.data[PATH] = dict(OPTIONS, remoteAccess=dict(active=True, port=8443))
        self.data["/service/dmz"] = {"active": True}
        self.data["/service/portTriggering"] = {"rules": [{"active": True}]}
        report = self.launch(["screen", "CHECK", *ROUTER])[1]
        reply, = self.launch(MCP, call("read_router_screen", {"screen": "CHECK"}))
        self.assertEqual(report, json.loads(reply["content"][0]["text"]))
        self.assertEqual(report["review_screens"], ["CHANGE_PASSWORD", "PRIMARYWIRELESS", "REMOTE_ACCESS",
                                                    "UPNP", "DMZ", "PORT_TRIGGERING", "PORT_FORWARDING"])
        self.assertEqual([r["ui_security_status"] for r in report["panels"]["ssid_get"]], ["good", "weak"])
        self.assertFalse(self.writes)

    def test_check_unknown_and_error_data_are_not_findings(self):
        self.data[DEFAULT] = {"defaultUsed": True, "failure": True}
        self.data[LEVEL + "user"] = {"level": "weak", "errorCode": 1}
        self.data[U] = {"active": True, "success": False}
        self.data[F] = {"rules": [{"active": True, "error": "private-label"}]}
        self.data[PATH] = dict(OPTIONS, remoteAccess=dict(active=True, errors=[]))
        self.data["/wifi/1/ssid/0"] = {"active": True, "security": {"type": "private-label"}}
        report = self.launch(["screen", "CHECK", *ROUTER])[1]
        self.assertEqual(report["review_screens"], [])
        self.assertIsNone(report["panels"]["ssid_get"][1]["ui_security_status"])
        self.assertEqual(set(report["unavailable"]), {"user_check_default", "security_level_passoword_get",
                         "upnp_get", "portforwarding_list", "networkOption_get", "ssid_get[1]"})
        self.assertFalse(self.writes)

    def test_check_mcp_current_account_only(self):
        self.expected_account = "a&b=c"
        self.data[LEVEL + "a%26b%3Dc"] = {"level": "weak"}
        args = ["a&b=c" if x == "user" else x for x in MCP]
        result, = self.launch(args, call("read_router_screen", {"screen": "CHECK"}))
        self.assertNotIn("a&b=c", json.dumps(result))
        self.assertIn(("GET", LEVEL + "a%26b%3Dc"), self.calls)
        self.assertNotIn(("GET", LEVEL + "user"), self.calls)
        self.assertFalse(self.writes)

    def test_no_account_override(self):
        result, = self.launch(MCP, call("read_router_screen", {"screen": "CHECK", "username": "other"}))
        self.assertTrue(result["isError"])
        self.assertFalse(self.calls)

    def test_check_partial_and_redacted(self):
        self.data[DEFAULT] = {"defaultUsed": 1}
        self.data[LEVEL + "user"] = {"level": "private-label"}
        self.data[F] = {"rules": [{"active": 0}]}
        self.data[PATH] = {"wanBlocking": False}
        result = self.launch(["screen", "CHECK", *ROUTER])[1]
        self.assertEqual(set(result["unavailable"]), {"user_check_default", "security_level_passoword_get",
                                                     "portforwarding_list", "networkOption_get"})
        self.assertIsNone(result["panels"]["networkOption_get"]["remote_access"])
        self.assertFalse(result["panels"]["networkOption_get"]["wan_ping_blocked"])

    def test_unmatched_version(self):
        request = Mock(return_value={"active": True})
        report = read_screen(request, "CHECK", firmware="other", username="private-label")
        self.assertIn("user_check_default", report["unavailable"])
        self.assertNotIn("private-label", repr(request.call_args_list))
        self.assertTrue(all(len(c.args) == 1 for c in request.call_args_list))

    def test_vpn_mcp(self):
        expected = dict(OPTIONS, ipsecPassthrough=True)
        self.verify(CHANGE, "PUT", PATH, expected, PATH, expected)

    def test_cli(self):
        args = ["apply-setting", "set_vpn_passthrough", *ROUTER, "--vpn", "l2tp", "--active", "off"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.after[PATH] = dict(OPTIONS, l2tpPassthrough=False)
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["changes_applied"])
        self.assertEqual(self.writes, [("PUT", PATH, self.after[PATH])])

    def test_invalid_forms(self):
        for options in (dict(OPTIONS, secureAccess={}), dict(OPTIONS, remoteAccess={"active": False}),
                        dict(OPTIONS, natTcpTimer=None), dict(OPTIONS, wanBlocking=1), {}):
            self.data[PATH] = options
            result, = self.launch(MCP, call("preview_router_setting", CHANGE))
            self.assertTrue(result["isError"])
        self.assertFalse(self.writes)

    def test_reject_overrides(self):
        for patch in (dict(active=1), dict(vpn="remoteAccess"), dict(port=80)):
            result, = self.launch(MCP, call("preview_router_setting", dict(CHANGE, **patch)))
            self.assertTrue(result["isError"])
        self.assertFalse(self.writes)

    def test_remote_access_drift(self):
        self.stale[PATH] = dict(OPTIONS, remoteAccess=dict(active=True, port=8443))
        self.assertTrue(self.apply(CHANGE)["isError"])
        self.assertFalse(self.writes)

    def test_readback_drift(self):
        self.after[PATH] = dict(OPTIONS, ipsecPassthrough=True, natTcpTimer=600)
        result = json.loads(self.apply(CHANGE)["content"][0]["text"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)

    def test_network_switch_client_parity(self):
        for kind, field, active in (("set_wan_ping_blocking", "wanBlocking", False),
                                    ("set_icmpv6_blocking", "icmpv6Blocking", True),
                                    ("set_multicast", "multicast", True)):
            with self.subTest(kind=kind):
                self.writes.clear()
                self.check_setting_parity(dict(kind=kind, active=active), PATH, dict(OPTIONS, **{field: active}))

    def test_wan_ping_only(self):
        expected = dict(OPTIONS, wanBlocking=False)
        self.verify(dict(kind="set_wan_ping_blocking", active=False), "PUT", PATH, expected, PATH, expected)

    def test_icmpv6_only(self):
        expected = dict(OPTIONS, icmpv6Blocking=True)
        self.verify(dict(kind="set_icmpv6_blocking", active=True), "PUT", PATH, expected, PATH, expected)

    def test_multicast_cli(self):
        args = ["apply-setting", "set_multicast", *ROUTER, "--active", "on"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.after[PATH] = dict(OPTIONS, multicast=True)
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["changes_applied"])
        self.assertEqual(self.writes, [("PUT", PATH, self.after[PATH])])

    def test_switch_reject_extra_fields_and_timer_drift(self):
        change = dict(kind="set_multicast", active=True)
        for args in (dict(change, vpn="pptp"), dict(change, active=1), dict(change, port=80)):
            result, = self.launch(MCP, call("preview_router_setting", args))
            self.assertTrue(result["isError"])
        self.stale[PATH] = dict(OPTIONS, natUdpTimer=20)
        self.assertTrue(self.apply(change)["isError"])
        self.assertFalse(self.writes)
