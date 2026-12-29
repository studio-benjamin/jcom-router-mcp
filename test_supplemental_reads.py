import json
import os
from unittest.mock import Mock, patch
import scoped_reads

from inventory import CATALOG, coverage, list_reads, read_panel
from supplemental_reads import READS
from test_existing_change import MCP, ROUTER, MockRouterCase, call

PATHS = {
    "privacy_policy_get": "/gateway/privacyPolicy",
    "wan_connection_type_detect": "/network/wan/connectionTypeDetect",
    "xpon_get": "/network/xpon",
    "gpon_get": "/network/xpon/gpon",
    "gpon_gem_get": "/network/xpon/gpon/gem",
    "powersave_mode_get": "/gateway/powersave",
    "eco_get": "/gateway/eco",
    "deactivation_get": "/wifi/deactivation",
    "webaccess_get": "/wifi/webaccess",
    "easymesh_get": "/wifi/easymesh",
    "staticroute_list": "/service/staticRoute",
    "staticroute_ipv6_list": "/service/staticRouteIpv6",
    "access_control_ipv4_get": "/security/accessControl?filter=ipv4",
    "access_control_ipv6_get": "/security/accessControl?filter=ipv6",
    **{name + "_get": "/mediashare/" + name + "2"
       for name in ("ftp", "samba", "dlna", "webdav", "torrent", "timemachine")},
}


class Tests(MockRouterCase):
    def transport(self, req, timeout):
        response = super().transport(req, timeout)
        response.status = 202 if req.full_url.endswith("logName=Pending") else 200
        return response

    @patch.dict(os.environ, JCOM_UI_LOG_NAME="Pending")
    def test_pending_log_is_unavailable(self):
        path = "/service/log?logName=Pending"
        self.data[path] = {"log": []}
        _, result = self.launch(["get", "log_get_type", *ROUTER])
        self.assertEqual(result["unavailable"], ["log_get_type"])
        self.assertEqual(self.calls.count(("GET", path)), 1)

    def test_catalog_and_coverage(self):
        self.assertEqual(set(READS), set(PATHS))
        catalog = list_reads()
        self.assertEqual(sum(catalog["categories"].values()), len(CATALOG) + len(PATHS) + len(scoped_reads.READS) + 2)
        statuses = {row["name"]: row["status"] for row in catalog["operations"]}
        self.assertEqual({k for k, v in statuses.items() if v == "read"}, set(CATALOG))
        self.assertEqual({k for k, v in statuses.items() if v == "experimental_read"}, {*PATHS, *scoped_reads.READS, "language_get", "user_list"})
        ops = {row["name"]: row for row in coverage()["operations"]}
        for name in PATHS:
            self.assertEqual(ops[name]["method"], "GET")
            self.assertEqual(ops[name]["status"], "experimental_read")
            self.assertIn(name, [r["name"] for r in list_reads(READS[name][0])["operations"]])
        self.assertFalse(self.calls)

    def test_every_operation_cli_and_mcp_one_get(self):
        for name, path in PATHS.items():
            with self.subTest(name=name):
                private = {"private-label": "private-label", "password": "private-label"}
                data = dict(private, active=True)
                expected = {"active": True}
                if name.startswith("access_control_"):
                    family = name.split("_")[2]
                    data = {family: dict(data, rules=[dict(private, active=False)])}
                    expected.update(rule_count=1, active_rule_count=0)
                self.data[path] = data
                self.calls.clear()
                code, cli = self.launch(["get", name, *ROUTER])
                self.assertEqual(code, 0)
                result, = self.launch(MCP, call("read_router_configuration", {"operation": name}))
                self.assertEqual(cli, json.loads(result["content"][0]["text"]))
                self.assertFalse(cli["device_verified"])
                self.assertFalse(cli["changes_applied"])
                self.assertEqual(cli["settings"], expected)
                self.assertEqual([p for method, p in self.calls if method == "GET" and p != "/gateway/about"
                                  and not p.startswith("/gateway/users/")], [path, path])
        self.assertFalse(self.writes)

    def test_rule_lookup_both_clients(self):
        for family in ("ipv4", "ipv6"):
            route = "staticroute_list" if family == "ipv4" else "staticroute_ipv6_list"
            for name in (route, f"access_control_{family}_get"):
                path = PATHS[name]
                rows = [dict(id=9, active=True), dict(id=0, active=False, target="private-label")]
                self.data[path] = (dict(active=True, list=rows) if name == route
                                   else {family: dict(active=True, rules=rows)})
                self.calls.clear()
                code, cli = self.launch(["get", name, "--rule-id", "0", *ROUTER])
                self.assertEqual(code, 0)
                result, = self.launch(MCP, call("read_router_configuration", dict(operation=name, rule_id=0)))
                self.assertEqual(cli, json.loads(result["content"][0]["text"]))
                self.assertEqual(cli["settings"], dict(rule_id=0, found=True, active=False, table_active=True))
                self.assertEqual(self.calls.count(("GET", path)), 2)
        self.assertFalse(self.writes)

    def test_rule_lookup_missing_unknown_and_ambiguous(self):
        name = "staticroute_list"
        def lookup(data):
            return read_panel(Mock(return_value=data), name, firmware="2.1.5", rule_id=2)
        self.assertEqual(lookup({"list": []})["settings"], dict(rule_id=2, found=False))
        self.assertEqual(lookup({"list": [{"id": 2}]})["settings"], dict(rule_id=2, found=True, active=None))
        for data in ([], {"rules": []}, {"list": [{"id": 2}] * 2}, {"list": [{"id": True}]},
                     {"list": [{}]}, {"list": [], "errorCode": 1}):
            self.assertEqual(lookup(data)["unavailable"], [name])

    def test_rule_lookup_invalid_before_login(self):
        for op, value in (("staticroute_list", None), ("staticroute_list", True), ("staticroute_list", -1),
                          ("staticroute_list", "0"), ("about", 2)):
            result, = self.launch(MCP, call("read_router_configuration", dict(operation=op, rule_id=value)))
            self.assertTrue(result["isError"])
        self.assertNotEqual(self.launch(["get", "about", "--rule-id", "0", *ROUTER])[0], 0)
        self.assertFalse(self.calls)

    def test_rules_only_aggregate(self):
        rows = [dict(active=True, ip="private-label"), dict(active=False, target="private-label")]
        for name in ("staticroute_list", "staticroute_ipv6_list", "deactivation_get"):
            for value in (rows, {"rules": rows}):
                result = read_panel(Mock(return_value=value), name, firmware="2.1.5")
                self.assertEqual(result["settings"], {"rule_count": 2, "active_rule_count": 1})

    def test_unknown_is_not_zero_or_disabled(self):
        for data in ({"active": 0}, {"active": False, "error": "private-label"}, {"rules": [None]},
                     {"rules": None}, {"success": False, "rules": []}, {"other": "private-label"}):
            result = read_panel(Mock(return_value=data), "staticroute_list", firmware="2.1.5")
            self.assertEqual(result["unavailable"], ["staticroute_list"])
            self.assertEqual(result["settings"], {})
            self.assertNotIn("private-label", json.dumps(result))

    def test_family_mismatch_and_no_retry(self):
        for request in (Mock(return_value={"ipv6": {"rules": []}}), Mock(side_effect=RuntimeError("private-label"))):
            result = read_panel(request, "access_control_ipv4_get", firmware="2.1.5")
            self.assertEqual(result["unavailable"], ["access_control_ipv4_get"])
            request.assert_called_once()
            self.assertNotIn("private-label", json.dumps(result))

    def test_unsupported_firmware(self):
        self.data["/gateway/about"]["software"]["version"] = "2.1.6"
        result, = self.launch(MCP, call("read_router_configuration", {"operation": "ftp_get"}))
        self.assertTrue(result["isError"])
        self.assertNotIn(("GET", PATHS["ftp_get"]), self.calls)

    def test_no_path_or_extra_options_before_login(self):
        for args in ({"operation": "/wifi/webaccess"}, {"operation": "ftp_update"},
                     {"operation": "ftp_get", "path": "/gateway/about"}):
            result, = self.launch(MCP, call("read_router_configuration", args))
            self.assertTrue(result["isError"])
        self.assertFalse(self.calls)

    def test_shared_network_read_allowlists(self):
        for name, data, expected in (
            ("wan_connection_type_detect", {"connectionType": "dynamic"}, {"connectionType": "dynamic"}),
            ("xpon_get", {"status": "up"}, {"status": "up"}),
            ("gpon_get", {"active": False, "status": "down"}, {"active": False, "status": "down"}),
            ("gpon_gem_get", [{"serialNo": "private-label"}, {"id": 2}], {"entry_count": 2}),
            ("gpon_gem_get", [], {"entry_count": 0}),
        ):
            if isinstance(data, dict):
                data.update(serialNo="private-label", address="private-label")
            self.data[PATHS[name]] = data
            reply, = self.launch(MCP, call("read_router_configuration", {"operation": name}))
            self.assertEqual(json.loads(reply["content"][0]["text"])["settings"], expected)
        self.assertFalse(self.writes)

    def test_unknown_response_and_error_not_disclosed(self):
        for name, data in (
            ("wan_connection_type_detect", {"connectionType": "private-label"}),
            ("privacy_policy_get", {"accepted": True, "policy": "private-label"}),
            ("gpon_get", {"status": "private-label"}),
            ("xpon_get", {"error": "private-label", "active": True}),
            ("gpon_gem_get", [{"error": "private-label"}]),
            ("gpon_gem_get", [None]),
        ):
            request = Mock(return_value=data)
            result = read_panel(request, name, firmware="2.1.5")
            self.assertEqual(result["unavailable"], [name])
            self.assertNotIn("private-label", json.dumps(result))
            request.assert_called_once()

    def test_account_count_by_scope_cli_mcp(self):
        entry = next(row for row in list_reads("security")["operations"] if row["name"] == "user_list")
        self.assertEqual(entry["account_types"], ["mediashare", "vpn"])
        self.assertEqual(entry["required"], ["account_type"])
        for scope in ("mediashare", "vpn"):
            self.calls.clear()
            path = "/gateway/users/" + scope
            self.data[path] = [{"id": 14, "userName": "private-label", "password": "private-label"},
                               {"id": 2, "type": scope, "active": False}]
            code, cli = self.launch(["get", "user_list", "--account-type", scope, *ROUTER])
            reply, = self.launch(MCP, call("read_router_configuration", dict(operation="user_list", account_type=scope)))
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(reply["content"][0]["text"]), cli)
            self.assertEqual(cli["settings"], {"account_count": 2})
            self.assertEqual(cli["account_type"], scope)
            self.assertFalse(cli["device_verified"])
            self.assertEqual([p for m, p in self.calls if m == "GET" and p not in
                              ("/gateway/users/login/auth", "/gateway/about")], [path, path])
        self.assertFalse(self.writes)

    def test_invalid_account_scope_before_login(self):
        for args in ({"operation": "user_list"}, {"operation": "user_list", "account_type": "web"},
                     {"operation": "user_list", "account_type": "../vpn"},
                     {"operation": "user_list", "account_type": None},
                     {"operation": "ftp_get", "account_type": "vpn"}):
            reply, = self.launch(MCP, call("read_router_configuration", args))
            self.assertTrue(reply["isError"])
        valid = dict(operation="user_list", account_type="vpn")
        reply, = self.launch(MCP + ["--http"], call("read_router_configuration", valid))
        self.assertTrue(reply["isError"])
        for flags in ([], ["--account-type", "vpn", "--http"]):
            self.assertNotEqual(self.launch(["get", "user_list", *ROUTER, *flags])[0], 0)
        self.assertFalse(self.calls)

    def test_invalid_account_data_and_empty_list(self):
        for rows in ([{"id": True}], [{"id": 1}, {"id": 1}], [{"id": 1, "type": "mediashare"}],
                     {"users": []}, [{"error": "private-label", "id": 1}], [None], []):
            request = Mock(return_value=rows)
            result = read_panel(request, "user_list", firmware="2.1.5", account_type="vpn")
            request.assert_called_once_with("/gateway/users/vpn", auth=True, allow_list=True)
            if rows == []:
                self.assertEqual(result["settings"], {"account_count": 0})
            else:
                self.assertEqual(result["unavailable"], ["user_list"])
                self.assertEqual(result["settings"], {})
        request = Mock()
        with self.assertRaises(ValueError):
            read_panel(request, "user_list", firmware="2.1.6", account_type="vpn")
        request.assert_not_called()

    @patch.dict(os.environ, {}, clear=True)
    def test_scoped_gets_require_local_configuration(self):
        pending = {row["name"]: row["reason"] for row in coverage()["operations"]
                   if row["method"] == "GET" and row["status"] == "unverified"}
        self.assertFalse(pending)
        for name in scoped_reads.READS:
            reply, = self.launch(MCP, call("read_router_configuration", {"operation": name}))
            self.assertTrue(reply["isError"])
        self.assertFalse(self.calls)

    @patch.dict(os.environ, JCOM_UI_LOG_NAME="Test_Log-1", JCOM_UI_COUNTRY_CODE="Xx")
    def test_local_scopes_cli_mcp(self):
        for name, path in (("log_get_type", "/service/log?logName=Test_Log-1"),
                           ("legaldoc_privacy_get", "/cpe/legaldoc/privacy/Xx"),
                           ("legaldoc_terms_get", "/cpe/legaldoc/terms/Xx")):
            with self.subTest(name=name):
                self.calls.clear()
                self.data[path] = {"log": ["hidden"], "hidden": "hidden"}
                code, cli = self.launch(["get", name, *ROUTER])
                self.assertEqual(code, 0)
                reply, = self.launch(MCP, call("read_router_configuration", {"operation": name}))
                self.assertEqual(cli, json.loads(reply["content"][0]["text"]))
                self.assertEqual(cli["settings"], {"log_count": 1, "severity_counts": {"unknown": 1}} if name == "log_get_type"
                                 else {"json_field_count": 2})
                for secret in ("hidden", "Test_Log-1", "Xx"):
                    self.assertNotIn(secret, str(cli))
                self.assertEqual(self.calls.count(("GET", path)), 2)
                self.assertFalse(self.writes)

    def test_invalid_local_and_remote_selectors(self):
        for name, (_, key) in scoped_reads.READS.items():
            for value in ("../", "abc?", "X&", "1", "a"*33, "Xx\n", "あい"):
                with patch.dict(os.environ, {key: value}):
                    self.assertNotEqual(self.launch(["get", name, *ROUTER])[0], 0)
            with patch.dict(os.environ, {key: "XX"}):
                self.assertNotEqual(self.launch(["get", name, *ROUTER, "--http"])[0], 0)
                for args, opts in [({"operation": name}, ["--http"]), ({"operation": name, "type": "XX"}, [])]:
                    reply, = self.launch(MCP + opts, call("read_router_configuration", args))
                    self.assertTrue(reply["isError"])
        self.assertFalse(self.calls)

    @patch.dict(os.environ, JCOM_UI_LOG_NAME="Test", JCOM_UI_COUNTRY_CODE="XX")
    def test_scoped_failures_no_retry(self):
        for name in scoped_reads.READS:
            request = Mock()
            with self.assertRaises(ValueError):
                read_panel(request, name, firmware="2.1.6")
            request.assert_not_called()
            for data in ({}, {"success": True}, {"error": "hidden"}, RuntimeError("hidden")):
                request = Mock(side_effect=[data])
                result = read_panel(request, name, firmware="2.1.5")
                self.assertEqual(result["unavailable"], [name])
                self.assertNotIn("hidden", str(result))
                request.assert_called_once()
