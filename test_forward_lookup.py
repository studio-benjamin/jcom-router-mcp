"""Static forwarding searches use the existing list endpoint only."""
import json
from unittest.mock import Mock

from inventory import read_screen
from test_existing_change import F, FORWARD, IP, MCP, ROUTER, MockRouterCase, call

ARGS = dict(screen="PORT_FORWARDING", port=50000, protocol="UDP")
CLI = ["screen", "PORT_FORWARDING", *ROUTER, "--port", "50000", "--protocol", "UDP"]


class Tests(MockRouterCase):
    def test_both_directions_and_anonymous_groups(self):
        span = {"start": 49990, "end": 50000}
        self.data[F] = dict(active=True, rules=[
            dict(FORWARD, serviceType="private-label"),
            dict(FORWARD, id=5, active=False, protocol="tcp/udp", externalPort=span, localPort=span),
            dict(FORWARD, id=6, protocol="BOTH", localPort=span, externalPort=51000),
            dict(FORWARD, id=7, protocol="TCP")])
        code, report = self.launch(CLI)
        self.assertEqual(code, 0)
        reply, = self.launch(MCP, call("read_router_screen", ARGS))
        self.assertEqual(report, json.loads(reply["content"][0]["text"]))
        rows = report["panels"]["rule_matches"]["matches"]
        self.assertEqual([(r["rule_id"], r["matched_ranges"]) for r in rows],
                         [(4, ["external"]), (5, ["external", "internal"]), (6, ["internal"])])
        self.assertFalse(rows[1]["enabled"])
        self.assertEqual({r["destination_group"] for r in rows}, {1})
        self.assertNotIn("private-label", str(report))
        self.assertNotIn(IP, str(report))
        self.assertEqual(self.calls.count(("GET", F)), 2)
        self.assertNotIn(("GET", "/gateway/devices"), self.calls)
        self.assertFalse(self.writes)

    def test_no_match_and_unavailable(self):
        self.data[F] = dict(rules=[dict(FORWARD, protocol="TCP")])
        self.assertEqual(self.launch(CLI)[1]["panels"]["rule_matches"]["matches"], [])
        for invalid in (dict(protocol="unknown"), dict(externalPort=True), dict(localPort=None),
                        dict(active=0), dict(errorCode=1)):
            self.data[F] = dict(rules=[FORWARD, dict(FORWARD, **invalid)])
            report = self.launch(CLI)[1]
            self.assertEqual(report["unavailable"], ["portforwarding_list"])
            self.assertFalse(report["panels"])
        self.assertFalse(self.writes)

    def test_bad_arguments_or_firmware_never_query(self):
        request = Mock()
        for args in (dict(ARGS, port=True), dict(ARGS, protocol="BOTH"), dict(ARGS, lan_ipv4=IP),
                     dict(screen="PORT_FORWARDING", port=80)):
            with self.assertRaises(ValueError):
                read_screen(request, firmware="2.1.5", **args)
        self.assertTrue(read_screen(request, firmware="unknown", **ARGS)["unavailable"])
        request.assert_not_called()
