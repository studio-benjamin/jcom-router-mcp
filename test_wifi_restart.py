import json
from unittest.mock import Mock

from existing_change import ChangeSession
from inventory import coverage
from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, approval, call

ONE = dict(kind="restart_wifi_interface", interface_id=1)
ALL = dict(kind="restart_wifi_all")
BANDS = {"interfaces": ["2.4g", "5g"]}
MODE = {"operation": "router"}
WPS = {"status": "Cancel"}
RADIO = {"active": True, "basic": {"channel": {"set": "auto"}}}
SSIDS = [{"type": "primary", "index": 0, "active": True, "name": "private-label"}]


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data.update({"/wifi": BANDS, "/network/qmode": MODE, "/wifi/wps": WPS})
        for i in range(2):
            self.data[f"/wifi/{i}/radio"] = RADIO
            self.data[f"/wifi/{i}/ssid"] = SSIDS

    def run_action(self, change=ONE):
        return self.launch(MCP + [ENABLE], call("preview_router_setting", change), approval(), approval())

    def test_mixed_router_state_blocks_write(self):
        for extra in (dict(connection={"password": "private-label"}), dict(mine=[]), dict(qmode="extender")):
            self.data["/network/qmode"] = dict(operation="router", **extra)
            self.assertTrue(self.run_action(ALL)[0]["isError"])
        self.assertFalse(self.writes)

    def test_preview_client_counts_cli_mcp(self):
        device = dict(connected=True, name="private-client", interface="5g", networkType="guest")
        self.data["/gateway/devices"] = [device, dict(device, interface="2.4g", networkType="primary")]
        code, cli = self.launch(["preview-setting", ALL["kind"], *ROUTER])
        self.assertEqual(code, 0)
        reply, = self.launch(MCP, call("preview_router_setting", ONE))
        single = json.loads(reply["content"][0]["text"])
        counts = [dict(interface_id=0, primary=1, guest=0, unknown=0),
                  dict(interface_id=1, primary=0, guest=1, unknown=0)]
        self.assertEqual(cli["before"]["connected_rows"]["selected"], counts)
        self.assertEqual(single["before"]["connected_rows"]["selected"], counts[1:])
        self.assertNotIn("private-client", str((cli, single)))
        self.assertEqual(self.calls.count(("GET", "/gateway/devices")), 2)
        self.assertFalse(self.writes)

    def test_client_count_drift_invalidates_approval(self):
        self.data["/gateway/devices"] = []
        self.stale["/gateway/devices"] = [dict(connected=True, interface="5g", networkType="guest")]
        first, second, replay = self.run_action()
        self.assertIn("preview_id", first["content"][0]["text"])
        self.assertTrue(second["isError"] and replay["isError"])
        self.assertFalse(self.writes)

    def test_approval_detects_same_count_client_replacement(self):
        client = dict(id=42, macAddress="02:00:00:00:00:ab", interface="5g", connected=True, networkType="guest")
        self.data["/gateway/devices"] = [client]
        for change in (dict(id=43), dict(macAddress="02:00:00:00:00:cd")):
            self.calls.clear()
            self.stale["/gateway/devices"] = [dict(client, **change)]
            first, second, replay = self.run_action()
            self.assertIn("preview_id", first["content"][0]["text"])
            self.assertTrue(second["isError"] and replay["isError"])
            self.assertNotIn(client["macAddress"], str((first, second, replay)))
            self.assertEqual(self.calls.count(("GET", "/gateway/devices")), 2)
            self.assertFalse(self.writes)

    def test_membership_ignores_order_case_and_unselected_clients(self):
        client = dict(id=42, macAddress="02:00:00:00:00:ab", interface="5g", connected=True)
        other = dict(client, id=43, macAddress="02:00:00:00:00:cd")
        self.data["/gateway/devices"] = [client, other, dict(connected=True, interface="2.4g", id=44)]
        self.stale["/gateway/devices"] = [other, dict(client, macAddress=client["macAddress"].upper()),
                                          dict(connected=True, interface="2.4g", id=45)]
        _, second, _ = self.run_action()
        self.assertEqual(json.loads(second["content"][0]["text"])["status"], "wifi_restart_response_received")
        self.assertEqual(self.writes, [("POST", "/wifi/1/restart", {})])

    def test_missing_client_counts_are_not_zero_in_preview(self):
        self.data["/gateway/devices"] = None
        report = self.launch(["preview-setting", ALL["kind"], *ROUTER])[1]
        self.assertIsNone(report["before"]["connected_rows"])
        self.assertFalse(self.writes)

    def test_single_mcp(self):
        first, second, replay = self.run_action()
        preview = json.loads(first["content"][0]["text"])
        self.assertEqual(preview["expires_in_seconds"], 30)
        self.assertEqual(preview["after_proposed"]["restart_interfaces"],
                         [dict(interface_id=1, band="5g", active=True, primary_active=True,
                               active_guest_indices=[], other_ssid_count=0)])
        value = json.loads(second["content"][0]["text"])
        self.assertEqual(value["status"], "wifi_restart_response_received")
        self.assertFalse(value["restart_verified"])
        self.assertTrue(value["settings_match"])
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("POST", "/wifi/1/restart", {})])
        self.assertEqual(self.calls.count(("GET", "/wifi/0/ssid")), 3)

    def test_restart_preview_shows_only_target_ssid_impact(self):
        self.data["/wifi/1/ssid"] = [
            dict(SSIDS[0], active=False),
            dict(type="guest", index=2, active=True, name="private-label"),
            dict(type="guest", index=3, active=False),
            dict(type="other", index=4, name="private-label")]
        _, cli = self.launch(["preview-setting", ALL["kind"], *ROUTER])
        targets = cli["after_proposed"]["restart_interfaces"]
        self.assertEqual(len(targets), 2)
        self.assertFalse(targets[1]["primary_active"])
        self.assertEqual(targets[1]["active_guest_indices"], [2])
        self.assertEqual(targets[1]["other_ssid_count"], 1)
        reply, = self.launch(MCP, call("preview_router_setting", ONE))
        mcp = json.loads(reply["content"][0]["text"])
        self.assertEqual(mcp["after_proposed"]["restart_interfaces"], targets[1:])
        self.assertNotIn("private-label", str((cli, mcp)))
        self.assertEqual(self.calls.count(("GET", "/wifi/1/ssid")), 2)
        self.assertFalse(self.writes)

    def test_ambiguous_primary_blocks_impact_and_approval(self):
        for row in (dict(SSIDS[0], type="unknown"), dict(SSIDS[0], active=1)):
            self.data["/wifi/1/ssid"] = [row]
            report = self.launch(["screen", "ADVANCED_SETTING", *ROUTER, "--restart-interfaces", "1"])[1]
            self.assertIn("restart_impact", report["unavailable"])
            for change in (ONE, ALL):
                first, second, _ = self.run_action(change)
                self.assertTrue(first["isError"] and second["isError"])
        self.assertFalse(self.writes)

    def test_all_mcp_single_approval_and_readback(self):
        preview, response, replay = self.run_action(ALL)
        self.assertIn("preview_id", preview["content"][0]["text"])
        result = json.loads(response["content"][0]["text"])
        self.assertTrue(result["settings_match"])
        self.assertFalse(result["restart_verified"])
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("POST", "/wifi/all/restart", {})])
        self.assertEqual(self.calls.count(("GET", "/wifi")), 3)

    def test_all_cli_one_request_only(self):
        args = ["apply-setting", ALL["kind"], *ROUTER]
        for flags in ([], [ENABLE], ["--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        code, result = self.launch(args + [ENABLE, "--confirm"])
        self.assertEqual(code, 0)
        self.assertFalse(result["restart_verified"])
        self.assertEqual(len(result["after_proposed"]["restart_interfaces"]), 2)
        self.assertEqual(self.writes, [("POST", "/wifi/all/restart", {})])

    def test_selected_bands_read_only_cli_mcp(self):
        self.data["/wifi"] = {"interfaces": ["2.4g", "5g", "6g"]}
        self.data["/wifi/2/radio"] = dict(RADIO, active=False)
        self.data["/wifi/2/ssid"] = [*SSIDS, dict(type="guest", index=2, active=True, name="private-label"),
                                     dict(type="guest", index=3, active=False)]
        device = dict(connected=True, interface="2.4g", networkType="PRIMARY", name="private-label")
        self.data["/gateway/devices"] = [
            device, dict(device, connected=False), dict(device, interface="eth"),
            dict(device, interface="6g", networkType="guest"), dict(device, interface="5g"),
            dict(device, networkType="private-label"), dict(device, interface="5gl"),
            dict(device, connected=1), dict(device, errorCode=1)]
        args = ["screen", "ADVANCED_SETTING", *ROUTER, "--restart-interfaces", "0", "2"]
        code, report = self.launch(args)
        self.assertEqual(code, 0)
        msg = call("read_router_screen", dict(screen="ADVANCED_SETTING", restart_interfaces=[0, 2]))
        reply, rejected = self.launch(MCP + [ENABLE], msg, approval())
        self.assertEqual(json.loads(reply["content"][0]["text"]), report)
        self.assertTrue(rejected["isError"])
        impact = report["panels"]["restart_impact"]
        self.assertFalse(impact["all_selected"] or impact["can_apply"] or impact["write_attempted"])
        self.assertEqual(impact["connected_rows"], {
            "selected": [dict(interface_id=0, primary=1, guest=0, unknown=1),
                         dict(interface_id=2, primary=0, guest=1, unknown=0)],
            "unmatched_connected": 1, "unknown_status": 2})
        self.assertEqual(self.calls.count(("GET", "/gateway/devices")), 2)
        self.assertNotIn("private-label", str(report))
        self.assertEqual(impact["unselected_interface_ids"], [1])
        self.assertEqual([row["band"] for row in impact["targets"]], ["2.4g", "6g"])
        self.assertEqual(impact["targets"][1]["active_guest_indices"], [2])
        self.assertFalse(impact["targets"][1]["active"])
        self.assertTrue(impact["targets"][1]["primary_active"])
        self.assertNotIn("preview_id", str(report))
        self.assertFalse(self.writes)

    def test_client_list_unavailable_is_not_zero(self):
        args = ["screen", "ADVANCED_SETTING", *ROUTER, "--restart-interfaces", "1"]
        for invalid in ({"error": "private-label"}, None):
            self.data["/gateway/devices"] = invalid
            impact = self.launch(args)[1]["panels"]["restart_impact"]
            self.assertIsNone(impact["connected_rows"])
            self.assertEqual(impact["targets"][0]["band"], "5g")
        self.data["/gateway/devices"] = []
        rows = self.launch(args)[1]["panels"]["restart_impact"]["connected_rows"]
        self.assertEqual(rows["selected"], [dict(interface_id=1, primary=0, guest=0, unknown=0)])
        self.assertFalse(self.writes)

    def test_impact_all_and_unavailable(self):
        args = ["screen", "ADVANCED_SETTING", *ROUTER, "--restart-interfaces"]
        result = self.launch(args + ["0", "1"])[1]
        self.assertTrue(result["panels"]["restart_impact"]["all_selected"])
        self.assertEqual(self.launch(args + ["2"])[1]["unavailable"], ["restart_impact"])
        self.data["/wifi/0/ssid"] = [dict(SSIDS[0], active=1)]
        self.assertEqual(self.launch(args + ["0"])[1]["unavailable"], ["restart_impact"])
        self.data["/wifi/wps"] = {"status": "In Progress"}
        self.assertEqual(self.launch(args + ["1"])[1]["unavailable"], ["restart_impact"])
        self.assertFalse(self.writes)

    def test_error_marker_blocks_impact_and_restart(self):
        self.data["/wifi/1/radio"] = dict(RADIO, errorCode=1)
        report = self.launch(["screen", "ADVANCED_SETTING", *ROUTER, "--restart-interfaces", "1"])[1]
        self.assertEqual(report["unavailable"], ["restart_impact"])
        self.assertTrue(self.run_action()[0]["isError"])
        self.assertFalse(self.writes)

    def test_impact_invalid_before_login(self):
        for indices in ([], [True], [1, 1], [3], "0", [[0]], None):
            args = dict(screen="ADVANCED_SETTING", restart_interfaces=indices)
            self.assertTrue(self.launch(MCP, call("read_router_screen", args))[0]["isError"])
        for extra in (dict(screen="REPORTS"), dict(screen="ADVANCED_SETTING", interface_id=0)):
            args = dict(extra, restart_interfaces=[0])
            self.assertTrue(self.launch(MCP, call("read_router_screen", args))[0]["isError"])
        self.assertNotEqual(self.launch(["screen", "ADVANCED_SETTING", *ROUTER, "--restart-interfaces", "1", "1"])[0], 0)
        self.assertFalse(self.calls or self.writes)

    def test_invalid_selection(self):
        for args in (dict(ALL, interface_id=1), dict(ONE, interface_id=True), dict(ONE, interface_id=2),
                     dict(ONE, active=True), dict(kind=ONE["kind"]), dict(ALL, path="/gateway/reboot")):
            self.assertTrue(self.run_action(args)[0]["isError"])
        self.assertFalse(self.writes)

    def test_stale_other_band_blocks(self):
        self.stale["/wifi/0/ssid"] = [dict(SSIDS[0], name="replacement")]
        self.assertTrue(self.run_action()[1]["isError"])
        self.assertFalse(self.writes)

    def test_reject_wps_mode_disabled_or_unknown(self):
        for key, value in (("/wifi/wps", {"status": "In Progress"}), ("/wifi/wps", {}),
                           ("/network/qmode", {"operation": "bridge"}), ("/wifi/1/radio", {"active": False}),
                           ("/wifi/1/ssid", []), ("/gateway/about", {"modelName": "HGJ310V4", "software": {"version": "2.1.6"}}),
                           ("/gateway/users/login", {"accessToken": "fake-token", "readOnly": True})):
            old, self.data[key] = self.data[key], value
            self.assertTrue(self.run_action()[0]["isError"])
            self.data[key] = old
        self.assertFalse(self.writes)

    def test_unconfirmed(self):
        for args, action in ((MCP, approval()), (MCP + [ENABLE], approval(confirm=False))):
            _, reply = self.launch(args, call("preview_router_setting", ALL), action)
            self.assertTrue(reply["isError"])
        self.assertFalse(self.writes)

    def test_timeout_does_not_imply_restart(self):
        self.fail_write = True
        code, value = self.launch(["apply-setting", ONE["kind"], *ROUTER, "--interface-id", "1", ENABLE, "--confirm"])
        self.assertNotEqual(code, 0)
        self.assertEqual(value["status"], "wifi_restart_uncertain")
        self.assertTrue(value["settings_match"])
        self.assertFalse(value["write_response_received"])
        self.assertFalse(value["restart_verified"])
        self.assertEqual(len(self.writes), 1)

    def test_unavailable_readback(self):
        self.after["/wifi"] = None
        result = json.loads(self.run_action()[1]["content"][0]["text"])
        self.assertIsNone(result["settings_match"])
        self.assertEqual(result["status"], "wifi_restart_uncertain")
        self.assertEqual(len(self.writes), 1)

    def test_readback_drift(self):
        self.after["/wifi/1/radio"] = dict(RADIO, active=False)
        result = json.loads(self.run_action()[1]["content"][0]["text"])
        self.assertFalse(result["settings_match"])
        self.assertEqual(result["status"], "wifi_restart_uncertain")
        self.assertEqual(len(self.writes), 1)

    def test_approval_redaction(self):
        request = Mock(side_effect=[BANDS, MODE, WPS, RADIO, SSIDS, RADIO, SSIDS,
                                    [dict(connected=True, name="private-client", interface="5g",
                                          id=123456, macAddress="02:00:00:00:00:ab")]])
        session = ChangeSession()
        result = session.evaluate(request, ALL, "2.1.5")
        for private in ("private-label", "private-client", "02:00:00:00:00:ab", "'id': 123456"):
            self.assertNotIn(private, repr((result, vars(session.pending[3]))))

    def test_coverage(self):
        ops = {r["name"]: r["status"] for r in coverage("wifi")["operations"]}
        self.assertEqual(ops["restart"], "experimental_action")
        self.assertEqual(ops["restartAll"], "experimental_action")
        self.assertEqual(ops["restartIfList"], "unverified")
        self.assertEqual(ops["reset_default"], "experimental_action")
