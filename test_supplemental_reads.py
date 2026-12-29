import json
from unittest.mock import Mock

from inventory import CATALOG, coverage, list_reads, read_panel
from supplemental_reads import READS
from test_existing_change import MCP, ROUTER, MockRouterCase, call

PATHS = {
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
    def test_catalog_and_coverage(self):
        self.assertEqual(set(READS), set(PATHS))
        catalog = list_reads()
        self.assertEqual(sum(catalog["categories"].values()), len(CATALOG) + len(PATHS) + 1)
        statuses = {row["name"]: row["status"] for row in catalog["operations"]}
        self.assertEqual({k for k, v in statuses.items() if v == "read"}, set(CATALOG))
        self.assertEqual({k for k, v in statuses.items() if v == "experimental_read"}, {*PATHS, "language_get"})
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
