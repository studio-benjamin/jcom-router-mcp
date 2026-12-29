import json
import os
from unittest.mock import patch

from primary_edit import RENAME
from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, approval, call
from test_guest_delete import EMPTY, FLAG
from test_guest_edit import ROW
from test_wireless import BANDS, PATH

TARGET = PATH + "/0"
MAIN = dict(ROW, type="primary", index=0)
HIDDEN = dict(kind="set_primary_hidden", interface_id=0, active=True)
NAME = dict(kind=RENAME, interface_id=0)
STEERING = "/wifi/bandsteering"


def enterprise(server="192.0.2.25", port=1812, key="private-key", mode="WPA2-Enterprise"):
    return dict(type=mode, personal=None, enterprise=dict(encryption="AES",
                radius=dict(server=server, port=port, key=key)))


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data["/gateway/about"]["serialNo"] = "private-label"
        self.data.update({"/wifi": BANDS, "/network/qmode": dict(operation="router"),
                          "/wifi/wps": dict(status="Cancel"), STEERING: dict(active=False),
                          TARGET: MAIN, PATH: [MAIN], TARGET + "/accessControl": EMPTY,
                          "/wifi/1/ssid": [dict(MAIN, name="other")],
                          "/wifi/2/ssid": [dict(MAIN, name="third")]})
        self.expect(hiddenSSID=True)

    def expect(self, **changes):
        body = dict(MAIN, **changes)
        self.after.update({PATH: [body], TARGET: body})
        return body

    def perform(self, change=HIDDEN):
        first, last, replay = self.launch(MCP + [ENABLE, FLAG, change["kind"]],
                                         call("preview_router_setting", change), approval(), approval())
        self.assertTrue(replay["isError"])
        self.assertNotIn("new-private", str((first, last)))
        return first, last

    def live_setup(self, **flags):
        row = dict(MAIN, active=True, **flags)
        self.data.update({PATH: [row], TARGET: row, "/wifi/0/radio": {"active": True}})
        return row

    @patch.dict(os.environ, JCOM_PRIMARY_SSID="new-private")
    def test_active_rename_no_restart(self):
        self.live_setup()
        expected = self.expect(active=True, name="new-private")
        first, last = self.perform(dict(NAME, kind="rename_active_primary_wifi"))
        self.assertNotIn(MAIN["name"], str((first, last)))
        preview = json.loads(first["content"][0]["text"])
        self.assertEqual(preview["after_proposed"], {"active": True, "name_changed": True})
        self.assertEqual(preview["expires_in_seconds"], 30)
        result = json.loads(last["content"][0]["text"])
        self.assertTrue(result["changes_applied"])
        self.assertFalse(result["restart_requested"])
        self.assertEqual(self.writes, [("PUT", TARGET, dict(expected, security={"type": "NONE"}))])
        self.check_cli(dict(NAME, kind="rename_active_primary_wifi"), device_action=True)

    def test_active_visibility_cli_requires_separate_flag(self):
        self.live_setup(hiddenSSID=True)
        expected = self.expect(active=True)
        kind = "set_active_primary_hidden"
        args = ["apply-setting", kind, *ROUTER, "--interface-id", "0", "--active", "off"]
        code, preview = self.launch(args)
        self.assertEqual(code, 0)
        self.assertIn("第三者", str(preview["warnings"]))
        for flags in ([FLAG, HIDDEN["kind"]], [FLAG, kind, "--http"], []):
            self.assertNotEqual(self.launch(args + [ENABLE, "--confirm", *flags])[0], 0)
        self.assertFalse(self.writes)
        self.assertEqual(self.launch(args + [ENABLE, "--confirm", FLAG, kind])[0], 0)
        self.assertEqual(self.writes, [("PUT", TARGET, dict(expected, security={"type": "NONE"}))])
        self.check_mcp(dict(HIDDEN, kind=kind, active=False), device_action=True)

    def test_active_isolation(self):
        self.live_setup()
        expected = self.expect(active=True, APIsolate=True)
        _, last = self.perform(dict(NAME, kind="isolate_active_primary"))
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(self.writes, [("PUT", TARGET, dict(expected, security={"type": "NONE"}))])
        self.check_cli(dict(NAME, kind="isolate_active_primary"), device_action=True)

    def test_release_internet_only_keeps_isolation(self):
        self.live_setup(APIsolate=True, internetOnly=True, webUIAccess=False)
        expected = self.expect(active=True, APIsolate=True, webUIAccess=False)
        first, last = self.perform(dict(NAME, kind="disable_active_primary_internet_only"))
        preview = json.loads(first["content"][0]["text"])
        self.assertEqual(preview["after_proposed"], dict(active=True, APIsolate=True, internetOnly=False))
        self.assertIn("LAN", str(preview["warnings"]))
        self.assertEqual(preview["expires_in_seconds"], 30)
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(self.writes, [("PUT", TARGET, dict(expected, security={"type": "NONE"}))])
        self.check_cli(dict(NAME, kind="disable_active_primary_internet_only"), device_action=True)

    def test_release_isolation_cli_separate_permissions(self):
        self.live_setup(APIsolate=True, webUIAccess=False)
        expected = self.expect(active=True, webUIAccess=False)
        kind = "disable_active_primary_isolation"
        args = ["apply-setting", kind, *ROUTER, "--interface-id", "0"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        for flags in ([], [ENABLE], [ENABLE, FLAG, "isolate_active_primary"],
                      [ENABLE, FLAG, "disable_active_primary_internet_only"], [ENABLE, FLAG, kind, "--http"]):
            self.launch(args + flags + ["--confirm"])
        self.assertFalse(self.writes)
        self.assertEqual(self.launch(args + [ENABLE, FLAG, kind, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("PUT", TARGET, dict(expected, security={"type": "NONE"}))])
        self.check_mcp(dict(NAME, kind=kind), device_action=True)

    def test_release_guards(self):
        for kind in ("disable_active_primary_isolation", "disable_active_primary_internet_only"):
            change = dict(NAME, kind=kind)
            for extra in ({}, {"webUIAccess": True}, {"webUIAccess": None}):
                self.live_setup(APIsolate=True, internetOnly=kind.endswith("internet_only"), **extra)
                self.assertTrue(self.perform(change)[0]["isError"])
            self.live_setup(APIsolate=True, internetOnly=kind.endswith("isolation"), webUIAccess=False)
            self.assertTrue(self.perform(change)[0]["isError"])
        self.assertFalse(self.writes)

    def test_release_detects_unexpected_isolation_loss(self):
        self.live_setup(APIsolate=True, internetOnly=True, webUIAccess=False)
        self.expect(active=True, webUIAccess=False)
        _, last = self.perform(dict(NAME, kind="disable_active_primary_internet_only"))
        self.assertIn("write_outcome_uncertain", str(last))
        self.assertEqual(len(self.writes), 1)

    def test_active_internet_only_parity(self):
        self.live_setup()
        self.expect(active=True, internetOnly=True, APIsolate=True)
        change = dict(NAME, kind="restrict_active_primary_to_internet")
        self.assertIn("applied_readback_verified", str(self.perform(change)[1]))
        self.check_cli(change, device_action=True)

    def test_active_internet_only_partial_readback(self):
        self.live_setup()
        self.expect(active=True, internetOnly=True)
        first, last = self.perform(dict(NAME, kind="restrict_active_primary_to_internet"))
        self.assertEqual(json.loads(first["content"][0]["text"])["after_proposed"],
                         dict(active=True, internetOnly=True, APIsolate=True))
        self.assertIn("write_outcome_uncertain", str(last))
        self.assertEqual(self.writes, [("PUT", TARGET, dict(MAIN, active=True, APIsolate=True,
                                                             internetOnly=True, security={"type": "NONE"}))])

    def protected(self, mode, live=True):
        security = dict(type=mode, personal=dict(encryption="AES", password="private-session-value"))
        row = self.live_setup(security=security) if live else dict(MAIN, security=security)
        self.data[TARGET] = row
        self.data[PATH] = [dict(type="primary", index=0, name=row["name"], active=live,
                                securityType=mode, password="private-summary-value")]

    def test_enterprise_primary_cli_review(self):
        self.live_setup(security=enterprise())
        kind = "isolate_active_primary"
        args = ["apply-setting", kind, *ROUTER, "--interface-id", "0", ENABLE, FLAG, kind, "--confirm"]
        code, result = self.launch(args)
        self.assertEqual(code, 1)
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["before"]["security"], "WPA2-Enterprise")
        self.assertTrue(result["after_proposed"]["APIsolate"])
        for hidden in ("192.0.2.", "1812", "private-", "preview_id"):
            self.assertNotIn(hidden, str(result))
        self.assertFalse(self.writes)

    def test_enterprise_primary_invalid_or_conflicting_radius(self):
        self.live_setup(security=enterprise())
        for fields in (dict(server="invalid"), dict(port=True), dict(port=65536),
                       dict(port=1813), dict(server="192.0.2.26")):
            with patch.dict(self.data, {TARGET: dict(self.data[TARGET], security=enterprise(**fields))}):
                first, _ = self.perform(dict(NAME, kind="isolate_active_primary"))
                self.assertTrue(first["isError"])
                self.assertNotIn("192.0.2.", str(first))
        self.assertFalse(self.writes)

    def test_personal_preview_never_issues_approval(self):
        for mode in ("WPA2-PSK", "WPA3-SAE", "WPA3-SAE/WPA2-PSK"):
            self.protected(mode)
            first, last = self.perform(dict(NAME, kind="restrict_active_primary_to_internet"))
            result = json.loads(first["content"][0]["text"])
            self.assertEqual(result["status"], "review")
            self.assertEqual(result["after_proposed"], dict(active=True, security=mode,
                                                            APIsolate=True, internetOnly=True))
            self.assertFalse(result["can_apply"] or result["write_attempted"])
            self.assertNotIn("preview_id", result)
            self.assertNotIn("private-", str((first, last)))
            self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_personal_cli_review_only(self):
        self.protected("WPA2-PSK", live=False)
        args = ["apply-setting", HIDDEN["kind"], *ROUTER, "--interface-id", "0", "--active", "on"]
        for flags, expected in (([], 0), ([ENABLE, FLAG, HIDDEN["kind"], "--confirm"], 1)):
            code, result = self.launch(args + flags)
            self.assertEqual(code, expected)
            self.assertEqual(result["status"], "review")
            self.assertTrue(result["after_proposed"]["hiddenSSID"])
            self.assertNotIn("private-", str(result))
        self.assertFalse(self.writes)

    @patch.dict(os.environ, JCOM_PRIMARY_SSID="new-private")
    def test_protected_rename_nested_security(self):
        self.protected("WPA3-SAE")
        self.data[PATH] = [self.data[TARGET]]
        first, _ = self.perform(dict(NAME, kind="rename_active_primary_wifi"))
        self.assertTrue(json.loads(first["content"][0]["text"])["after_proposed"]["name_changed"])
        self.assertNotIn("private-", str(first))
        self.assertFalse(self.writes)

    def test_protected_inconsistent_security(self):
        self.protected("WPA2-PSK")
        for extra in (dict(securityType="NONE"), dict(securityType="WPA3-SAE"),
                      dict(security=dict(type="WPA2-PSK", personal=dict(encryption="TKIP")))):
            with patch.dict(self.data, {PATH: [dict(self.data[PATH][0], **extra)]}):
                first, _ = self.perform(dict(NAME, kind="isolate_active_primary"))
                self.assertTrue(first["isError"])
        self.assertFalse(self.writes)

    def test_open_approval_cannot_apply_to_protected_profile(self):
        self.live_setup()
        security = dict(type="WPA2-PSK", personal=dict(encryption="AES", password="private-session-value"))
        row = dict(MAIN, active=True, security=security)
        self.stale.update({TARGET: row, PATH: [row]})
        first, last = self.perform(dict(NAME, kind="isolate_active_primary"))
        self.assertIn("preview_id", str(first))
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_active_settings_guards(self):
        change = dict(NAME, kind="isolate_active_primary")
        self.assertTrue(self.perform(change)[0]["isError"])
        self.live_setup(security={"type": "WPA2-PSK"})
        self.assertTrue(self.perform(change)[0]["isError"])
        self.live_setup()
        self.assertTrue(self.perform(dict(change, active=False))[0]["isError"])
        for path, value in (("/wifi/0/radio", {"active": False}), (STEERING, {"active": True}),
                            ("/wifi/wps", {"status": "In Progress"}), (TARGET + "/accessControl", dict(EMPTY, active=True))):
            with patch.dict(self.data, {path: value}):
                self.assertTrue(self.perform(change)[0]["isError"])
        self.assertFalse(self.writes)

    def test_active_primary_radio_restrictions(self):
        self.live_setup()
        for extra in (dict(olsWifi=dict(airMode=3)), dict(olsWifi=dict(airMode=True)), dict(errorCode=1)):
            self.data["/wifi/0/radio"] = dict(active=True, **extra)
            self.assertTrue(self.perform(dict(NAME, kind="isolate_active_primary"))[0]["isError"])
        self.assertFalse(self.writes)

    def test_active_radio_changed_before_approval(self):
        self.live_setup()
        self.stale["/wifi/0/radio"] = {"active": True, "channel": 6}
        first, last = self.perform(dict(NAME, kind="isolate_active_primary"))
        self.assertIn("preview_id", str(first))
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_hidden(self):
        first, last = self.perform()
        self.assertEqual(json.loads(first["content"][0]["text"])["expires_in_seconds"], 30)
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(self.writes, [("PUT", TARGET, dict(MAIN, hiddenSSID=True, security={"type": "NONE"}))])
        self.check_cli(HIDDEN, device_action=True)

    def test_cli_isolation(self):
        kind = "set_primary_isolation"
        args = ["apply-setting", kind, *ROUTER, "--interface-id", "0", "--active", "on"]
        body = self.expect(APIsolate=True)
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        for flags in ([], [FLAG, RENAME], [FLAG, kind, "--http"]):
            self.assertNotEqual(self.launch(args + [ENABLE, "--confirm", *flags])[0], 0)
        self.assertFalse(self.writes)
        self.assertEqual(self.launch(args + [ENABLE, FLAG, kind, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("PUT", TARGET, dict(body, security={"type": "NONE"}))])
        self.check_mcp(dict(HIDDEN, kind=kind), device_action=True)

    @patch.dict(os.environ, JCOM_PRIMARY_SSID="new-private")
    def test_name_summary_only(self):
        summary = dict(type="primary", name=MAIN["name"], index=0, active=False, securityType="NONE")
        self.data[PATH] = [summary]
        body = self.expect(name="new-private")
        self.after[PATH] = [dict(summary, name=body["name"])]
        self.assertIn("applied_readback_verified", str(self.perform(NAME)[1]))
        self.assertEqual(self.writes, [("PUT", TARGET, dict(body, security={"type": "NONE"}))])
        self.check_cli(NAME, device_action=True)

    def test_refuse_conflicts(self):
        for name in ("", "THIRD", "a b", "x"*33):
            with patch.dict(os.environ, JCOM_PRIMARY_SSID=name):
                self.assertTrue(self.perform(NAME)[0]["isError"])
        for change in (dict(HIDDEN, interface_id=True), dict(HIDDEN, ssid_index=1), dict(HIDDEN, active=1)):
            self.assertTrue(self.perform(change)[0]["isError"])
        for key, value in ((STEERING, dict(active=True)), ("/wifi/wps", dict(status="In Progress")),
                           ("/network/qmode", dict(operation="bridge")), (TARGET + "/accessControl", dict(EMPTY, active=True))):
            with patch.dict(self.data, {key: value}):
                self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_no_credentials_or_active_profiles(self):
        for override in (dict(active=True), dict(security=dict(type="WPA2-PSK")), dict(password="private-label"),
                         dict(security=dict(MAIN["security"], personal={"password": "private-label"}))):
            row = dict(MAIN, **override)
            self.data.update({TARGET: row, PATH: [row]})
            self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_changed_name_invalidates_ticket(self):
        with patch("primary_edit.os.environ", {"JCOM_PRIMARY_SSID": "first"}) as env:
            original = self.transport
            def transport(req, timeout):
                if self.calls.count(("GET", TARGET)) == 1 and req.full_url.endswith("/wifi"):
                    env["JCOM_PRIMARY_SSID"] = "second"
                return original(req, timeout)
            self.transport = transport
            self.assertTrue(self.perform(NAME)[1]["isError"])
        self.assertFalse(self.writes)

    def test_other_band_changed(self):
        self.after["/wifi/2/ssid"] = [dict(MAIN, name="changed")]
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)

    def test_timeout_with_matching_readback(self):
        self.fail_write = True
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)

    def test_internet_only_coupled_put(self):
        change = dict(HIDDEN, kind="set_primary_internet_only")
        body = self.expect(internetOnly=True, APIsolate=True)
        first, last = self.perform(change)
        preview = json.loads(first["content"][0]["text"])
        self.assertFalse(preview["before"]["internetOnly"])
        self.assertFalse(preview["before"]["APIsolate"])
        self.assertEqual(preview["after_proposed"], dict(active=False, internetOnly=True, APIsolate=True))
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(self.writes, [("PUT", TARGET, dict(body, security={"type": "NONE"}))])

    def test_internet_only_release_cli(self):
        kind = "set_primary_internet_only"
        args = ["apply-setting", kind, *ROUTER, "--interface-id", "0", "--active", "off"]
        row = dict(MAIN, internetOnly=True, APIsolate=True)
        summary = dict(type="primary", index=0, active=False, name=row["name"], internetOnly=True)
        self.data.update({TARGET: row, PATH: [summary]})
        body = self.expect(APIsolate=True)
        self.after[PATH] = [dict(summary, internetOnly=False)]
        preview = self.launch(args)[1]
        self.assertEqual(preview["after_proposed"], dict(active=False, internetOnly=False, APIsolate=True))
        self.assertIn("LAN", str(preview["warnings"]))
        self.assertNotEqual(self.launch(args + [ENABLE, FLAG, "set_primary_isolation", "--confirm"])[0], 0)
        self.assertFalse(self.writes)
        self.assertEqual(self.launch(args + [ENABLE, FLAG, kind, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("PUT", TARGET, dict(body, security={"type": "NONE"}))])

    def test_internet_only_refuses_conflicts(self):
        for isolated, kind in ((True, "set_primary_isolation"), (False, "set_primary_internet_only")):
            row = dict(MAIN, APIsolate=isolated, internetOnly=True)
            self.data.update({TARGET: row, PATH: [row]})
            self.assertTrue(self.perform(dict(HIDDEN, kind=kind, active=False))[0]["isError"])
        self.assertFalse(self.writes)

    def test_internet_only_drift_before_approval(self):
        row = dict(MAIN, APIsolate=True)
        self.stale.update({TARGET: row, PATH: [row]})
        self.assertTrue(self.perform(dict(HIDDEN, kind="set_primary_internet_only"))[1]["isError"])
        self.assertFalse(self.writes)

    def test_internet_only_partial_apply(self):
        self.expect(internetOnly=True)
        _, last = self.perform(dict(HIDDEN, kind="set_primary_internet_only"))
        self.assertIn("write_outcome_uncertain", str(last))
        self.assertEqual(len(self.writes), 1)


class SharedTests(MockRouterCase):
    isolate = "isolate_shared_wifi"
    restrict = "restrict_shared_wifi_to_internet"

    def setUp(self):
        super().setUp()
        self.data["/gateway/about"]["serialNo"] = "private-label"
        self.data.update({"/wifi": {"interfaces": ["2.4g", "5g"]}, "/network/qmode": dict(operation="router"),
                          "/wifi/wps": dict(status="Cancel")})
        self.profile = dict(active=True, name="private-label", hiddenSSID=False, APIsolate=False,
                            internetOnly=False, security=dict(type="NONE", personal=None, enterprise=None))
        self.data[STEERING] = self.profile
        self.after[STEERING] = dict(self.profile, APIsolate=True)
        for i in range(2):
            base = f"/wifi/{i}"
            self.data[base + "/radio"] = {"active": True}
            detail = dict(self.profile, type="primary", index=0)
            self.data[base + "/ssid"] = [detail]
            self.data[base + "/ssid/0"] = detail

    def perform(self, **fields):
        first, last, replay = self.launch(MCP + [ENABLE, FLAG, self.isolate],
                                         call("preview_router_setting", dict(kind=self.isolate, **fields)),
                                         approval(), approval())
        self.assertTrue(replay["isError"])
        self.assertNotIn("private-label", str((first, last)))
        return first, last

    def test_mcp_isolate(self):
        first, last = self.perform()
        self.assertEqual(json.loads(first["content"][0]["text"])["expires_in_seconds"], 30)
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(self.writes, [("PUT", STEERING, dict(self.after[STEERING], security={"type": "NONE"}))])
        self.assertEqual(self.calls.count(("GET", STEERING)), 3)
        self.check_cli(dict(kind=self.isolate), device_action=True)

    def test_cli_restrict(self):
        self.after[STEERING]["internetOnly"] = True
        args = ["apply-setting", self.restrict, *ROUTER]
        self.assertEqual(self.launch(args)[1]["after_proposed"], {"APIsolate": True, "internetOnly": True})
        for flags in ([ENABLE, FLAG, self.restrict], [ENABLE, "--confirm", FLAG, self.isolate],
                      [ENABLE, "--confirm", FLAG, self.restrict, "--http"], [FLAG, self.restrict, "--confirm"]):
            self.launch(args + flags)
        self.assertFalse(self.writes)
        code, result = self.launch(args + [ENABLE, FLAG, self.restrict, "--confirm"])
        self.assertEqual(code, 0)
        self.assertFalse(result["restart_requested"])
        self.assertEqual(self.writes, [("PUT", STEERING, dict(self.after[STEERING], security={"type": "NONE"}))])
        self.check_mcp(dict(kind=self.restrict), device_action=True)

    def test_refuse_unsafe_profiles(self):
        for override in (dict(active=False), dict(security={"type": "WPA2-PSK"}),
                         dict(security={"type": "NONE", "personal": {"password": "private-label"}}),
                         dict(unknown=True), dict(APIsolate=True), dict(internetOnly=True)):
            with patch.dict(self.data, {STEERING: dict(self.profile, **override)}):
                self.assertTrue(self.perform()[0]["isError"])
        for path, bad in (("/wifi/wps", {"status": "In Progress"}), ("/wifi/1/radio", {"active": False}),
                          ("/wifi/1/ssid/0", dict(self.data["/wifi/1/ssid/0"], security={"type": "WPA3-SAE"})),
                          ("/wifi/0/ssid/0", dict(self.data["/wifi/0/ssid/0"], name="other"))):
            with patch.dict(self.data, {path: bad}):
                self.assertTrue(self.perform()[0]["isError"])
        self.assertTrue(self.perform(active=False)[0]["isError"])
        self.assertFalse(self.writes)

    def test_shared_restricted_band_before_approval(self):
        self.stale["/wifi/1/radio"] = dict(active=True, olsWifi=dict(airMode=2))
        first, last = self.perform()
        self.assertIn("preview_id", str(first))
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_inconsistent_band_list(self):
        path = "/wifi/1/ssid"
        self.data[path] = [dict(self.data[path][0], securityType="WPA2-PSK")]
        self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_stale_profile(self):
        self.stale[STEERING] = dict(self.profile, hiddenSSID=True)
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_radio_drift(self):
        self.after["/wifi/1/radio"] = dict(active=True, changed=True)
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)

    def test_timeout(self):
        self.fail_write = True
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.calls.count(("GET", STEERING)), 3)

    def shared_change(self, kind, **fields):
        first, last, replay = self.launch(MCP + [ENABLE, FLAG, kind],
                                         call("preview_router_setting", dict(kind=kind, **fields)),
                                         approval(), approval())
        self.assertTrue(replay["isError"])
        for secret in ("private-label", "new-private"):
            self.assertNotIn(secret, str((first, last, replay)))
        return first, last

    def rename_after(self, bands):
        self.after[STEERING] = dict(self.profile, name="new-private")
        for index in bands:
            path = f"/wifi/{index}/ssid"
            self.after[path] = [dict(self.data[path][0], name="new-private"), *self.data[path][1:]]
            self.after[path + "/0"] = dict(self.data[path + "/0"], name="new-private")

    @patch.dict(os.environ, JCOM_SHARED_SSID="new-private")
    def test_shared_rename(self):
        self.data["/wifi/1/ssid"].append(dict(type="guest", index=1, name="guest", active=False))
        self.rename_after([0, 1])
        first, last = self.shared_change("rename_shared_wifi")
        self.assertEqual(json.loads(first["content"][0]["text"])["after_proposed"], {"name_changed": True})
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(self.writes, [("PUT", STEERING, dict(self.after[STEERING], security={"type": "NONE"}))])

    @patch.dict(os.environ, JCOM_SHARED_SSID="new-private")
    def test_shared_rename_cli_partial(self):
        self.rename_after([0])
        args = ["apply-setting", "rename_shared_wifi", *ROUTER]
        code, dry = self.launch(args)
        self.assertEqual(code, 0)
        self.assertEqual(dry["status"], "preview_only")
        self.assertNotIn("new-private", str(dry))
        self.assertFalse(self.writes)
        code, result = self.launch(args + [ENABLE, FLAG, "rename_shared_wifi", "--confirm"])
        self.assertNotEqual(code, 0)
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)

    def test_shared_rename_rejects_ambiguous_or_remote_names(self):
        self.data["/wifi/1/ssid"].append(dict(type="guest", index=1, name="Guest", active=False))
        for value in ("", "PRIVATE-LABEL", "guest", "name with spaces", "a"*33):
            with patch.dict(os.environ, JCOM_SHARED_SSID=value):
                self.assertTrue(self.shared_change("rename_shared_wifi")[0]["isError"])
        with patch.dict(os.environ, JCOM_SHARED_SSID="valid"):
            self.assertTrue(self.shared_change("rename_shared_wifi", name="other")[0]["isError"])
            del self.data["/wifi/1/ssid"][1]["name"]
            self.assertTrue(self.shared_change("rename_shared_wifi")[0]["isError"])
        self.assertFalse(self.writes)

    @patch.dict(os.environ, JCOM_SHARED_SSID="new-private")
    def test_shared_rename_rejects_changed_local_name(self):
        original = self.transport

        def transport(req, timeout):
            if self.calls.count(("GET", STEERING)) == 1 and req.full_url.endswith(STEERING):
                os.environ["JCOM_SHARED_SSID"] = "second"
            return original(req, timeout)

        self.transport = transport
        self.assertTrue(self.shared_change("rename_shared_wifi")[1]["isError"])
        self.assertFalse(self.writes)

    def test_shared_hide(self):
        self.after[STEERING] = dict(self.profile, hiddenSSID=True)
        first, last = self.shared_change("hide_shared_wifi")
        self.assertEqual(json.loads(first["content"][0]["text"])["after_proposed"], {"hiddenSSID": True})
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(self.writes, [("PUT", STEERING, dict(self.after[STEERING], security={"type": "NONE"}))])
        self.check_cli(dict(kind="hide_shared_wifi"), device_action=True)

    def test_shared_show_requires_separate_opt_in(self):
        self.data[STEERING] = dict(self.profile, hiddenSSID=True)
        self.after[STEERING] = self.profile
        args = ["apply-setting", "show_shared_wifi", *ROUTER, ENABLE, "--confirm", FLAG]
        self.assertNotEqual(self.launch(args + ["hide_shared_wifi"])[0], 0)
        self.assertFalse(self.writes)
        code, result = self.launch(args + ["show_shared_wifi"])
        self.assertEqual(code, 0)
        self.assertIn("第三者", str(result["warnings"]))
        self.assertEqual(self.writes, [("PUT", STEERING, dict(self.profile, security={"type": "NONE"}))])
        self.check_mcp(dict(kind="show_shared_wifi"), device_action=True)

    def prepare_release(self, internet_only):
        current = dict(self.profile, APIsolate=True, internetOnly=internet_only)
        self.data[STEERING] = current
        self.after[STEERING] = dict(self.profile, APIsolate=internet_only)
        for index in range(2):
            path = f"/wifi/{index}/ssid"
            detail = dict(current, type="primary", index=0, webUIAccess=False)
            self.data.update({path: [detail], path + "/0": detail, path + "/0/accessControl": EMPTY})

    def protected_shared(self):
        security = dict(type="WPA3-SAE", personal=dict(encryption="AES", password="private-session"))
        self.data[STEERING] = dict(self.profile, security=security)
        for index in range(2):
            path = f"/wifi/{index}/ssid"
            row = dict(self.data[path][0], security=security)
            self.data.update({path: [row], path + "/0": row})

    def test_enterprise_shared_requires_matching_servers_but_ignores_keys(self):
        self.data[STEERING] = dict(self.profile, security=enterprise())
        for index in range(2):
            path = f"/wifi/{index}/ssid"
            row = dict(self.data[path][0], security=enterprise(port="1812", key="other-private"))
            self.data.update({path: [row], path + "/0": row})
        first, last = self.shared_change(self.isolate)
        self.assertEqual(json.loads(first["content"][0]["text"])["status"], "review")
        self.assertTrue(last["isError"])
        for hidden in ("private", "192.0.2.", "1812", "preview_id"):
            self.assertNotIn(hidden, str((first, last)))
        for fields in (dict(port=1813), dict(server="192.0.2.26")):
            mismatch = dict(row, security=enterprise(**fields))
            with patch.dict(self.data, {path: [mismatch], path + "/0": mismatch}):
                self.assertTrue(self.shared_change(self.isolate)[0]["isError"])
        self.assertFalse(self.writes)

    def test_protected_shared_no_approval(self):
        self.protected_shared()
        first, last = self.shared_change(self.restrict)
        plan = json.loads(first["content"][0]["text"])
        self.assertEqual(plan["status"], "review")
        self.assertEqual(plan["after_proposed"], dict(security="WPA3-SAE", APIsolate=True, internetOnly=True))
        self.assertNotIn("preview_id", plan)
        self.assertNotIn("private-", str((first, last)))
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    @patch.dict(os.environ, JCOM_SHARED_SSID="new-private")
    def test_protected_shared_rename_cli(self):
        self.protected_shared()
        kind = "rename_shared_wifi"
        code, plan = self.launch(["apply-setting", kind, *ROUTER, ENABLE, FLAG, kind, "--confirm"])
        self.assertEqual(code, 1)
        self.assertTrue(plan["after_proposed"]["name_changed"])
        self.assertFalse(plan["can_apply"])
        self.assertNotIn("private", str(plan))
        self.assertFalse(self.writes)

    def test_protected_shared_mismatch_and_unknown_web_access_rejected(self):
        self.protected_shared()
        path = "/wifi/1/ssid"
        for extra in (dict(hiddenSSID=True), dict(security=self.profile["security"]),
                      dict(security=dict(type="WPA3-SAE", personal=dict(encryption="TKIP")))):
            detail = dict(self.data[path][0], **extra)
            with patch.dict(self.data, {path: [detail], path + "/0": detail}):
                self.assertTrue(self.shared_change(self.isolate)[0]["isError"])
        self.data["/wifi/0/ssid/0/accessControl"] = EMPTY
        self.data[STEERING]["active"] = False
        self.assertTrue(self.shared_change("enable_band_steering")[0]["isError"])
        self.assertFalse(self.writes)

    def prepare_steering(self):
        self.prepare_release(False)
        self.after[STEERING] = self.data[STEERING]
        self.data[STEERING] = dict(self.data[STEERING], active=False)

    def prepare_protected_steering(self, security):
        self.prepare_steering()
        self.data[STEERING]["security"] = security
        for index in range(2):
            path = f"/wifi/{index}/ssid"
            detail = dict(self.data[path][0], security=security)
            self.data.update({path: [detail], path + "/0": detail})

    def test_protected_steering_review_only_cli_mcp(self):
        kind = "enable_band_steering"
        personal = dict(type="WPA3-SAE", personal=dict(encryption="AES", password="private-session"))
        for security in (personal, enterprise()):
            self.prepare_protected_steering(security)
            first, last = self.shared_change(kind)
            self.assertTrue(last["isError"])
            plan = json.loads(first["content"][0]["text"])
            code, cli = self.launch(["apply-setting", kind, *ROUTER, ENABLE, FLAG, kind, "--confirm"])
            self.assertEqual(code, 1)
            for result in (plan, cli):
                self.assertEqual(result["status"], "review")
                self.assertEqual(result["before"], dict(band_steering=False, security=security["type"]))
                self.assertEqual(result["after_proposed"], dict(band_steering=True, security=security["type"]))
                self.assertFalse(result["can_apply"] or result["write_attempted"])
                for hidden in ("preview_id", "private", "192.0.2.", "1812"):
                    self.assertNotIn(hidden, str(result))
            self.assertFalse(self.writes)

    def test_protected_steering_rejects_different_radius_or_control(self):
        self.prepare_protected_steering(enterprise())
        path = "/wifi/1/ssid"
        row = dict(self.data[path][0], security=enterprise(port=1813))
        with patch.dict(self.data, {path: [row], path + "/0": row}):
            self.assertTrue(self.shared_change("enable_band_steering")[0]["isError"])
        self.data[path + "/0/accessControl"] = dict(EMPTY, active=True)
        self.assertTrue(self.shared_change("enable_band_steering")[0]["isError"])
        self.assertFalse(self.writes)

    def test_enable_steering_mcp(self):
        self.prepare_steering()
        first, last = self.shared_change("enable_band_steering")
        self.assertTrue(json.loads(first["content"][0]["text"])["after_proposed"]["band_steering"])
        result = json.loads(last["content"][0]["text"])
        self.assertTrue(result["changes_applied"])
        self.assertFalse(result["restart_requested"])
        self.assertEqual(self.writes, [("PUT", STEERING, dict(self.after[STEERING], security={"type": "NONE"}))])
        for index in range(2):
            self.assertEqual(self.calls.count(("GET", f"/wifi/{index}/ssid/0/accessControl")), 3)

    def test_enable_steering_cli_gates(self):
        self.prepare_steering()
        kind = "enable_band_steering"
        args = ["apply-setting", kind, *ROUTER]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertNotEqual(self.launch(args + [ENABLE, "--confirm", FLAG, self.isolate])[0], 0)
        self.assertFalse(self.writes)
        code, result = self.launch(args + [ENABLE, "--confirm", FLAG, kind])
        self.assertEqual(code, 0)
        self.assertTrue(result["changes_applied"])
        self.assertNotIn("private-label", str(result))
        self.assertEqual(len(self.writes), 1)

    def test_enable_steering_refuses_mismatch_or_credentials(self):
        self.prepare_steering()
        path = "/wifi/1/ssid"
        original = self.data[path + "/0"]
        for change in (dict(hiddenSSID=True), dict(APIsolate=False), dict(internetOnly=True),
                       dict(security={"type": "WPA2_PSK"}), dict(webUIAccess=True), dict(password="private-label"),
                       dict(active=False), dict(name="other"), dict(extra=True)):
            detail = dict(original, **change)
            self.data[path] = [detail]
            self.data[path + "/0"] = detail
            self.assertTrue(self.shared_change("enable_band_steering")[0]["isError"])
        self.assertFalse(self.writes)

    def test_enable_steering_stale_acl(self):
        self.prepare_steering()
        self.stale["/wifi/0/ssid/0/accessControl"] = dict(EMPTY, active=True)
        first, last = self.shared_change("enable_band_steering")
        self.assertNotIn("isError", first)
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_enable_steering_no_retry_for_readback_drift(self):
        self.prepare_steering()
        self.after["/wifi/1/radio"] = dict(active=True, channel=36)
        _, last = self.shared_change("enable_band_steering")
        self.assertIn("write_outcome_uncertain", str(last))
        self.assertEqual(len(self.writes), 1)

    def test_enable_steering_rejects_already_active_and_other_edits(self):
        self.prepare_steering()
        self.assertTrue(self.shared_change(self.isolate)[0]["isError"])
        self.data[STEERING] = self.after[STEERING]
        self.assertTrue(self.shared_change("enable_band_steering")[0]["isError"])
        self.assertFalse(self.writes)

    def test_shared_release_preserves_isolation(self):
        self.prepare_release(True)
        first, last = self.shared_change("disable_shared_wifi_internet_only")
        preview = json.loads(first["content"][0]["text"])
        self.assertEqual(preview["after_proposed"], dict(internetOnly=False, APIsolate=True))
        self.assertIn("LAN", str(preview["warnings"]))
        self.assertEqual(preview["expires_in_seconds"], 30)
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(self.writes, [("PUT", STEERING, dict(self.after[STEERING], security={"type": "NONE"}))])
        for index in range(2):
            self.assertEqual(self.calls.count(("GET", f"/wifi/{index}/ssid/0/accessControl")), 3)
        self.check_cli(dict(kind="disable_shared_wifi_internet_only"), device_action=True)

    def test_shared_isolation_release_cli(self):
        self.prepare_release(False)
        kind = "disable_shared_wifi_isolation"
        args = ["apply-setting", kind, *ROUTER]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        for other in (self.isolate, "disable_shared_wifi_internet_only", "disable_active_primary_isolation"):
            self.assertNotEqual(self.launch(args + [ENABLE, FLAG, other, "--confirm"])[0], 0)
        self.assertFalse(self.writes)
        code, result = self.launch(args + [ENABLE, FLAG, kind, "--confirm"])
        self.assertEqual(code, 0)
        self.assertFalse(result["restart_requested"])
        self.assertIn("第三者", str(result["warnings"]))
        self.assertEqual(self.writes, [("PUT", STEERING, dict(self.profile, security={"type": "NONE"}))])
        self.check_mcp(dict(kind=kind), device_action=True)

    def test_shared_release_guards(self):
        self.prepare_release(True)
        self.assertTrue(self.shared_change("disable_shared_wifi_isolation")[0]["isError"])
        kind = "disable_shared_wifi_internet_only"
        for index in range(2):
            path = f"/wifi/{index}/ssid/0"
            for override in (dict(webUIAccess=True), dict(accessControl=True), dict(APIsolate=False),
                             dict(internetOnly=False)):
                self.prepare_release(True)
                self.data[path].update(override)
                self.assertTrue(self.shared_change(kind)[0]["isError"])
            self.prepare_release(True)
            del self.data[path]["webUIAccess"]
            self.assertTrue(self.shared_change(kind)[0]["isError"])
            self.prepare_release(True)
            self.data[path + "/accessControl"] = dict(EMPTY, active=True)
            self.assertTrue(self.shared_change(kind)[0]["isError"])
        self.assertFalse(self.writes)

    def test_shared_release_acl_drift(self):
        self.prepare_release(True)
        self.stale["/wifi/1/ssid/0/accessControl"] = dict(EMPTY, allow=not EMPTY["allow"])
        self.assertTrue(self.shared_change("disable_shared_wifi_internet_only")[1]["isError"])
        self.assertFalse(self.writes)

    def test_shared_release_uncertain_readback(self):
        self.prepare_release(True)
        self.after[STEERING] = self.profile
        _, last = self.shared_change("disable_shared_wifi_internet_only")
        self.assertIn("write_outcome_uncertain", str(last))
        self.assertEqual(len(self.writes), 1)
