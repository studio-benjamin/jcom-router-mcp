"""Exercise both entry points down to urllib without LAN or Keychain access."""
import http.client
import io
import json
import unittest
from unittest.mock import MagicMock, patch

from jcom_router import main
from test_change_contract import DATA, DEV, FORWARD, FWD, IP, MAC, RESERVE

ENABLE = "--enable-experimental-creation"
ROUTER = ["--router", "192.168.1.1"]
CLI = ["apply", "add_static_forward", *ROUTER, "--target", IP, "--external-port", "50000",
       "--internal-port", "50001", "--protocol", "UDP", "--rule-label", "example"]
MCP = ["mcp", *ROUTER, "--keychain-account", "user", "--keychain-service", "test"]
TOOL = "apply_router_creation"


class Entrypoints(unittest.TestCase):
    def launch(self, args, messages=(), reserve=False, failure=None, after=None, post_reply=None, clients=None, reservations=None):
        replies = [{"web_key": "test"}, {"accessToken": "dummy-token"},
                   {"modelName": "HGJ310V4", "software": {"version": "2.1.5"}}, {},
                   DATA["forwarded"], dict(DATA["reservation"], rules=[]) if reserve else DATA["reservation"],
                   DATA["devices"], DATA["upnp"], DATA["lan"]]
        self.calls = []

        def open_mock(req, timeout):
            path = req.full_url.split("/api/v1")[1]
            self.calls.append((req.get_method(), path, json.loads(req.data) if req.data else None))
            response = MagicMock()
            if path.endswith("/logout"):
                value = {}
            elif path == "/service/portTriggering":
                value = {"rules": []}
            elif path == "/service/dmz":
                value = DATA["dmz"]
            elif replies:
                value = replies.pop(0)
            elif reserve and path == "/service/portForwarding":
                value = DATA["forwarded"]
            elif not reserve and path == "/service/reservedIP":
                value = DATA["reservation"] if reservations is None else reservations
            elif path == "/service/upnp/portmapping":
                value = DATA["upnp"]
            elif path == "/network/lan":
                value = DATA["lan"]
            elif path == "/gateway/devices":
                value = DATA["devices"] if clients is None else clients
            elif req.data:
                if failure:
                    response.__enter__.return_value.read.side_effect = failure
                value = {} if post_reply is None else post_reply
            else:
                value = after if after is not None else (
                    DATA["reservation"] if reserve else dict(DATA["forwarded"], rules=[FWD]))
            response.__enter__.return_value.read.return_value = json.dumps(value).encode()
            return response

        stdin = io.StringIO("\n".join(map(json.dumps, messages)))
        stdin.isatty = lambda: True
        stdout = io.StringIO()
        with patch("sys.argv", ["jcom_router.py", *args]), patch("sys.stdin", stdin), \
                patch("sys.stdout", stdout), patch("sys.stderr", io.StringIO()), \
                patch("builtins.input", return_value="user"), patch("getpass.getpass", return_value="dummy"), \
                patch("jcom_router.keychain_password", return_value="dummy"), \
                patch("urllib.request.OpenerDirector.open", side_effect=open_mock):
            code = main()
        output = stdout.getvalue()
        for private in (MAC, DEV["name"], "dummy-token"):
            self.assertNotIn(private, output)
        self.writes = [c for c in self.calls if c[0] == "POST" and c[1].startswith("/service/")]
        if messages:
            return [json.loads(line)["result"] for line in output.splitlines()]
        return code, json.loads(output) if output else None

    def test_cli_defaults_and_partial_flags(self):
        for flags in ([], [ENABLE], ["--confirm"]):
            code, result = self.launch(CLI + flags)
            self.assertEqual((code, result["status"]), (0, "request_draft_only"))
            self.assertEqual(self.writes, [])

    def test_abbreviations_rejected(self):
        for args in (CLI + [ENABLE, "--conf"], MCP + ["--enable-exp"]):
            with self.assertRaises(SystemExit) as err:
                self.launch(args)
            self.assertEqual(err.exception.code, 2)
            self.assertFalse(self.calls)

    def test_new_rule_readback_fields(self):
        reservation = dict(DATA["reservation"]["rules"][0], active=True, deviceName=DEV["name"])
        for reserve, table, row in ((True, "reservation", reservation), (False, "forwarded", FWD)):
            for extra in ({}, {"unexpected": "private-value"}):
                after = dict(DATA[table], rules=[dict(row, id=1, **extra)])
                for interface in ("cli", "mcp"):
                    with self.subTest(table=table, interface=interface, unknown=bool(extra)):
                        if interface == "cli":
                            args = ["apply", "reserve_ip", *ROUTER, "--target", IP] if reserve else CLI
                            code, result = self.launch(args + [ENABLE, "--confirm"], reserve=reserve, after=after)
                            self.assertEqual(code, 1 if extra else 0)
                        else:
                            args = RESERVE if reserve else dict(FORWARD, rule_label="example")
                            reply = self.call(dict(args, confirm=True), reserve=reserve, after=after)
                            result = json.loads(reply["content"][0]["text"])
                        self.assertEqual(len(self.writes), 1)
                        self.assertNotIn("private-value", str(result))
                        self.assertIs(result["settings_match"], not extra)
                        self.assertIs(result["changes_applied"], None if extra else True)
                        if extra:
                            self.assertEqual(result["status"], "write_outcome_uncertain")
                            self.assertEqual(self.calls[-2], ("GET", self.writes[0][1], None))

    def test_cli_forward(self):
        code, result = self.launch(CLI + [ENABLE, "--confirm"])
        self.assertEqual((code, result["status"]), (0, "applied_readback_verified"))
        self.assertEqual(self.writes, [("POST", "/service/portForwarding", FWD)])
        self.assertTrue(result["destination_verified"])
        self.assertEqual(self.calls[-7:-1], [("GET", path, None) for path in
                                            ("/service/portForwarding", "/service/reservedIP", "/gateway/devices",
                                             "/network/lan", "/service/upnp/portmapping", "/service/portTriggering")])

    def test_forward_destination_changed_after_post(self):
        for changes in (dict(clients=[]), dict(clients=[dict(DEV, connected=False)]),
                        dict(reservations=dict(DATA["reservation"], rules=[])),
                        dict(reservations=dict(DATA["reservation"], maxRules=999)),
                        dict(clients=[dict(DEV, id=99)], reservations=dict(DATA["reservation"],
                             rules=[dict(DATA["reservation"]["rules"][0], deviceId=99)]))):
            with self.subTest(fields=list(changes)):
                reply = self.call(dict(FORWARD, confirm=True, rule_label="example"), **changes)
                result = json.loads(reply["content"][0]["text"])
                self.assertEqual(result["status"], "write_outcome_uncertain")
                self.assertTrue(result["settings_match"])
                self.assertFalse(result["destination_verified"])
                self.assertIsNone(result["changes_applied"])
                self.assertNotIn(MAC, str(reply))
                self.assertEqual(self.writes, [("POST", "/service/portForwarding", FWD)])

    def test_cli_reserve_rejects_forward_options(self):
        args = ["apply", "reserve_ip", *ROUTER, "--target", IP, ENABLE, "--confirm"]
        self.assertEqual(self.launch(args + ["--external-port", "50000"]), (1, None))
        self.assertFalse(self.calls)
        self.assertTrue(self.launch(args, reserve=True)[1]["changes_applied"])
        self.assertEqual(len(self.writes), 1)

    def test_cli_truncated_post_then_no_change(self):
        code, result = self.launch(CLI + [ENABLE, "--confirm"],
                                   failure=http.client.IncompleteRead(b""), after=DATA["forwarded"])
        self.assertEqual((code, result["status"]), (1, "write_outcome_uncertain"))
        self.assertFalse(result["post_response_received"])
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.calls[-2], ("GET", "/service/portForwarding", None))

    def call(self, args, enabled=True, **kwargs):
        messages = [{"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                     "params": {"name": TOOL, "arguments": args}}]
        listing, reply = self.launch(MCP + ([ENABLE] if enabled else []), messages, **kwargs)
        names = [tool["name"] for tool in listing["tools"]]
        self.assertEqual(TOOL in names, enabled)
        self.assertNotIn("apply_temporary_port_forward", names)
        return reply

    def test_mcp_gates(self):
        self.assertTrue(self.call(dict(RESERVE, confirm=True), enabled=False)["isError"])
        self.assertFalse(self.calls)
        for args in (RESERVE, dict(RESERVE, confirm=1), dict(RESERVE, confirm="true"),
                     dict(RESERVE, confirm=False), dict(RESERVE, confirm=True, rule_label=None),
                     dict(FORWARD, confirm=True),
                     dict(RESERVE, confirm=True, path="/invalid")):
            self.assertTrue(self.call(args)["isError"])
            self.assertFalse(self.writes)

    def test_cli_lost_response_with_matching_forward(self):
        code, result = self.launch(CLI + [ENABLE, "--confirm"], failure=TimeoutError())
        self.assertEqual((code, result["status"]), (1, "write_outcome_uncertain"))
        self.assertTrue(result["settings_match"])
        self.assertFalse(result["post_response_received"])
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.calls[-2], ("GET", "/service/portForwarding", None))

    def test_mcp_rejected_post_with_matching_reservation(self):
        reply = self.call(dict(RESERVE, confirm=True), reserve=True, post_reply={"success": False})
        result = json.loads(reply["content"][0]["text"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertTrue(result["settings_match"])
        self.assertIsNone(result["changes_applied"])
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.calls[-2], ("GET", "/service/reservedIP", None))

    def test_mcp_reserve(self):
        reply = self.call(dict(RESERVE, confirm=True), reserve=True)
        self.assertTrue(json.loads(reply["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("POST", "/service/reservedIP", {"rule": {
            "macAddress": MAC, "ipAddress": IP, "deviceId": DEV["id"], "deviceName": DEV["name"]}})])
        self.assertEqual(self.calls[-2], ("GET", "/gateway/devices", None))

    def test_mcp_forward_unexpected_readback(self):
        for after in (dict(DATA["forwarded"], rules=[dict(FWD, active=1)]),
                      dict(DATA["forwarded"], maxRules=33, rules=[FWD])):
            reply = self.call(dict(FORWARD, confirm=True, rule_label="example"), after=after)
            result = json.loads(reply["content"][0]["text"])
            self.assertEqual(result["status"], "write_outcome_uncertain")
            self.assertEqual(len(self.writes), 1)
