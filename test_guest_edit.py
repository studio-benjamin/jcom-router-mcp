import json
import os
from unittest.mock import patch

from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, approval, call
from test_guest_delete import FLAG, TARGET, OTHER, ACL, EMPTY
from test_wireless import BANDS, MAIN, PATH

THIRD = "/wifi/2/ssid"
ROW = dict(type="guest", index=1, active=False, name="private-label", hiddenSSID=False,
           APIsolate=False, internetOnly=False, security=dict(type="NONE", personal=None, enterprise=None))
CHANGE = dict(kind="set_guest_hidden", interface_id=0, ssid_index=1, active=True)


RENAME = dict(kind="rename_guest_wifi", interface_id=0, ssid_index=1)
SUMMARY = dict(type="guest", index=1, active=False, name="private-label", securityType="NONE", password="")


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data["/gateway/about"]["serialNo"] = "private-label"
        self.data.update({"/wifi": BANDS, PATH: [MAIN, ROW], OTHER: [MAIN], THIRD: [MAIN], TARGET: ROW, ACL: EMPTY})
        self.expected = dict(ROW, hiddenSSID=True)
        self.after.update({PATH: [MAIN, self.expected], TARGET: self.expected})

    def perform(self, change=CHANGE):
        replies = self.launch(MCP + [ENABLE, FLAG, change["kind"]],
                              call("preview_router_setting", change), approval(), approval())
        self.assertNotIn("private-label", json.dumps(replies))
        self.assertTrue(replies[2]["isError"])
        return replies[:2]

    def protected_guest(self, mode="WPA2-PSK", live=False):
        summary = dict(SUMMARY, active=live, securityType=mode, password="private-summary")
        detail = dict(ROW, active=live, security=dict(type=mode, enterprise=None,
                      personal=dict(encryption="AES", password="private-key")))
        self.data.update({PATH: [MAIN, summary], TARGET: detail})

    def test_enterprise_guest_summary_only_mode(self):
        mode = "WPA2/WPA-Enterprise"
        self.data[PATH] = [MAIN, dict(SUMMARY, securityType=mode)]
        radius = dict(server="192.0.2.25", port=1812, key="private-key")
        self.data[TARGET] = dict(ROW, security=dict(type=mode, enterprise=dict(encryption="AES", radius=radius)))
        first, last = self.perform()
        plan = json.loads(first["content"][0]["text"])
        self.assertEqual(plan["status"], "review")
        self.assertFalse(plan["can_apply"])
        self.assertTrue(last["isError"])
        for hidden in ("192.0.2.", "1812", "private-key", "preview_id"):
            self.assertNotIn(hidden, str((first, last)))
        radius["port"] = 0
        self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_protected_guest_mcp_review(self):
        for mode in ("WPA2-PSK", "WPA2/WPA-PSK", "WPA3-SAE", "WPA3-SAE/WPA2-PSK"):
            self.protected_guest(mode, live=True)
            first, last = self.perform(dict(RENAME, kind="restrict_active_guest_to_internet"))
            plan = json.loads(first["content"][0]["text"])
            self.assertEqual(plan["after_proposed"], dict(active=True, security=mode, APIsolate=True, internetOnly=True))
            self.assertEqual(plan["status"], "review")
            self.assertFalse(plan["can_apply"] or plan["write_attempted"])
            self.assertNotIn("preview_id", plan)
            self.assertNotIn("private-", str((first, last)))
            self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_protected_guest_cli_review(self):
        self.protected_guest()
        args = ["apply-setting", CHANGE["kind"], *ROUTER, "--interface-id", "0", "--ssid-index", "1",
                "--active", "on"]
        for flags, expected in (([], 0), ([ENABLE, FLAG, CHANGE["kind"], "--confirm"], 1)):
            code, plan = self.launch(args + flags)
            self.assertEqual(code, expected)
            self.assertEqual(plan["status"], "review")
            self.assertTrue(plan["after_proposed"]["hiddenSSID"])
            self.assertNotIn("private-", str(plan))
        self.assertFalse(self.writes)

    def test_protected_guest_invalid(self):
        self.protected_guest()
        with patch.dict(self.data, {ACL: dict(EMPTY, active=True)}):
            self.assertTrue(self.perform()[0]["isError"])
        with patch.dict(self.data, {PATH: [MAIN, SUMMARY]}):
            self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_open_approval_rejects_protected_guest(self):
        self.protected_guest()
        self.stale.update({PATH: self.data[PATH], TARGET: self.data[TARGET]})
        self.data.update({PATH: [MAIN, ROW], TARGET: ROW})
        first, last = self.perform()
        self.assertIn("preview_id", str(first))
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_single_put(self):
        first, reply = self.perform()
        self.assertEqual(json.loads(first["content"][0]["text"])["after_proposed"],
                         dict(active=False, hiddenSSID=True))
        self.assertEqual(json.loads(reply["content"][0]["text"])["status"], "applied_readback_verified")
        self.assertEqual(self.writes, [("PUT", TARGET, self.expected)])
        self.check_cli(CHANGE, device_action=True)

    def test_cli_isolation(self):
        kind = "set_guest_isolation"
        args = ["apply-setting", kind, *ROUTER, "--interface-id", "0", "--ssid-index", "1", "--active", "on"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertNotEqual(self.launch(args + [ENABLE, "--confirm"])[0], 0)
        self.assertFalse(self.writes)
        body = dict(ROW, APIsolate=True)
        self.after.update({PATH: [MAIN, body], TARGET: body})
        self.assertEqual(self.launch(args + [ENABLE, FLAG, kind, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("PUT", TARGET, body)])
        self.check_mcp(dict(CHANGE, kind=kind), device_action=True)

    def test_reject_unknown_or_protected(self):
        for override in (dict(active=True), dict(type="primary"), dict(password="private-label"),
                         dict(security=dict(type="WPA2-PSK")), dict(hiddenSSID=True), dict(APIsolate=0),
                         dict(security=dict(ROW["security"], personal=dict(password="private-label")))):
            row = dict(ROW, **override)
            self.data.update({PATH: [MAIN, row], TARGET: row})
            self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_stale(self):
        row = dict(ROW, name="changed")
        self.stale.update({PATH: [MAIN, row], TARGET: row})
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_uncertain_response(self):
        self.fail_write = True
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.calls.count(("GET", TARGET)), 3)

    def test_other_band_changed(self):
        self.after[OTHER] = [dict(MAIN, active=False)]
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)

    @patch.dict(os.environ, JCOM_GUEST_SSID="local-only")
    def test_rename_summary_and_detail(self):
        self.data[PATH] = [MAIN, SUMMARY]
        body = dict(ROW, name="local-only")
        self.after.update({PATH: [MAIN, dict(SUMMARY, name="local-only")], TARGET: body})
        replies = self.perform(RENAME)
        self.assertNotIn("local-only", str(replies))
        self.assertEqual(json.loads(replies[0]["content"][0]["text"])["after_proposed"],
                         dict(active=False, name_changed=True))
        self.assertIn("applied_readback_verified", str(replies[1]))
        self.assertEqual(self.writes, [("PUT", TARGET, body)])
        self.check_cli(RENAME, device_action=True)

    @patch.dict(os.environ, JCOM_GUEST_SSID="local-only")
    def test_rename_cli_preview(self):
        args = ["apply-setting", RENAME["kind"], *ROUTER, "--interface-id", "0", "--ssid-index", "1"]
        code, result = self.launch(args)
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "preview_only")
        self.assertNotIn("local-only", str(result))
        self.assertFalse(self.writes)

    def test_reject_invalid_or_duplicate_name(self):
        self.data[OTHER] = [dict(MAIN, name="other")]
        for name in ("", "x"*33, "x\n", "OTHER", "private-label", "a b"):
            with patch.dict(os.environ, JCOM_GUEST_SSID=name):
                self.assertTrue(self.perform(RENAME)[0]["isError"])
        self.assertFalse(self.writes)

    def test_name_bound_to_approval(self):
        with patch("guest_edit._new_name", side_effect=["one", "two"]):
            self.assertTrue(self.perform(RENAME)[1]["isError"])
        self.assertFalse(self.writes)

    def test_summary_does_not_need_flag(self):
        self.data[PATH] = self.after[PATH] = [MAIN, SUMMARY]
        self.assertIn("applied_readback_verified", str(self.perform()[1]))
        self.assertEqual(self.writes, [("PUT", TARGET, self.expected)])

    def test_reject_summary_mismatch(self):
        for override in (dict(password="private-label"), dict(hiddenSSID=0), dict(securityType="WPA2-PSK"),
                         dict(hiddenSSID=True), dict(unknown=True)):
            self.data[PATH] = [MAIN, dict(SUMMARY, **override)]
            self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_internet_only_enables_isolation_in_same_put(self):
        body = dict(ROW, APIsolate=True, internetOnly=True)
        self.after.update({PATH: [MAIN, body], TARGET: body})
        first, reply = self.perform(dict(CHANGE, kind="set_guest_internet_only"))
        plan = json.loads(first["content"][0]["text"])
        self.assertEqual(plan["after_proposed"], dict(active=False, APIsolate=True, internetOnly=True))
        self.assertFalse(plan["before"]["APIsolate"])
        self.assertFalse(plan["before"]["internetOnly"])
        self.assertIn("applied_readback_verified", str(reply))
        self.assertEqual(self.writes, [("PUT", TARGET, body)])

    def test_internet_only_off_keeps_isolation_cli(self):
        kind = "set_guest_internet_only"
        args = ["apply-setting", kind, *ROUTER, "--interface-id", "0", "--ssid-index", "1", "--active", "off"]
        self.data.update({PATH: [MAIN, SUMMARY], TARGET: dict(ROW, APIsolate=True, internetOnly=True)})
        body = dict(ROW, APIsolate=True)
        self.after.update({PATH: [MAIN, SUMMARY], TARGET: body})
        plan = self.launch(args)[1]
        self.assertEqual(plan["after_proposed"], dict(active=False, APIsolate=True, internetOnly=False))
        self.assertIn("LAN", str(plan["warnings"]))
        self.assertNotEqual(self.launch(args + [ENABLE, FLAG, "set_guest_isolation", "--confirm"])[0], 0)
        self.assertFalse(self.writes)
        self.assertEqual(self.launch(args + [ENABLE, FLAG, kind, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("PUT", TARGET, body)])

    def test_internet_only_rejects_conflicts(self):
        for isolation, kind in ((False, "set_guest_internet_only"), (True, "set_guest_isolation")):
            row = dict(ROW, internetOnly=True, APIsolate=isolation)
            self.data.update({PATH: [MAIN, row], TARGET: row})
            self.assertTrue(self.perform(dict(CHANGE, kind=kind, active=False))[0]["isError"])
        self.assertFalse(self.writes)

    def test_internet_only_partial_apply_no_retry(self):
        partial = dict(ROW, internetOnly=True)
        self.after.update({PATH: [MAIN, partial], TARGET: partial})
        _, reply = self.perform(dict(CHANGE, kind="set_guest_internet_only"))
        self.assertIn("write_outcome_uncertain", str(reply))
        self.assertEqual(len(self.writes), 1)

    def test_internet_only_stale_isolation(self):
        changed = dict(ROW, APIsolate=True)
        self.stale.update({PATH: [MAIN, changed], TARGET: changed})
        self.assertTrue(self.perform(dict(CHANGE, kind="set_guest_internet_only"))[1]["isError"])
        self.assertFalse(self.writes)


class ActiveGuestTests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data["/gateway/about"]["serialNo"] = "private-label"
        self.data["/wifi/0/radio"] = dict(active=True)
        self.row = dict(ROW, active=True)
        self.data.update({"/wifi": BANDS, PATH: [MAIN, self.row], OTHER: [MAIN], THIRD: [MAIN], TARGET: self.row, ACL: EMPTY})
        self.change = dict(RENAME, kind="restrict_active_guest_to_internet")

    def perform(self, **extra):
        change = dict(self.change, **extra)
        replies = self.launch(MCP + [ENABLE, FLAG, self.change["kind"]],
                              call("preview_router_setting", change), approval(), approval())
        self.assertNotIn("private-label", json.dumps(replies))
        self.assertTrue(replies[2]["isError"])
        return replies[:2]

    def test_active_guest_rejects_unavailable_band(self):
        for radio in (dict(active=False), dict(active=True, olsWifi={"airMode": 3}),
                      dict(active=True, olsWifi={"airMode": True}), dict(active=True, failure=True)):
            self.data["/wifi/0/radio"] = radio
            self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_active_guest_radio_changed_before_write(self):
        self.stale["/wifi/0/radio"] = dict(active=True, olsWifi={"airMode": 4})
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_active_guest_radio_changed_after_write(self):
        expected = dict(self.row, APIsolate=True, internetOnly=True)
        self.after.update({PATH: [MAIN, expected], TARGET: expected,
                           "/wifi/0/radio": dict(active=True, olsWifi={"airMode": 2})})
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)

    def test_internet_only_and_isolation(self):
        expected = dict(self.row, APIsolate=True, internetOnly=True)
        self.after.update({PATH: [MAIN, expected], TARGET: expected})
        first, last = self.perform()
        result = json.loads(first["content"][0]["text"])
        self.assertEqual(result["after_proposed"], dict(active=True, APIsolate=True, internetOnly=True))
        self.assertIn("途切れる", str(result["warnings"]))
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(self.writes, [("PUT", TARGET, expected)])
        self.check_cli(self.change, device_action=True)

    def test_cli_isolate_requires_own_opt_in(self):
        kind = "isolate_active_guest"
        args = ["apply-setting", kind, *ROUTER, "--interface-id", "0", "--ssid-index", "1"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        for flags in ([ENABLE], [ENABLE, FLAG, "set_guest_isolation"], [ENABLE, FLAG, kind, "--http"]):
            self.launch(args + flags + ["--confirm"])
        self.assertFalse(self.writes)
        expected = dict(self.row, APIsolate=True)
        self.after.update({PATH: [MAIN, expected], TARGET: expected})
        self.assertEqual(self.launch(args + [ENABLE, FLAG, kind, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("PUT", TARGET, expected)])
        self.check_mcp(dict(RENAME, kind=kind), device_action=True)

    def test_reject_other_states_and_extra_fields(self):
        self.assertTrue(self.perform(active=False)[0]["isError"])
        for override in (dict(active=False), dict(type="primary"), dict(internetOnly=True),
                         dict(accessControl=True), dict(security=dict(type="WPA2-PSK")),
                         dict(password="private-label")):
            row = dict(self.row, **override)
            self.data.update({PATH: [MAIN, row], TARGET: row})
            self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_changed_after_preview(self):
        self.stale[TARGET] = dict(self.row, active=False)
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_partial_readback_no_retry(self):
        partial = dict(self.row, internetOnly=True)
        self.after.update({PATH: [MAIN, partial], TARGET: partial})
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)

    @patch.dict(os.environ, JCOM_GUEST_SSID="local-only")
    def test_active_rename_retains_profile_and_checks_all_bands(self):
        self.change["kind"] = "rename_active_guest_wifi"
        expected = dict(self.row, name="local-only")
        self.after.update({PATH: [MAIN, expected], TARGET: expected})
        first, last = self.perform()
        self.assertNotIn("local-only", str((first, last)))
        self.assertEqual(json.loads(first["content"][0]["text"])["after_proposed"],
                         dict(active=True, name_changed=True))
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(self.writes, [("PUT", TARGET, expected)])
        self.assertEqual(self.calls.count(("GET", THIRD)), 3)
        self.check_cli(self.change, device_action=True)

    @patch.dict(os.environ, JCOM_GUEST_SSID="local-only")
    def test_third_band_collision_after_approval(self):
        self.change["kind"] = "rename_active_guest_wifi"
        self.stale[THIRD] = [dict(MAIN, name="LOCAL-ONLY")]
        first, last = self.perform()
        self.assertIn("preview_id", str(first))
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_active_name_bound_to_preview(self):
        self.change["kind"] = "rename_active_guest_wifi"
        with patch("guest_edit._new_name", side_effect=["first-name", "second-name"]):
            self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_active_hidden_cli_approval(self):
        kind = "set_active_guest_hidden"
        args = ["apply-setting", kind, *ROUTER, "--interface-id", "0", "--ssid-index", "1", "--active", "on"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertNotEqual(self.launch(args + [ENABLE, FLAG, "set_guest_hidden", "--confirm"])[0], 0)
        self.assertFalse(self.writes)
        expected = dict(self.row, hiddenSSID=True)
        self.after.update({PATH: [MAIN, expected], TARGET: expected})
        self.assertEqual(self.launch(args + [ENABLE, FLAG, kind, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("PUT", TARGET, expected)])

    def test_show_active_guest_warns_and_checks_third_band(self):
        self.change.update(kind="set_active_guest_hidden", active=False)
        self.row["hiddenSSID"] = True
        expected = dict(self.row, hiddenSSID=False)
        self.after.update({PATH: [MAIN, expected], TARGET: expected, THIRD: [dict(MAIN, active=False)]})
        first, last = self.perform()
        self.assertIn("周囲", json.loads(first["content"][0]["text"])["warnings"][0])
        self.assertIn("write_outcome_uncertain", str(last))
        self.assertEqual(self.writes, [("PUT", TARGET, expected)])


class GuestIsolationOffTests(MockRouterCase):
    kind = "disable_active_guest_isolation"
    internet_only = False
    proposed = dict(active=True, APIsolate=False)
    wrong_permission = "isolate_active_guest"

    def setUp(self):
        super().setUp()
        self.change = dict(RENAME, kind=self.kind)
        self.data["/gateway/about"]["serialNo"] = "private-label"
        self.data["/wifi/0/radio"] = dict(active=True)
        self.row = dict(ROW, active=True, APIsolate=True, webUIAccess=False, internetOnly=self.internet_only)
        self.data.update({"/wifi": BANDS, PATH: [MAIN, self.row], OTHER: [MAIN],
                          THIRD: [MAIN], TARGET: self.row, ACL: EMPTY})
        self.expected = dict(self.row, **self.proposed)
        self.after.update({PATH: [MAIN, self.expected], TARGET: self.expected})

    def perform(self, **extra):
        return self.launch(MCP + [ENABLE, FLAG, self.kind],
                           call("preview_router_setting", dict(self.change, **extra)), approval(), approval())

    def test_scoped_mcp_release(self):
        first, last, replay = self.perform()
        preview = json.loads(first["content"][0]["text"])
        self.assertEqual(preview["expires_in_seconds"], 30)
        self.assertTrue(preview["before"]["APIsolate"])
        self.assertEqual(preview["after_proposed"], self.proposed)
        if self.internet_only:
            self.assertTrue(preview["before"]["internetOnly"])
            self.assertIn("LAN", str(preview["warnings"]))
        self.assertIn("第三者", str(preview["warnings"]))
        self.assertIn("applied_readback_verified", str(last))
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("PUT", TARGET, self.expected)])
        self.assertEqual(self.calls.count(("GET", THIRD)), 3)

    def test_cli_requires_separate_permission(self):
        args = ["apply-setting", self.kind, *ROUTER, "--interface-id", "0", "--ssid-index", "1"]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        for flags in ([ENABLE], [ENABLE, FLAG, self.wrong_permission], [ENABLE, FLAG, self.kind, "--http"]):
            self.launch(args + flags + ["--confirm"])
        self.assertFalse(self.writes)
        self.assertEqual(self.launch(args + [ENABLE, FLAG, self.kind, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("PUT", TARGET, self.expected)])

    def test_incompatible_or_already_off(self):
        self.assertTrue(self.perform(active=False)[0]["isError"])
        self.data[TARGET] = {k: v for k, v in self.row.items() if k != "webUIAccess"}
        self.data[PATH] = [MAIN, self.data[TARGET]]
        self.assertTrue(self.perform()[0]["isError"])
        for override in (dict(internetOnly=not self.internet_only), dict(APIsolate=False), dict(webUIAccess=True),
                         dict(accessControl=True), dict(active=False), dict(security=dict(type="WPA2-PSK"))):
            row = dict(self.row, **override)
            self.data.update({PATH: [MAIN, row], TARGET: row})
            self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_drift_and_failed_readback(self):
        self.stale[THIRD] = [dict(MAIN, active=not MAIN["active"])]
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)
        self.calls.clear()
        self.stale.clear()
        self.after[ACL] = dict(EMPTY, active=True)
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)


class GuestInternetOnlyOffTests(GuestIsolationOffTests):
    kind = "disable_active_guest_internet_only"
    internet_only = True
    proposed = dict(active=True, APIsolate=True, internetOnly=False)
    wrong_permission = "disable_active_guest_isolation"

    def test_reject_inverse_permission(self):
        first, last = self.launch(MCP + [ENABLE, FLAG, "restrict_active_guest_to_internet"],
                                  call("preview_router_setting", self.change), approval())
        self.assertNotIn("applied_readback_verified", str((first, last)))
        self.assertFalse(self.writes)

    def test_unexpected_isolation_loss(self):
        changed = dict(self.expected, APIsolate=False)
        self.after.update({PATH: [MAIN, changed], TARGET: changed})
        _, last, replay = self.perform()
        self.assertIn("write_outcome_uncertain", str(last))
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("PUT", TARGET, self.expected)])
