import json

from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, approval, call
from test_network_options import PATH, OPTIONS

TCP = "set_nat_tcp_timer_1500"
UDP = "set_nat_udp_timer_1500"
FLAG = "--enable-device-action"
CURRENT = dict(OPTIONS, natTcpTimer=900, natUdpTimer=1200)


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data["/gateway/about"]["serialNo"] = "private-label"
        self.data[PATH] = CURRENT
        self.after[PATH] = dict(CURRENT, natUdpTimer=1500)

    def perform(self, **extra):
        preview = call("preview_router_setting", dict(kind=UDP, **extra))
        first, reply, replay = self.launch(MCP + [ENABLE, FLAG, UDP], preview, approval(), approval())
        self.assertTrue(replay["isError"])
        self.assertNotIn("8443", str((first, reply)))
        return first, reply

    def test_cli_tcp(self):
        args = ["apply-setting", TCP, *ROUTER]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        for flags in ([], [FLAG, UDP], [FLAG, TCP, "--http"]):
            self.assertNotEqual(self.launch(args + [ENABLE, "--confirm", *flags])[0], 0)
        self.assertFalse(self.writes)
        self.after[PATH] = dict(CURRENT, natTcpTimer=1500)
        self.assertEqual(self.launch(args + [ENABLE, FLAG, TCP, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("PUT", PATH, dict(CURRENT, natTcpTimer=1500))])

    def test_udp_only(self):
        first, reply = self.perform()
        preview = json.loads(first["content"][0]["text"])
        self.assertEqual(preview["expires_in_seconds"], 30)
        self.assertEqual(preview["after_proposed"], dict(nat_tcp_timer=900, nat_udp_timer=1500))
        self.assertIn("applied_readback_verified", str(reply))
        self.assertEqual(self.calls.count(("GET", PATH)), 3)
        self.assertEqual(self.writes, [("PUT", PATH, dict(CURRENT, natUdpTimer=1500))])

    def test_reject_partial_or_extra(self):
        self.assertTrue(self.perform(active=True)[0]["isError"])
        self.assertTrue(self.perform(nat_udp_timer=999)[0]["isError"])
        partial = CURRENT.copy()
        del partial["natTcpTimer"]
        for data in (partial, dict(CURRENT, natTcpTimer=True), dict(CURRENT, unknown=1)):
            self.data[PATH] = data
            self.assertTrue(self.perform()[0]["isError"])
        self.data[PATH] = OPTIONS
        self.assertIn("already_configured", str(self.perform()[0]))
        self.assertFalse(self.writes)

    def test_preflight_drift(self):
        self.stale[PATH] = dict(CURRENT, multicast=True)
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_readback_drift(self):
        self.after[PATH]["natTcpTimer"] = 1500
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)

    def test_lost_response_matching_readback(self):
        self.fail_write = True
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(self.calls.count(("GET", PATH)), 3)
        self.assertEqual(len(self.writes), 1)
