from copy import deepcopy
import io
import json
import unittest
from unittest.mock import patch, Mock

from inventory import CATALOG, READABLE_SCREENS, coverage, read_screen
from jcom_router import main
from rule_preview import preview_rule
from setting_preview import preview_setting
from test_change_contract import DATA, DEV, FWD, IP, MAC, RES

MOVE = {"kind": "edit_reservation", "lan_ipv4": IP, "new_lan_ipv4": "192.168.1.21"}
EDIT = {"kind": "edit_forward", "lan_ipv4": IP, "external_port": 50000, "protocol": "UDP",
        "new_internal_port": 50002}
SCHEDULE = {"kind": "reboot_schedule", "active": True, "day": "mon", "start_time": "04:00"}
CURRENT = {"active": False, "day": ["wed"], "startTime": "03:00", "private": "hidden"}


class Tests(unittest.TestCase):
    def setUp(self):
        self.data = deepcopy(DATA)
        self.data["dmz"] = {"active": False}
        self.data["reservation"]["rules"] = [dict(RES, id=7)]

    def test_coverage(self):
        rows = coverage()["operations"]
        self.assertEqual(len({(r["section"], r["name"]) for r in rows}), 278)
        self.assertEqual({r["name"] for r in rows if r["status"] == "read"}, set(CATALOG))
        self.assertEqual(coverage()["counts"]["experimental_change"], 70)
        shared, = [r for r in rows if r["name"] == "ssid_bandsteering_update"]
        self.assertEqual((shared["method"], shared["status"]), ("PUT", "experimental_change"))
        self.assertIn("isolate_shared_wifi", coverage(screen="PRIMARYWIRELESS")["screens"]["PRIMARYWIRELESS"]["experimental_change"])
        self.assertTrue(all(r["section"] == "wifi" for r in coverage("wifi")["operations"]))
        with self.assertRaises(ValueError):
            coverage("../other")

    def test_screen_crosswalk(self):
        screens = coverage(screen="all")["screens"]
        self.assertEqual(len(screens), 35)
        for page in screens.values():
            self.assertTrue(set(page["related_reads"]) <= set(CATALOG))
        self.assertEqual(coverage(screen="RESERVED_IP")["screens"]["RESERVED_IP"]["experimental_creation"],
                         "reserve_ip")
        with self.assertRaises(ValueError):
            coverage(section="wifi", screen="all")

    def test_all_screen_reads_are_allowlisted(self):
        self.assertEqual(len(READABLE_SCREENS), 35)
        paths = {entry["path"] for entry in CATALOG.values()}
        for screen in READABLE_SCREENS:
            request = Mock(return_value={"password": "private", "active": True})
            result = read_screen(request, screen)
            if not coverage(screen=screen)["screens"][screen]["related_reads"]:
                self.assertTrue(result["unavailable"])
                request.assert_not_called()
            else:
                self.assertTrue(result["panels"])
            self.assertNotIn("private", json.dumps(result))
            for call in request.call_args_list:
                self.assertEqual(len(call.args), 1)
                self.assertIn(call.args[0], paths)
        request = Mock(side_effect=[RuntimeError("private"), {"active": False}])
        result = read_screen(request, "UPNP")
        self.assertEqual(result["unavailable"], ["upnp_get"])
        self.assertNotIn("private", json.dumps(result))
        with self.assertRaises(ValueError):
            read_screen(request, "UNKNOWN_SCREEN")
        self.assertEqual(request.call_count, 2)

    def test_forward_edit_delete(self):
        self.data["forwarded"]["rules"] = [dict(FWD, id=5)]
        before = deepcopy(self.data)
        result = preview_rule(self.data, EDIT, "2.1.5")
        self.assertEqual(result["after_proposed"]["internal_port"], 50002)
        self.assertEqual(result["before"]["internal_port"], 50001)
        delete = dict(EDIT, kind="delete_forward")
        del delete["new_internal_port"]
        result = preview_rule(self.data, delete, "2.1.5")
        self.assertEqual(result["method"], "POST")
        self.assertIsNone(result["after_proposed"])
        self.assertEqual(self.data, before)
        self.assertFalse(result["write_attempted"])

    def test_ambiguous_and_colliding_forward(self):
        self.data["forwarded"]["rules"] = [dict(FWD, id=1), dict(FWD, id=2)]
        self.assertEqual(preview_rule(self.data, EDIT, "2.1.5")["status"], "review")
        self.data["forwarded"]["rules"].pop()
        self.data["upnp"] = [{"externalPort": 50000, "protocol": "UDP"}]
        self.assertEqual(preview_rule(self.data, EDIT, "2.1.5")["status"], "review")

    def test_reservation_move_delete(self):
        result = preview_rule(self.data, MOVE, "2.1.5")
        self.assertEqual(result["after_proposed"], {"lan_ipv4": MOVE["new_lan_ipv4"]})
        self.assertNotIn(MAC, json.dumps(result))
        result = preview_rule(self.data, {"kind": "delete_reservation", "lan_ipv4": IP}, "2.1.5")
        self.assertEqual(result["method"], "DELETE")
        self.assertIsNone(result["after_proposed"])
        self.assertFalse(result["write_attempted"])

    def test_move_refuses_conflicts(self):
        for table, item in (("devices", dict(DEV, ipAddress=MOVE["new_lan_ipv4"])),
                            ("forwarded", FWD), ("upnp", {"ipAddress": IP}), ("reservation", dict(RES, id=9))):
            data = deepcopy(self.data)
            rows = data[table] if table in ("devices", "upnp") else data[table]["rules"]
            rows.append(item)
            self.assertEqual(preview_rule(data, MOVE, "2.1.5")["status"], "review")
        with self.assertRaises(ValueError):
            preview_rule(self.data, dict(MOVE, new_lan_ipv4="192.168.1.1"), "2.1.5")
        with self.assertRaises(ValueError):
            preview_rule(self.data, dict(MOVE, confirm=True), "2.1.5")

    def test_schedule_and_upnp(self):
        request = Mock(return_value=CURRENT)
        result = preview_setting(request, SCHEDULE, "2.1.5")
        request.assert_called_once_with("/gateway/reboot", auth=True)
        self.assertEqual(result["before"]["day"], "wed")
        self.assertNotIn("hidden", json.dumps(result))
        self.assertEqual(preview_setting(request, {"kind": "upnp", "active": False},
                                         "2.1.5")["status"], "already_configured")
        request.assert_called_with("/service/upnp", auth=True)

    def test_invalid_schedule(self):
        request = Mock()
        for change in (dict(SCHEDULE, active=1), dict(SCHEDULE, start_time="24:00"),
                       dict(SCHEDULE, day="unknown"), dict(SCHEDULE, confirm=True)):
            with self.assertRaises(ValueError):
                preview_setting(request, change, "2.1.5")
        with self.assertRaises(RuntimeError):
            preview_setting(request, SCHEDULE, "other")
        request.assert_not_called()
        request.return_value = dict(CURRENT, day=["mon", "tue"])
        with self.assertRaises(RuntimeError):
            preview_setting(request, SCHEDULE, "2.1.5")

    def invoke(self, args, messages=None):
        stdout = io.StringIO()
        stdin = io.StringIO("\n".join(map(json.dumps, messages or [])))
        stdin.isatty = lambda: True
        responses = {"/gateway/users/login/auth": {"web_key": "example"},
                     "/gateway/users/login": {"accessToken": "dummy"},
                     "/gateway/about": {"modelName": "HGJ310V4", "software": {"version": "2.1.5"}},
                     "/gateway/reboot": CURRENT, "/network/wan": {}, "/gateway/users/logout": {},
                     "/service/portTriggering": {"rules": []}, "/service/dmz": self.data["dmz"],
                     "/service/portForwarding": self.data["forwarded"],
                     "/service/reservedIP": self.data["reservation"], "/gateway/devices": DATA["devices"],
                     "/service/upnp/portmapping": [], "/network/lan": DATA["lan"]}
        with patch("sys.argv", ["jcom_router.py", *args]), patch("sys.stdin", stdin), \
                patch("sys.stdout", stdout), patch("builtins.input", return_value="user"), \
                patch("getpass.getpass", return_value="dummy"), \
                patch("jcom_router.keychain_password", return_value="dummy"), \
                patch("jcom_router.Router._request", side_effect=lambda path, *a, **kw: responses[path]) as req:
            main()
        for call in req.call_args_list:
            if call.args[0] not in ("/gateway/users/login", "/gateway/users/logout"):
                self.assertEqual(len(call.args), 1)
                self.assertNotIn("body", call.kwargs)
        if messages:
            return [json.loads(json.loads(line)["result"]["content"][0]["text"])
                    for line in stdout.getvalue().splitlines()]
        return json.loads(stdout.getvalue())

    def test_cli(self):
        router = ["--router", "192.168.1.1"]
        self.assertIn("reservedip_list", self.invoke(["screen", "RESERVED_IP", *router])["panels"])
        self.assertEqual(self.invoke(["coverage"])["counts"]["read"], 60)
        result = self.invoke(["preview-rule", "delete_reservation", "--target", IP, *router])
        self.assertEqual(result["status"], "preview_only")
        result = self.invoke(["preview-setting", "reboot_schedule", "--active", "on",
                              "--day", "mon", "--start-time", "04:00", *router])
        self.assertEqual(result["status"], "preview_only")

    def test_mcp_previews_even_with_creation_enabled(self):
        messages = [{"jsonrpc": "2.0", "id": i, "method": "tools/call",
                     "params": {"name": name, "arguments": args}}
                    for i, (name, args) in enumerate([("get_router_coverage", {"section": "gateway"}),
                                                      ("preview_existing_rule", MOVE),
                                                      ("preview_router_setting", SCHEDULE),
                                                      ("read_router_screen", {"screen": "RESERVED_IP"})])]
        result = self.invoke(["mcp", "--router", "192.168.1.1", "--keychain-account", "user",
                              "--keychain-service", "test", "--enable-experimental-creation"], messages)
        self.assertEqual(result[0]["counts"]["session"], 3)
        self.assertIn("reservedip_list", result[-1]["panels"])
        for row in result[1:3]:
            self.assertFalse(row["write_attempted"])
            self.assertEqual(row["status"], "preview_only")
