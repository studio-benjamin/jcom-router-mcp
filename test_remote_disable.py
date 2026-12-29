import json

from network_options import DISABLE, describe
from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, approval, call
from test_network_options import OPTIONS, PATH
from test_remote_rules import PATH as ALLOW, RULE, TABLE

FLAG = "--enable-device-action"
CHANGE = {"kind": DISABLE}
ON = dict(OPTIONS, remoteAccess=dict(active=True, port=8443))
DUAL = {k: v for k, v in ON.items() if k not in ("natTcpTimer", "natUdpTimer", "icmpv6Blocking")}
DUAL["secureAccess"] = dict(active=True, port=9443)


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data["/gateway/about"]["serialNo"] = "private-label"
        self.data.update({PATH: ON, ALLOW: TABLE})
        self.after[PATH] = OPTIONS

    def perform(self, change=CHANGE):
        replies = self.launch(MCP + [ENABLE, FLAG, DISABLE], call("preview_router_setting", change),
                              approval(), approval())
        self.assertTrue(replies[2]["isError"])
        for private in (RULE["startIP"], "8443", "9443"):
            self.assertNotIn(private, json.dumps(replies))
        return replies[:2]

    def test_cli_gates(self):
        args = ["apply-setting", DISABLE, *ROUTER]
        for extra in ([], [ENABLE, FLAG, DISABLE]):
            self.assertEqual(self.launch(args + extra)[1]["status"], "preview_only")
        for extra in ([], [FLAG, DISABLE, "--http"], [FLAG, "reboot_router"]):
            self.assertNotEqual(self.launch(args + [ENABLE, "--confirm"] + extra)[0], 0)
        self.assertFalse(self.writes)
        self.assertEqual(self.launch(args + [ENABLE, FLAG, DISABLE, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("PUT", PATH, OPTIONS)])

    def test_both_disabled_and_allow_list_preserved(self):
        self.data[PATH] = DUAL
        body = dict(DUAL, remoteAccess=dict(active=False, port=8443), secureAccess=dict(active=False, port=9443))
        self.after[PATH] = body
        first, reply = self.perform()
        plan = json.loads(first["content"][0]["text"])
        self.assertEqual(plan["expires_in_seconds"], 30)
        self.assertEqual(plan["after_proposed"], dict(remote_access=False, secure_access=False))
        result = json.loads(reply["content"][0]["text"])
        self.assertTrue(result["changes_applied"])
        self.assertFalse(result["external_reachability_tested"])
        self.assertEqual(self.writes, [("PUT", PATH, body)])
        self.assertEqual(self.calls.count(("GET", ALLOW)), 3)

    def test_refuse_unknown_fields_and_activation(self):
        for data in (dict(ON, secureAccess=DUAL["secureAccess"]), dict(ON, unknown=1),
                     dict(DUAL, secureAccess=None), dict(DUAL, remoteAccess=dict(active=True, port=True))):
            self.data[PATH] = data
            self.assertTrue(self.perform()[0]["isError"])
        self.data[PATH] = OPTIONS
        self.assertIn("already_configured", str(self.perform()[0]))
        self.assertTrue(self.perform(dict(CHANGE, active=True))[0]["isError"])
        self.assertFalse(self.writes)

    def test_stale_allow_list(self):
        self.stale[ALLOW] = dict(TABLE, active=True)
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_allow_list_drift(self):
        self.after[ALLOW] = dict(TABLE, rules=[])
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)

    def test_timeout_no_resend(self):
        self.fail_write = True
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.calls.count(("GET", PATH)), 3)

    def test_timer_read_only(self):
        self.assertEqual(describe(ON)["nat_tcp_timer"], 1500)
        self.assertEqual(describe(ON)["nat_udp_timer"], 1500)
        self.assertNotIn("nat_tcp_timer", describe(dict(ON, natTcpTimer=True)))
        self.assertTrue(self.perform(dict(CHANGE, natTcpTimer=100))[0]["isError"])
        self.assertFalse(self.writes)
