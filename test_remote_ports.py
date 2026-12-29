import json

from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, approval, call
from test_remote_disable import FLAG, DUAL, ON, ALLOW, PATH, RULE, TABLE, OPTIONS
from test_port_trigger import PATH as TRIGGERS, STATIC, UPNP, ROW

REMOTE = "set_remote_management_port"
SECURE = "set_secure_management_port"
CHANGE = dict(kind=SECURE, management_port=10443)
UPDATED = dict(DUAL, secureAccess=dict(active=True, port=10443))


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data["/gateway/about"]["serialNo"] = "private-label"
        self.data.update({PATH: DUAL, ALLOW: TABLE})
        self.after[PATH] = UPDATED

    def perform(self, change=CHANGE):
        results = self.launch(MCP + [ENABLE, FLAG, change["kind"]],
                              call("preview_router_setting", change), approval(), approval())
        self.assertTrue(results[2]["isError"])
        for private in (RULE["startIP"], "8443", "9443"):
            self.assertNotIn(private, json.dumps(results))
        return results[:2]

    def test_management_port_client_parity(self):
        self.check_setting_parity(CHANGE, PATH, UPDATED, device_action=True)
        self.writes.clear()
        self.data[PATH] = ON
        self.check_setting_parity(dict(kind=REMOTE, management_port=49151), PATH,
                                  dict(ON, remoteAccess=dict(active=True, port=49151)), device_action=True)

    def test_only_secure_port(self):
        first, reply = self.perform()
        plan = json.loads(first["content"][0]["text"])
        self.assertEqual(plan["expires_in_seconds"], 30)
        self.assertEqual(plan["after_proposed"]["management_port"], 10443)
        self.assertIn("applied_readback_verified", str(reply))
        self.assertEqual(self.writes, [("PUT", PATH, UPDATED)])
        for path in (STATIC, UPNP, TRIGGERS, ALLOW, PATH):
            self.assertEqual(self.calls.count(("GET", path)), 3)

    def test_cli_gates_and_single_form(self):
        self.data[PATH] = ON
        body = dict(ON, remoteAccess=dict(active=True, port=49151))
        self.after[PATH] = body
        args = ["apply-setting", REMOTE, *ROUTER, "--management-port", "49151"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        for extra in ([], [FLAG, SECURE], [FLAG, REMOTE, "--http"]):
            self.assertNotEqual(self.launch(args + [ENABLE, "--confirm"] + extra)[0], 0)
        self.assertFalse(self.writes)
        self.assertEqual(self.launch(args + [ENABLE, FLAG, REMOTE, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("PUT", PATH, body)])

    def test_refuse_invalid_or_conflicting(self):
        for port in (False, 1024, 49152, "10500", 8443):
            self.assertTrue(self.perform(dict(CHANGE, management_port=port))[0]["isError"])
        self.assertTrue(self.perform(dict(CHANGE, active=True))[0]["isError"])
        self.assertFalse(self.writes)

    def test_never_enable_or_expand_access(self):
        for data in (ON, OPTIONS, dict(DUAL, secureAccess=dict(active=False, port=9443))):
            self.data[PATH] = data
            self.assertTrue(self.perform()[0]["isError"])
        self.data[PATH] = DUAL
        for allowed in (dict(TABLE, active=True), dict(TABLE, rules=[])):
            self.data[ALLOW] = allowed
            self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_forwarding_conflicts(self):
        rule = dict(externalPort=dict(start=10442, end=10443), protocol="TCP/UDP")
        trigger = dict(ROW, forwarded=dict(startRange=10443, endRange=10444, protocol="tcp"))
        for path, value in ((STATIC, dict(rules=[rule])), (UPNP, [rule]), (TRIGGERS, dict(rules=[trigger])),
                            (STATIC, dict(success=False, rules=[])), (TRIGGERS, dict(error=True, rules=[]))):
            old, self.data[path] = self.data[path], value
            self.assertTrue(self.perform()[0]["isError"])
            self.data[path] = old
        self.assertFalse(self.writes)

    def test_new_mapping_before_send(self):
        self.stale[UPNP] = [dict(externalPort=10443, protocol="TCP")]
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_other_table_changed_after_send(self):
        self.after[TRIGGERS] = dict(rules=[ROW])
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)

    def test_timeout_no_resend(self):
        self.fail_write = True
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)
