"""Managed-rule lookups use one allowlisted table and never request the supplied URL."""
import json

from test_existing_change import MockRouterCase, MCP, ROUTER, call
from test_parental_edit import SITE, SERVICE, BASE


class LookupTests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[SITE] = dict(active=True, rules=[
            dict(BASE, type="keyword"), dict(BASE, type="site", id=6, name="https://example.invalid/")])
        self.data[SERVICE] = dict(active=False, rules=[
            dict(BASE, protocol="TCP", startPort=100, endPort=120),
            dict(BASE, protocol="TCP/UDP", startPort=120, endPort=123, id=7, active=True, name="other")])

    def compare(self, screen, **options):
        self.calls.clear()
        args = ["screen", screen, *ROUTER]
        for key, value in options.items():
            args.extend(["--" + key.replace("_", "-"), str(value)])
        code, result = self.launch(args)
        self.assertEqual(code, 0)
        msg = call("read_router_screen", dict(screen=screen, **options))
        reply, = self.launch(MCP, msg)
        self.assertEqual(result, json.loads(reply["content"][0]["text"]))
        for text in ("example.invalid", "PRIVATE-LABEL", "other"):
            self.assertNotIn(text, str(result) + str(self.calls))
        path = SITE if screen == "MANAGED_SITES" else SERVICE
        self.assertEqual(self.calls.count(("GET", path)), 2)
        self.assertNotIn(("GET", "/gateway/devices"), self.calls)
        self.assertFalse(self.writes or result["changes_applied"])
        return result

    def test_redacted_lookup(self):
        for screen, options, expected in (
                ("MANAGED_SITES", dict(site_type="keyword", rule_name="PRIVATE-LABEL"), [5]),
                ("MANAGED_SITES", dict(site_type="site", rule_name="https://example.invalid"), [6]),
                ("MANAGED_SITES", dict(site_type="keyword", rule_name="private"), []),
                ("MANAGED_SERVICES", dict(rule_name="PRIVATE-LABEL"), [5]),
                ("MANAGED_SERVICES", dict(protocol="TCP", port=120), [5, 7]),
                ("MANAGED_SERVICES", dict(protocol="UDP", port=120), [7]),
                ("MANAGED_SERVICES", dict(protocol="UDP", port=124), [])):
            result = self.compare(screen, **options)["panels"]["rule_matches"]
            self.assertEqual(result["feature_active"], screen == "MANAGED_SITES")
            self.assertEqual([entry["rule_id"] for entry in result["entries"]], expected)
            self.assertEqual(result["matching_rows"], len(expected))

    def test_ambiguous_or_incomplete_table(self):
        row = self.data[SITE]["rules"][0]
        for rows in ([row, row], [dict(row, name=None)], [dict(row, errorCode=1)]):
            self.data[SITE]["rules"] = rows
            result = self.compare("MANAGED_SITES", site_type="keyword", rule_name="PRIVATE-LABEL")
            self.assertEqual(result["unavailable"], ["rule_matches"])
            self.assertFalse(result["panels"])

    def test_invalid_before_login(self):
        for screen, args in (("MANAGED_SITES", dict(rule_name="missing-type")),
                             ("MANAGED_SITES", dict(site_type="site", rule_name="https://user@example.invalid")),
                             ("MANAGED_SERVICES", dict(port=True, protocol="TCP")),
                             ("MANAGED_SERVICES", dict(port=65536, protocol="UDP")),
                             ("MANAGED_SERVICES", dict(port=100, protocol="UDP", rule_name="x")),
                             ("MANAGED_SERVICES", dict(rule_name="x", lan_ipv4="192.168.1.2")),
                             ("REPORTS", dict(rule_name="x"))):
            reply, = self.launch(MCP, call("read_router_screen", dict(screen=screen, **args)))
            self.assertTrue(reply["isError"])
        self.assertNotEqual(self.launch(["screen", "MANAGED_SERVICES", *ROUTER, "--port", "100"])[0], 0)
        self.assertFalse(self.calls or self.writes)
