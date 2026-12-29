"""Exercise real CLI, MCP and request construction with urllib intercepted."""
import io
import json
import unittest
from unittest.mock import patch

from jcom_router import METHODS, main
from test_change_contract import DATA, DEV, FWD, IP, MAC, RES
from test_previews import SCHEDULE, EDIT, MOVE

ENABLE = "--enable-experimental-changes"
ROUTER = ["--router", "192.168.1.1"]
MCP = ["mcp", *ROUTER, "--keychain-account", "user", "--keychain-service", "test"]
CLI = ["apply-setting", "upnp", *ROUTER, "--active", "on"]
TICKET = "a" * 32
F = "/service/portForwarding"
R = "/service/reservedIP"
U = "/service/upnp"
S = "/gateway/reboot"
FORWARD = dict(FWD, id=4)
RESERVATION = dict(RES, id=7)
UPNP = {"kind": "upnp", "active": True}
DELETE_F = dict(kind="delete_forward", lan_ipv4=IP, external_port=50000, protocol="UDP")
DELETE_R = dict(kind="delete_reservation", lan_ipv4=IP)


def call(name, args):
    return {"jsonrpc": "2.0", "method": "tools/call", "params": {"name": name, "arguments": args}}


def approval(**kwargs):
    return call("apply_existing_change", dict({"confirm": True, "preview_id": TICKET}, **kwargs))


def preview(change):
    return call("preview_router_setting" if "active" in change else "preview_existing_rule", change)


class MockRouterCase(unittest.TestCase):
    def setUp(self):
        self.data = {
            "/gateway/users/login/auth": {"web_key": "dummy"},
            "/gateway/users/login": {"accessToken": "fake-token"},
            "/gateway/about": {"modelName": "HGJ310V4", "software": {"version": "2.1.5"}},
            "/service/portTriggering": {"rules": []}, "/service/dmz": {"active": False},
            "/network/wan": {}, "/network/lan": DATA["lan"], "/gateway/devices": DATA["devices"],
            "/gateway/users/logout": {}, "/service/upnp/portmapping": [],
            F: dict(DATA["forwarded"], rules=[]), R: dict(DATA["reservation"], rules=[RESERVATION]),
            U: {"active": False}, S: {"active": False, "day": ["wed"], "startTime": "03:00"}}
        self.calls = []
        self.writes = []
        self.after = {}
        self.stale = {}
        self.fail_write = False

    def transport(self, req, timeout):
        path = req.full_url.split("/api/v1")[1]
        method = req.get_method()
        self.calls.append((method, path))
        if method != "GET" and not path.startswith("/gateway/users/"):
            self.assertEqual(req.get_header("Access-token"), "fake-token")
            self.writes.append((method, path, json.loads(req.data)))
            if self.fail_write:
                raise TimeoutError()
            return io.BytesIO(b"{}")
        if self.writes and path in self.after:
            value = self.after[path]
            if value is None:
                raise TimeoutError()
        elif self.calls.count(("GET", path)) > 1 and path in self.stale:
            value = self.stale[path]
        else:
            value = self.data[path]
        return io.BytesIO(json.dumps(value).encode())

    def launch(self, args, *messages, answer="APPLY", keychain=None):
        stdin = io.StringIO("\n".join(json.dumps(dict(m, id=i)) for i, m in enumerate(messages)))
        stdin.isatty = lambda: True
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch("sys.argv", ["jcom_router.py", *args]), patch("sys.stdin", stdin), \
                patch("sys.stdout", stdout), patch("sys.stderr", stderr), \
                patch("builtins.input", side_effect=["user", answer]), \
                patch("getpass.getpass", return_value="dummy"), \
                patch("jcom_router.keychain_password", return_value="dummy", side_effect=keychain), \
                patch("existing_change.secrets.token_hex", return_value=TICKET), \
                patch("urllib.request.OpenerDirector.open", side_effect=self.transport):
            code = main()
        for private in (MAC, DEV["name"], "fake-token", "private-label"):
            self.assertNotIn(private, stdout.getvalue() + stderr.getvalue())
        if messages:
            return [json.loads(line)["result"] for line in stdout.getvalue().splitlines()]
        return code, json.loads(stdout.getvalue() or "null")

    def check_setting_parity(self, change, path, expected, *, device_action=False):
        """Require one identical PUT and verified readback through each client."""
        args = MCP + [ENABLE]
        if device_action:
            args.extend(["--enable-device-action", change["kind"]])
        self.after[path] = expected
        first, last, replay = self.launch(args, call("preview_router_setting", change), approval(), approval())
        self.assertEqual(json.loads(first["content"][0]["text"])["status"], "preview_only")
        self.assertEqual(json.loads(last["content"][0]["text"])["status"], "applied_readback_verified")
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("PUT", path, expected)])
        self.check_cli(change, device_action=device_action)

    def check_mcp(self, change, *, device_action=False, status="applied_readback_verified"):
        """Repeat a CLI fixture in a fresh mock session, including a rejected replay."""
        previous, expected = self.calls, self.writes
        self.assertEqual(len(expected), 1)
        self.calls, self.writes = [], []
        try:
            args = MCP + [ENABLE]
            if device_action:
                args.extend(["--enable-device-action", change["kind"]])
            tool = "preview_existing_rule" if change["kind"] in METHODS else "preview_router_setting"
            first, last, replay = self.launch(args, call(tool, change), approval(), approval())
            self.assertEqual(json.loads(first["content"][0]["text"])["status"], "preview_only")
            self.assertEqual(json.loads(last["content"][0]["text"])["status"], status)
            self.assertTrue(replay["isError"])
            self.assertEqual(self.writes, expected)
        finally:
            self.calls, self.writes = previous, expected

    def check_cli(self, change, *, device_action=False, status="applied_readback_verified"):
        """Replay one successful MCP fixture through the CLI with fresh transport logs."""
        expected = self.writes
        self.assertEqual(len(expected), 1)
        args = ["apply-rule" if change["kind"] in METHODS else "apply-setting", change["kind"], *ROUTER]
        for field, value in change.items():
            if field == "kind":
                continue
            args.append("--target" if field == "lan_ipv4" else "--" + field.replace("_", "-"))
            if type(value) is bool:
                args.append("on" if value else "off")
            elif isinstance(value, list):
                args.extend(value)
            else:
                args.append(str(value))
        if device_action:
            args.extend(["--enable-device-action", change["kind"]])
        previous = self.calls
        self.calls, self.writes = [], []
        try:
            code, draft = self.launch(args)
            self.assertEqual(code, 0)
            self.assertEqual(draft["status"], "preview_only")
            self.assertFalse(self.writes)
            code, result = self.launch(args + [ENABLE, "--confirm"])
            self.assertEqual(code, 0)
            self.assertEqual(result["status"], status)
            self.assertEqual(self.writes, expected)
        finally:
            self.calls, self.writes = previous, expected

    def apply(self, change):
        first, second = self.launch(MCP + [ENABLE], preview(change), approval())
        self.assertEqual(json.loads(first["content"][0]["text"])["preview_id"], TICKET)
        return second

    def verify(self, change, method, path, body, read_path, after):
        self.after[read_path] = after
        result = json.loads(self.apply(change)["content"][0]["text"])
        self.assertEqual(result["status"], "applied_readback_verified")
        self.assertFalse(result["write_verified_on_device"])
        self.assertEqual(self.writes, [(method, path, body)])
        if change["kind"] in ("trust_managed_site", "trust_managed_service"):
            self.assertEqual(self.calls[-3:-1], [("GET", read_path), ("GET", "/gateway/devices")])
        elif read_path == F and change["kind"] not in ("disable_forward", "delete_forward"):
            self.assertEqual(self.calls[-7:-1], [("GET", path) for path in (
                F, R, "/gateway/devices", "/network/lan", "/service/upnp/portmapping", "/service/portTriggering")])
        elif read_path == R and change["kind"] in ("edit_reservation", "delete_reservation"):
            self.assertEqual(self.calls[-3:-1], [("GET", R), ("GET", "/service/dmz")])
        else:
            self.assertEqual(self.calls[-2], ("GET", read_path))


class Tests(MockRouterCase):
    def test_edit_forward(self):
        old = dict(FORWARD, serviceType="private-label")
        self.data[F]["rules"] = [old]
        updated = dict(old, localPort={"start": 50002, "end": 50002})
        self.verify(EDIT, "PUT", F + "/4", updated, F, dict(self.data[F], rules=[updated]))
        self.check_cli(EDIT)

    def test_delete_forward(self):
        self.data[F]["rules"] = [FORWARD]
        self.verify(DELETE_F, "POST", F + "/4", {}, F, dict(self.data[F], rules=[]))

    def test_move(self):
        updated = dict(RESERVATION, ipAddress=MOVE["new_lan_ipv4"])
        body = dict(RES, ipAddress=MOVE["new_lan_ipv4"], deviceName=DEV["name"])
        self.verify(MOVE, "PUT", R + "/7", body, R, dict(self.data[R], rules=[updated]))
        self.check_cli(MOVE)

    def test_reservation_dmz_dependency(self):
        for change, destination in ((MOVE, IP), (MOVE, MOVE["new_lan_ipv4"]), (DELETE_R, IP)):
            self.data["/service/dmz"] = dict(active=True, destination=destination)
            first, last = self.launch(MCP + [ENABLE], preview(change), approval())
            self.assertIn("review", str(first))
            self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_cli_reservation_rejects_unknown_dmz(self):
        self.data["/service/dmz"] = dict(active=True, destination="private-label")
        code, result = self.launch(["apply-rule", "delete_reservation", *ROUTER, "--target", IP, ENABLE, "--confirm"])
        self.assertEqual((code, result["status"]), (1, "review"))
        self.assertNotIn("private-label", str(result))
        self.assertFalse(self.writes)

    def test_dmz_changed_before_reservation_approval(self):
        self.stale["/service/dmz"] = dict(active=True, destination="192.168.1.77")
        self.assertTrue(self.apply(MOVE)["isError"])
        self.assertFalse(self.writes)

    def test_dmz_changed_during_reservation_delete(self):
        self.after[R] = dict(self.data[R], rules=[])
        self.after["/service/dmz"] = dict(active=True, destination=IP)
        result = json.loads(self.apply(DELETE_R)["content"][0]["text"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertIsNone(result["changes_applied"])
        self.assertEqual(self.writes, [("DELETE", R + "/7", {})])
        self.assertEqual(self.calls.count(("GET", "/service/dmz")), 3)

    def test_delete_reservation(self):
        self.verify(DELETE_R, "DELETE", R + "/7", {}, R, dict(self.data[R], rules=[]))

    def test_schedule(self):
        body = {"active": True, "day": "mon", "startTime": "04:00"}
        self.verify(SCHEDULE, "PUT", S, body, S, dict(body, day=["mon"]))

    def test_upnp(self):
        self.data[U]["mode"] = "auto"
        self.verify(UPNP, "PUT", U, {"active": True, "mode": "auto"}, U, {"active": True, "mode": "auto"})

    def test_disabled(self):
        listing, result = self.launch(MCP + ["--enable-experimental-creation"],
                                      {"jsonrpc": "2.0", "method": "tools/list"}, approval())
        self.assertNotIn("apply_existing_change", [t["name"] for t in listing["tools"]])
        self.assertTrue(result["isError"])
        self.assertFalse(self.calls)

    def test_no_approval_or_injected_args(self):
        for bad in (approval(confirm=1), approval(confirm=False), approval(path="/other"),
                    approval(preview_id="bad"), approval(confirm="true")):
            replies = self.launch(MCP + [ENABLE], preview(UPNP), bad)
            self.assertTrue(replies[-1]["isError"])
        self.assertFalse(self.writes)

    def test_new_preview_replaces_ticket(self):
        with patch("existing_change.secrets.token_hex") as token:
            # launch supplies a fixed ticket, so verify replacement through the session directly.
            from existing_change import ChangeSession
            session = ChangeSession()
            token.side_effect = ["a" * 32, "b" * 32]
            def read(path, auth):
                return self.data[path]
            first = session.evaluate(read, UPNP, "2.1.5")
            second = session.evaluate(read, SCHEDULE, "2.1.5")
            self.assertNotEqual(first["preview_id"], second["preview_id"])
            with self.assertRaises(ValueError):
                session.consume(first["preview_id"], True)

    def test_firmware_changed(self):
        self.stale["/gateway/about"] = {"modelName": "HGJ310V4", "software": {"version": "2.1.6"}}
        self.assertTrue(self.apply(UPNP)["isError"])
        self.assertFalse(self.writes)

    def test_original_rule_change_detected(self):
        self.data[F]["rules"] = [FORWARD]
        self.stale[F] = dict(self.data[F], rules=[dict(FORWARD, serviceType="private-label")])
        self.assertTrue(self.apply(EDIT)["isError"])
        self.assertFalse(self.writes)

    def test_unknown_rule_fields_block_update(self):
        self.data[F]["rules"] = [dict(FORWARD, unknown=True)]
        result, = self.launch(MCP + [ENABLE], preview(EDIT))
        self.assertTrue(result["isError"])
        self.assertFalse(self.writes)

    def test_stale_identity(self):
        self.stale[R] = dict(self.data[R], rules=[dict(RESERVATION, macAddress="02:00:00:00:00:02")])
        self.assertTrue(self.apply(DELETE_R)["isError"])
        self.assertFalse(self.writes)

    def test_stale_setting(self):
        self.stale[S] = dict(self.data[S], day=["fri"])
        self.assertTrue(self.apply(SCHEDULE)["isError"])
        self.assertFalse(self.writes)

    def test_expired_during_recheck(self):
        with patch("existing_change.time.monotonic", side_effect=[0, 299, 301]):
            self.assertTrue(self.apply(UPNP)["isError"])
        self.assertFalse(self.writes)

    def test_lost_response_with_matching_upnp(self):
        self.fail_write = True
        self.after[U] = {"active": True}
        code, result = self.launch(CLI + [ENABLE, "--confirm"])
        self.assertEqual((code, result["status"]), (1, "write_outcome_uncertain"))
        self.assertTrue(result["settings_match"])
        self.assertIsNone(result["changes_applied"])
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.calls[-2], ("GET", U))

    def test_lost_response_and_replay(self):
        self.fail_write = True
        self.after[U] = None
        _, result, retry = self.launch(MCP + [ENABLE], preview(UPNP), approval(), approval())
        self.assertEqual(json.loads(result["content"][0]["text"])["status"], "write_outcome_uncertain")
        self.assertTrue(retry["isError"])
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.calls[-2], ("GET", U))

    def test_unrelated_change(self):
        self.after[R] = dict(self.data[R], rules=[], active=False)
        result = json.loads(self.apply(DELETE_R)["content"][0]["text"])
        self.assertIsNone(result["changes_applied"])
        self.assertEqual(len(self.writes), 1)

    def test_cli_gates(self):
        for flags in ([], [ENABLE], ["--confirm"]):
            self.assertEqual(self.launch(CLI + flags)[1]["status"], "preview_only")
        self.assertEqual(self.launch(CLI + [ENABLE, "--confirm"], answer="no")[0], 1)
        self.assertEqual(self.launch(["preview-setting", *CLI[1:], ENABLE, "--confirm"])[1]["status"],
                         "preview_only")
        self.assertFalse(self.writes)

    def test_cli_apply(self):
        self.after[U] = {"active": True}
        self.assertTrue(self.launch(CLI + [ENABLE, "--confirm"])[1]["changes_applied"])
        self.assertEqual(self.writes, [("PUT", U, {"active": True})])

    def test_cli_apply_rule(self):
        self.after[R] = dict(self.data[R], rules=[])
        result = self.launch(["apply-rule", "delete_reservation", *ROUTER, "--target", IP, ENABLE, "--confirm"])
        self.assertTrue(result[1]["changes_applied"])
        self.assertEqual(self.writes, [("DELETE", R + "/7", {})])

    def test_mcp_initial_frequency(self):
        path = "/network/docsis/initialFrequency"
        self.data[path] = {"initialFrequency": 100}
        self.after[path] = {"initialFrequency": 101}
        msg = call("preview_router_setting", {"kind": "initial_frequency", "frequency_mhz": 101})
        first, last = self.launch(MCP + [ENABLE], msg, approval())
        self.assertIn("再起動", first["content"][0]["text"])
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        self.assertEqual(self.writes, [("PUT", path, self.after[path])])
        self.assertEqual(self.calls.count(("GET", path)), 3)

    def test_cli_frequency_defaults_and_lost_response(self):
        path = "/network/docsis/initialFrequency"
        self.data[path] = {"initialFrequency": "100"}
        args = ["apply-setting", "initial_frequency", *ROUTER, "--frequency-mhz", "101"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.fail_write = True
        self.after[path] = None
        code, result = self.launch(args + [ENABLE, "--confirm"])
        self.assertEqual((code, result["status"]), (1, "write_outcome_uncertain"))
        self.assertEqual(self.writes, [("PUT", path, {"initialFrequency": "101"})])

    def test_cli_and_mcp_line_reports(self):
        self.data.update({
            "/network/docsis/channel": {"downstream": [{"channel": 1, "snrLevel": "36.5"}],
                                        "upstream": [{"channel": 2, "powerLevel": 42}]},
            "/network/docsis/procedure": {"registration": "Completed"},
            "/network/docsis/initialFrequency": {"initialFrequency": 100},
            "/network/docsis/mta/line": [{"lineno": 1, "hookState": False, "phone": "private-label"}],
            "/network/docsis/mta/procedure": {"dhcp": "Completed", "callServer": "private-label"}})
        for command, name in (("docsis", "read_docsis_signal"), ("mta", "read_mta_status")):
            code, cli = self.launch([command, *ROUTER])
            self.assertEqual(code, 0)
            reply, = self.launch(MCP, call(name, {}))
            self.assertEqual(cli, json.loads(reply["content"][0]["text"]))
            if command == "docsis":
                self.assertEqual(cli["downstream"][0]["snr_db"], 36.5)
                self.assertEqual(cli["procedure"]["registration"], "Completed")
            else:
                self.assertEqual(cli["lines"], {"1": None, "2": "off_hook"})
                self.assertIsNone(cli["procedure"]["callServer"])
        self.assertFalse(self.writes)

    def test_managed_rule_http_contracts(self):
        for category, endpoint, fields in (
            ("site", "managedSite", {"type": "keyword"}),
            ("service", "managedServices", {"protocol": "TCP", "startPort": 1234, "endPort": 1240}),
            ("device", "managedDevices", {"type": "block", "macAddress": MAC, "services": []}),
        ):
            path = "/security/" + endpoint
            key = "devices" if category == "device" else "rules"
            row = dict(id=5, active=True, name="private-label", schedule={"always": True}, **fields)
            other = dict(row, id=7, name="other")
            table = {"active": True, key: [row, other]}
            if category == "device":
                table["type"] = "allow"
                other["macAddress"] = "02:00:00:00:00:02"
            else:
                table["trust"] = [{"deviceId": 4, "active": True}]
            self.data[path] = table
            for action in ("schedule", "delete"):
                with self.subTest(category=category, action=action):
                    self.calls.clear()
                    self.writes.clear()
                    change = {"kind": action + "_managed_" + category, "rule_id": 5}
                    if action == "schedule":
                        change.update(days=["mon", "wed"], start_time="08:00", end_time="24:00")
                        updated = dict(row, schedule={"always": False, "day": ["mon", "wed"],
                                                      "time": {"start": "08:00", "end": "24:00"}})
                        expected = ("PUT", path + "/5", {k: v for k, v in updated.items() if k != "id"})
                        self.after[path] = dict(table, **{key: [updated, other]})
                    else:
                        expected = ("DELETE", path + "/5", {})
                        self.after[path] = dict(table, **{key: [other]})
                    read, first, last = self.launch(MCP + [ENABLE],
                        call("read_router_screen", {"screen": "MANAGED_" + category.upper() + "S"}),
                        call("preview_router_setting", change), approval())
                    self.assertIn('"rule_id": 5', read["content"][0]["text"])
                    self.assertEqual(json.loads(first["content"][0]["text"])["preview_id"], TICKET)
                    self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
                    self.assertEqual(self.writes, [expected])
                    self.assertEqual(self.calls[-2], ("GET", path))
                    self.check_cli(change)

    def test_managed_cli_preview_and_apply(self):
        path = "/security/managedSite"
        row = dict(id=3, active=True, type="keyword", name="private-label", schedule={"always": True})
        self.data[path] = {"rules": [row], "active": True}
        args = ["apply-setting", "schedule_managed_site", *ROUTER, "--rule-id", "3",
                "--days", "tue", "fri", "--start-time", "12:00", "--end-time", "15:00"]
        code, result = self.launch(args)
        self.assertEqual((code, result["status"]), (0, "preview_only"))
        self.assertFalse(self.writes)
        self.after[path] = {"rules": [dict(row, schedule=result["after_proposed"]["schedule"])], "active": True}
        self.assertTrue(self.launch(args + [ENABLE, "--confirm"])[1]["changes_applied"])
        self.assertEqual(len(self.writes), 1)

    def test_managed_stale_target_and_readback(self):
        path = "/security/managedSite"
        row = dict(id=3, active=True, type="keyword", name="private-label", schedule={"always": True})
        self.data[path] = {"rules": [row], "active": True}
        self.stale[path] = {"rules": [dict(row, name="unrelated")], "active": True}
        msg = call("preview_router_setting", {"kind": "delete_managed_site", "rule_id": 3})
        _, result = self.launch(MCP + [ENABLE], msg, approval())
        self.assertTrue(result["isError"])
        self.assertFalse(self.writes)
        self.stale.clear()
        self.after[path] = {"rules": [], "active": False}
        _, result = self.launch(MCP + [ENABLE], msg, approval())
        self.assertEqual(json.loads(result["content"][0]["text"])["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)

    def test_trust_change_preserves_other_rows(self):
        for category, endpoint in (("site", "managedSite"), ("service", "managedServices")):
            path = "/security/" + endpoint
            self.calls.clear()
            self.writes.clear()
            trust = [{"deviceId": DEV["id"], "active": False}, {"deviceId": 33, "active": True}]
            self.data[path] = {"active": True, "rules": [], "trust": trust}
            self.after[path] = dict(self.data[path], trust=[dict(trust[0], active=True), trust[1]])
            change = {"kind": "trust_managed_" + category, "lan_ipv4": IP, "active": True}
            self.verify(change, "PUT", path, self.after[path], path, self.after[path])
            self.assertEqual(self.calls.count(("GET", "/gateway/devices")), 3)
            self.check_cli(change)

    def test_trust_reassigned_after_write(self):
        path = "/security/managedSite"
        self.data[path] = dict(active=True, rules=[], trust=[dict(deviceId=DEV["id"], active=False)])
        self.after[path] = dict(self.data[path], trust=[dict(deviceId=DEV["id"], active=True)])
        self.after["/gateway/devices"] = [dict(DEV, macAddress="02:00:00:00:00:02")]
        reply = self.apply(dict(kind="trust_managed_site", lan_ipv4=IP, active=True))
        result = json.loads(reply["content"][0]["text"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertIsNone(result["changes_applied"])
        self.assertEqual(self.writes, [("PUT", path, self.after[path])])

    def test_trust_reassigned_ip(self):
        path = "/security/managedSite"
        self.data[path] = {"active": True, "rules": [], "trust": [{"deviceId": DEV["id"], "active": False}]}
        self.stale["/gateway/devices"] = [dict(DEV, macAddress="02:00:00:00:00:02")]
        change = {"kind": "trust_managed_site", "lan_ipv4": IP, "active": True}
        self.assertTrue(self.apply(change)["isError"])
        self.assertFalse(self.writes)

    def test_trust_duplicate_device_or_unknown_row(self):
        path = "/security/managedSite"
        entry = {"deviceId": DEV["id"], "active": False}
        for rows in ([], [entry, entry], [dict(entry, active=0)], [dict(entry, macAddress="invalid")]):
            self.data[path] = {"active": True, "rules": [], "trust": rows}
            code, _ = self.launch(["apply-setting", "trust_managed_site", *ROUTER, "--target", IP,
                                    "--active", "on", ENABLE, "--confirm"])
            self.assertEqual(code, 1)
            self.assertFalse(self.writes)

    def test_new_managed_rules(self):
        times = dict(days=["mon", "fri"], start_time="16:00", end_time="21:00")
        schedule = dict(always=False, day=times["days"], time={"start": "16:00", "end": "21:00"})
        cases = [
            ("managedSite", dict(kind="add_managed_site", site_type="keyword", rule_name="private-label"),
             dict(type="keyword", name="private-label")),
            ("managedServices", dict(kind="add_managed_service", rule_name="private-label",
                                     protocol="TCP/UDP", start_port=1100, end_port=1200),
             dict(name="private-label", protocol="tcp/udp", startPort=1100, endPort=1200)),
            ("managedDevices", dict(kind="add_managed_device", lan_ipv4=IP, effect="block"),
             dict(name=DEV["name"], macAddress=MAC, services=[], type="block"))]
        for endpoint, args, expected in cases:
            with self.subTest(endpoint=endpoint):
                self.calls.clear()
                self.writes.clear()
                path = "/security/" + endpoint
                key = "devices" if endpoint == "managedDevices" else "rules"
                table = {"active": True, "maxRules": 5, key: []}
                if key == "devices":
                    table["type"] = "allow"
                self.data[path] = table
                body = dict(expected, active=True, schedule=schedule)
                self.after[path] = dict(table, **{key: [dict(body, id=8)]})
                message = call("preview_router_setting", dict(args, **times))
                first, last, replay = self.launch(MCP + [ENABLE], message, approval(), approval())
                self.assertEqual(json.loads(first["content"][0]["text"])["preview_id"], TICKET)
                self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
                self.assertTrue(replay["isError"])
                self.assertEqual(self.writes, [("POST", path, body)])
                self.assertEqual(self.calls[-2], ("GET", path))
                self.check_cli(dict(args, **times))

    def test_new_managed_cli_always(self):
        path = "/security/managedSite"
        self.data[path] = {"active": True, "maxRules": 4, "rules": []}
        args = ["apply-setting", "add_managed_site", *ROUTER, "--site-type", "site",
                "--rule-name", "https://example.invalid", "--always"]
        result = self.launch(args)[1]
        self.assertEqual(result["after_proposed"]["schedule"], {"always": True})
        self.assertNotIn("example.invalid", json.dumps(result))
        self.assertFalse(self.writes)
        self.fail_write = True
        self.after[path] = None
        code, result = self.launch(args + [ENABLE, "--confirm"])
        self.assertEqual((code, result["status"]), (1, "write_outcome_uncertain"))
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.writes[0][2]["schedule"]["always"], True)

    def test_new_managed_device_changed(self):
        path = "/security/managedDevices"
        self.data[path] = {"type": "block", "maxRules": 3, "devices": [], "active": True}
        self.stale["/gateway/devices"] = [dict(DEV, id=33)]
        msg = call("preview_router_setting", dict(kind="add_managed_device", effect="allow",
                                                  lan_ipv4=IP, always=True))
        first, last = self.launch(MCP + [ENABLE], msg, approval())
        self.assertIn("preview_id", first["content"][0]["text"])
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)
