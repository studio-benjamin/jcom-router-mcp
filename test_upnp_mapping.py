"""Only mock SSDP and SOAP. Exercise CLI and MCP without router credentials."""
import json
from unittest.mock import patch
from xml.etree.ElementTree import fromstring

from igd import ENV, SERVICES, Fault
from test_existing_change import MockRouterCase, MCP, ROUTER, call

CLI = ["upnp-mapping", *ROUTER, "--protocol", "TCP", "--port", "55000"]
ARGS = {"port": 55000, "protocol": "TCP"}
TOOL = "read_upnp_mapping"


def response(lease="240", extra="", enabled="1"):
    return fromstring(f"""<s:Envelope xmlns:s="{ENV}"><s:Body>
        <u:GetSpecificPortMappingEntryResponse xmlns:u="{SERVICES[0]}">
        <NewInternalClient>192.168.1.2</NewInternalClient><NewInternalPort>5000</NewInternalPort>
        <NewPortMappingDescription>hidden-text</NewPortMappingDescription>
        <NewLeaseDuration>{lease}</NewLeaseDuration><NewEnabled>{enabled}</NewEnabled>{extra}
        </u:GetSpecificPortMappingEntryResponse></s:Body></s:Envelope>""")


class MappingTests(MockRouterCase):
    def setUp(self):
        super().setUp()
        discovery = patch("igd.IGD.discover", return_value=("192.168.1.2", SERVICES[0], "mock"))
        send = patch("igd.IGD.send")
        self.discovery, self.send = discovery.start(), send.start()
        self.addCleanup(discovery.stop)
        self.addCleanup(send.stop)

    def test_cli_and_mcp_same_read_only_result(self):
        self.send.return_value = response()
        code, result = self.launch(CLI)
        self.assertEqual(code, 0)
        listing, reply = self.launch(MCP, {"jsonrpc": "2.0", "method": "tools/list"}, call(TOOL, ARGS))
        tools = {t["name"]: t for t in listing["tools"]}
        self.assertTrue(tools[TOOL]["annotations"]["readOnlyHint"])
        self.assertNotIn("apply_temporary_port_forward", tools)
        self.assertEqual(json.loads(reply["content"][0]["text"]), result)
        self.assertFalse(result["matches_tool_label"])
        self.assertEqual(result["reported_lease_seconds"], 240)
        self.assertTrue(result["enabled"] and result["targets_this_host"])
        self.assertFalse(result["reports_permanent"] or result["changes_applied"])
        self.assertNotIn("hidden-text", str(result))
        self.assertNotIn("192.168.", str(result))
        self.assertEqual(self.send.call_count, 2)
        for invocation in self.send.call_args_list:
            self.assertEqual(invocation.args, ("GetSpecificPortMappingEntry",
                             {"NewRemoteHost": "", "NewExternalPort": 55000, "NewProtocol": "TCP"}))
        self.assertFalse(self.calls)

    def test_label_match_is_independent_of_client(self):
        self.discovery.return_value = ("192.168.1.3", SERVICES[0], "mock")
        entry = response()
        entry[0][0].find("NewPortMappingDescription").text = "jcom-router-mcp-TCP-55000"
        self.send.return_value = entry
        _, result = self.launch(CLI)
        reply, = self.launch(MCP, call(TOOL, ARGS))
        self.assertEqual(json.loads(reply["content"][0]["text"]), result)
        self.assertTrue(result["matches_tool_label"])
        self.assertFalse(result["targets_this_host"])
        self.assertNotIn("jcom-router-mcp-TCP", str(result))

    def test_permanent_disabled_other_device(self):
        self.discovery.return_value = ("192.168.1.3", SERVICES[0], "mock")
        self.send.return_value = response("0", enabled="false")
        _, result = self.launch(CLI)
        self.assertTrue(result["reports_permanent"])
        self.assertFalse(result["targets_this_host"] or result["enabled"])
        self.send.assert_called_once()

    def test_missing_only_on_714(self):
        self.send.side_effect = [Fault(714), Fault(501)]
        self.assertFalse(self.launch(CLI)[1]["mapping_exists"])
        self.assertEqual(self.launch(CLI)[0], 1)
        self.assertEqual(self.send.call_count, 2)

    def test_unknown_is_not_absent(self):
        for invalid in (response("-1"), response("4294967296"), response(enabled="unknown"),
                        response(extra="<NewLeaseDuration>0</NewLeaseDuration>"), fromstring("<m/>")):
            self.send.return_value = invalid
            self.assertTrue(self.launch(MCP, call(TOOL, ARGS))[0]["isError"])
        self.assertEqual(self.send.call_count, 5)

    def test_bad_input_rejected_before_discovery(self):
        for args in ({}, dict(ARGS, port=True), dict(ARGS, protocol="BOTH"), dict(ARGS, confirm=True)):
            self.assertTrue(self.launch(MCP, call(TOOL, args))[0]["isError"])
        self.assertEqual(self.launch(CLI[:-1] + ["65536"])[0], 1)
        self.discovery.assert_not_called()
