"""Only mock SSDP and SOAP. Exercise CLI and MCP without router credentials."""
import io
import json
from urllib.error import HTTPError
from unittest.mock import patch
from xml.etree.ElementTree import fromstring, tostring

from igd import ENV, SERVICES, Fault
from test_existing_change import MockRouterCase, MCP, ROUTER, TICKET, call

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


ADD = ["apply-upnp", "add", *CLI[1:], "--internal-port", "5000", "--seconds", "300"]
REMOVE = ["apply-upnp", "remove", *CLI[1:]]
FLAGS = ["--enable-temporary-forwarding", "--confirm"]


def own(lease="240"):
    entry = response(lease)
    entry[0][0].find("NewPortMappingDescription").text = "jcom-router-mcp-TCP-55000"
    return entry


def ack(action):
    return fromstring(f'<s:Envelope xmlns:s="{ENV}"><s:Body><u:{action}Response xmlns:u="{SERVICES[0]}"/>'
                      '</s:Body></s:Envelope>')


class TemporaryTests(MockRouterCase):
    def setUp(self):
        super().setUp()
        discovery = patch("igd.IGD.discover", return_value=("192.168.1.2", SERVICES[0], "mock"))
        send = patch("igd.IGD.send")
        self.discovery, self.send = discovery.start(), send.start()
        self.addCleanup(discovery.stop)
        self.addCleanup(send.stop)

    def actions(self):
        return [c.args[0] for c in self.send.call_args_list]

    def test_dry_run(self):
        for args, entry in ((ADD, Fault(714)), (REMOVE, own())):
            for command in (args, args + FLAGS[:1], args + FLAGS[1:], ["preview-upnp", *args[1:], *FLAGS]):
                self.send.side_effect = [entry]
                code, value = self.launch(command)
                self.assertEqual((code, value["status"]), (0, "preview_only"))
                self.assertFalse(value["write_attempted"])
                self.assertNotIn("192.168.", str(value))
        self.assertEqual(self.actions(), ["GetSpecificPortMappingEntry"] * 8)
        self.assertFalse(self.calls)

    def test_add_and_verify(self):
        self.send.side_effect = [Fault(714), Fault(714), ack("AddPortMapping"), own()]
        code, result = self.launch(ADD + FLAGS)
        self.assertEqual(code, 0)
        self.assertTrue(result["verified"])
        self.assertEqual(self.actions(), ["GetSpecificPortMappingEntry"] * 2 +
                         ["AddPortMapping", "GetSpecificPortMappingEntry"])
        self.assertIn(("GET", "/gateway/about"), self.calls)

    def test_remove_countdown(self):
        self.send.side_effect = [own(), own("230"), ack("DeletePortMapping"), Fault(714)]
        code, result = self.launch(REMOVE + FLAGS)
        self.assertEqual(code, 0)
        self.assertFalse(result["mapping_exists"])
        self.assertEqual(self.actions().count("DeletePortMapping"), 1)

    def test_changed_before_apply(self):
        changed = own()
        changed[0][0].find("NewInternalPort").text = "5001"
        for args, first, second in ((ADD, Fault(714), own()), (REMOVE, own(), changed),
                                    (REMOVE, own(), own("300")), (REMOVE, own(), response()),
                                    (REMOVE, own(), own("0")), (REMOVE, own(), Fault(714))):
            self.send.side_effect = [first, second]
            self.assertEqual(self.launch(args + FLAGS)[0], 1)
        self.assertEqual(set(self.actions()), {"GetSpecificPortMappingEntry"})

    def test_cancel_and_read_only(self):
        self.send.side_effect = [Fault(714), own()]
        self.assertEqual(self.launch(ADD + FLAGS, answer="cancel")[0], 1)
        self.data["/gateway/users/login"]["readOnly"] = True
        self.assertEqual(self.launch(REMOVE + FLAGS)[0], 1)
        self.assertEqual(self.actions(), ["GetSpecificPortMappingEntry"] * 2)

    def test_invalid_before_discovery(self):
        for args in (REMOVE + ["--seconds", "60"], ADD[:-2], ADD[:-1] + ["3601"], REMOVE[:-1] + ["80"]):
            self.assertEqual(self.launch(args + FLAGS)[0], 1)
        self.discovery.assert_not_called()

    def test_mcp_add_uses_same_admin_gate(self):
        change = dict(ARGS, operation="add", internal_port=5000, seconds=300)
        preview = call("preview_upnp_change", change)
        msg = call("apply_temporary_port_forward", dict(preview_id=TICKET, confirm=True))
        self.send.side_effect = [Fault(714), Fault(714), ack("AddPortMapping"), own()]
        self.assertTrue(self.launch(MCP + FLAGS[:1] + ["--http"], msg)[0]["isError"])
        self.assertFalse(self.calls)
        first, result, replay = self.launch(MCP + FLAGS[:1], preview, msg, msg)
        self.assertEqual(json.loads(first["content"][0]["text"])["preview_id"], TICKET)
        self.assertTrue(json.loads(result["content"][0]["text"])["verified"])
        self.assertTrue(replay["isError"])
        self.assertEqual(self.actions().count("AddPortMapping"), 1)

    def test_mcp_preview_without_opt_in_matches_cli(self):
        self.send.side_effect = [own(), own()]
        _, cli = self.launch(["preview-upnp", *REMOVE[1:]])
        msg = call("preview_upnp_change", dict(ARGS, operation="remove"))
        result, = self.launch(MCP, msg)
        self.assertEqual(json.loads(result["content"][0]["text"]), cli)
        self.assertNotIn("preview_id", str(result))
        self.assertFalse(self.calls)

    def test_mcp_remove_and_stale_target(self):
        preview = call("preview_upnp_change", dict(ARGS, operation="remove"))
        apply = call("remove_own_port_forward", dict(preview_id=TICKET, confirm=True))
        self.send.side_effect = [own(), own("250"), own(), own("230"), ack("DeletePortMapping"), Fault(714)]
        _, stale, _, result = self.launch(MCP + FLAGS[:1], preview, apply, preview, apply)
        self.assertTrue(stale["isError"])
        self.assertTrue(json.loads(result["content"][0]["text"])["verified"])
        self.assertEqual(self.actions().count("DeletePortMapping"), 1)

    def test_mcp_rejects_retarget_and_consumes_ticket(self):
        preview = call("preview_upnp_change", dict(ARGS, operation="remove"))
        valid = dict(preview_id=TICKET, confirm=True)
        remove = call("remove_own_port_forward", valid)
        for bad in (call("apply_temporary_port_forward", valid),
                    call("remove_own_port_forward", dict(valid, port=55001)),
                    call("remove_own_port_forward", dict(valid, confirm=1)),
                    call("remove_own_port_forward", dict(valid, preview_id="x" * 32)),
                    call("preview_upnp_change", dict(ARGS, operation="add"))):
            self.send.side_effect = [own()]
            _, error, replay = self.launch(MCP + FLAGS[:1], preview, bad, remove)
            self.assertTrue(error["isError"] and replay["isError"])
        self.assertFalse(self.calls)
        self.assertEqual(self.actions(), ["GetSpecificPortMappingEntry"] * 5)

    def test_cli_gateway_change_stops_before_write(self):
        original = ("192.168.1.2", SERVICES[0], "mock")
        for changed in (("192.168.1.3", SERVICES[0], "mock"),
                        ("192.168.1.2", SERVICES[1], "mock"),
                        ("192.168.1.2", SERVICES[0], "other")):
            for args, entry in ((ADD, Fault(714)), (REMOVE, own())):
                self.discovery.side_effect = [original, changed]
                self.send.side_effect = [entry]
                self.assertEqual(self.launch(args + FLAGS)[0], 1)
        self.assertEqual(self.actions(), ["GetSpecificPortMappingEntry"] * 6)

    def test_cli_expiry_during_confirmation_and_recheck(self):
        for times in ([0, 60], [0, 5, 60], [0, 5, 59, 60]):
            for args, entries in ((ADD, [Fault(714), Fault(714)]), (REMOVE, [own(), own("220")])):
                self.send.reset_mock()
                self.send.side_effect = entries
                with patch("jcom_router.time.monotonic", side_effect=times):
                    self.assertEqual(self.launch(args + FLAGS)[0], 1)
                self.assertEqual(self.actions(), ["GetSpecificPortMappingEntry"] * (2 if len(times) == 4 else 1))

    def test_mcp_gateway_changed(self):
        self.discovery.side_effect = [("192.168.1.2", SERVICES[0], "mock"),
                                      ("192.168.1.2", SERVICES[0], "other")]
        self.send.side_effect = [own()]
        preview = call("preview_upnp_change", dict(ARGS, operation="remove"))
        apply = call("remove_own_port_forward", dict(preview_id=TICKET, confirm=True))
        _, result = self.launch(MCP + FLAGS[:1], preview, apply)
        self.assertTrue(result["isError"])
        self.assertEqual(self.actions(), ["GetSpecificPortMappingEntry"])

    def test_mcp_expiry_during_recheck(self):
        self.send.side_effect = [own(), own("220")]
        preview = call("preview_upnp_change", dict(ARGS, operation="remove"))
        apply = call("remove_own_port_forward", dict(preview_id=TICKET, confirm=True))
        with patch("existing_change.time.monotonic", side_effect=[0, 59, 60]):
            _, result = self.launch(MCP + FLAGS[:1], preview, apply)
        self.assertTrue(result["isError"])
        self.assertEqual(self.actions(), ["GetSpecificPortMappingEntry"] * 2)

    def test_wrong_version_never_writes(self):
        self.data["/gateway/about"]["software"]["version"] = "other"
        self.send.side_effect = [own()]
        self.assertEqual(self.launch(REMOVE + FLAGS)[0], 1)
        self.assertEqual(self.actions(), ["GetSpecificPortMappingEntry"])

    def test_mcp_no_confirm_no_auth_or_discovery(self):
        for name in ("apply_temporary_port_forward", "remove_own_port_forward"):
            result, = self.launch(MCP + FLAGS[:1], call(name, ARGS))
            self.assertTrue(result["isError"])
        self.assertFalse(self.calls)
        self.discovery.assert_not_called()


class SoapTransportTests(MockRouterCase):
    control = "http://gateway.invalid/control"
    lookup = "GetSpecificPortMappingEntry"

    def transport(self, req, timeout):
        if req.full_url != self.control:
            return super().transport(req, timeout)
        self.assertEqual(req.get_method(), "POST")
        self.assertFalse(req.has_header("Access-token"))
        self.assertFalse(req.has_header("Cookie"))
        op, = fromstring(req.data).find(f"{{{ENV}}}Body")
        action = op.tag.split("}")[-1]
        self.assertEqual(op.tag, f"{{{SERVICES[0]}}}{action}")
        self.assertEqual(req.get_header("Soapaction"), f'"{SERVICES[0]}#{action}"')
        self.actions.append(action)
        fields = dict(NewRemoteHost=None, NewExternalPort="55000", NewProtocol="TCP")
        if action == "AddPortMapping":
            fields.update(NewInternalClient="192.168.1.2", NewInternalPort="5000", NewEnabled="1",
                          NewPortMappingDescription="jcom-router-mcp-TCP-55000", NewLeaseDuration="300")
        self.assertCountEqual([(child.tag, child.text) for child in op], fields.items())
        if action != self.lookup:
            self.present = action == "AddPortMapping"
            if self.timeout:
                raise TimeoutError()
            return io.BytesIO(tostring(ack(action)))
        if self.present:
            return io.BytesIO(tostring(own()))
        fault = (f'<s:Envelope xmlns:s="{ENV}"><s:Body><s:Fault><detail>'
                 '<UPnPError xmlns="urn:schemas-upnp-org:control-1-0"><errorCode>714</errorCode>'
                 '</UPnPError></detail></s:Fault></s:Body></s:Envelope>')
        raise HTTPError(self.control, 500, "Fault", {}, io.BytesIO(fault.encode()))

    def test_soap_round_trip_and_lost_ack(self):
        for command, action, tool in ((ADD, "AddPortMapping", "apply_temporary_port_forward"),
                                      (REMOVE, "DeletePortMapping", "remove_own_port_forward")):
            change = dict(ARGS, operation=command[1])
            if command == ADD:
                change.update(internal_port=5000, seconds=300)
            for mcp in (False, True):
                for lost in (False, True):
                    with self.subTest(action=action, mcp=mcp, lost=lost), patch(
                            "igd.IGD.discover", return_value=("192.168.1.2", SERVICES[0], self.control)):
                        self.actions, self.present, self.timeout = [], command == REMOVE, lost
                        if mcp:
                            apply = call(tool, dict(preview_id=TICKET, confirm=True))
                            _, result, replay = self.launch(MCP + FLAGS[:1], call("preview_upnp_change", change),
                                                            apply, apply)
                            self.assertTrue(replay["isError"])
                            self.assertEqual(result.get("isError", False), lost)
                            if not lost:
                                self.assertTrue(json.loads(result["content"][0]["text"])["verified"])
                        else:
                            code, result = self.launch(command + FLAGS)
                            self.assertEqual(code != 0, lost)
                            if not lost:
                                self.assertTrue(result["verified"])
                        self.assertEqual(self.actions, [self.lookup, self.lookup, action, self.lookup])
                        self.assertFalse(self.writes)
