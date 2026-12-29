import json
from unittest.mock import Mock

from inventory import coverage, read_panel
from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, preview, approval

PATH = "/service/alg"
SIP = dict(id=0, displayName="private-label", serviceCode="sip", active=True)
FTP = dict(id=1, displayName="FTP", serviceCode="ftp", active=False)
CHANGE = dict(kind="set_alg", service="sip", active=False)
EXPECTED = [dict(SIP, active=False), FTP]


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[PATH] = [SIP, FTP]

    def test_service_summary(self):
        result = read_panel(Mock(return_value=self.data[PATH]), "alg_get")
        self.assertEqual(result["settings"], {"sip": True, "ftp": False})
        self.assertNotIn("private-label", json.dumps(result))
        operations = coverage("service")["operations"]
        self.assertEqual([r["status"] for r in operations if r["name"] == "alg_update"], ["experimental_change"])

    def test_mcp_full_array(self):
        self.verify(CHANGE, "PUT", PATH, EXPECTED, PATH, EXPECTED)
        self.assertEqual(self.calls.count(("GET", PATH)), 3)

    def test_cli(self):
        args = ["apply-setting", "set_alg", *ROUTER, "--service", "sip", "--active", "off"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.after[PATH] = EXPECTED
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["changes_applied"])
        self.assertEqual(self.writes, [("PUT", PATH, EXPECTED)])

    def test_reject_unrecognized_data(self):
        for data in ([FTP], [SIP, SIP], [SIP, dict(FTP, id=0)], [dict(SIP, active=1)],
                     [dict(SIP, extra=True)], [SIP, dict(FTP, serviceCode="unknown")], {}):
            self.data[PATH] = data
            first, last = self.launch(MCP + [ENABLE], preview(CHANGE), approval())
            self.assertTrue(first["isError"] and last["isError"])
        self.assertFalse(self.writes)

    def test_noop_and_invalid(self):
        first, last = self.launch(MCP + [ENABLE], preview(dict(CHANGE, active=True)), approval())
        self.assertEqual(json.loads(first["content"][0]["text"])["status"], "already_configured")
        self.assertTrue(last["isError"])
        for change in (dict(CHANGE, active=0), dict(CHANGE, service="other"), dict(CHANGE, id=0)):
            self.assertTrue(self.launch(MCP, preview(change))[0]["isError"])
        self.assertFalse(self.writes)

    def test_preflight_drift(self):
        self.stale[PATH] = [SIP, dict(FTP, active=True)]
        self.assertTrue(self.apply(CHANGE)["isError"])
        self.assertFalse(self.writes)

    def test_readback_drift_no_retry(self):
        self.fail_write = True
        self.after[PATH] = [EXPECTED[0], dict(FTP, active=True)]
        result = json.loads(self.apply(CHANGE)["content"][0]["text"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertEqual(self.writes, [("PUT", PATH, EXPECTED)])
