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

    def test_hidden(self):
        first, last = self.perform()
        self.assertEqual(json.loads(first["content"][0]["text"])["expires_in_seconds"], 30)
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(self.writes, [("PUT", TARGET, dict(MAIN, hiddenSSID=True, security={"type": "NONE"}))])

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

    @patch.dict(os.environ, JCOM_PRIMARY_SSID="new-private")
    def test_name_summary_only(self):
        summary = dict(type="primary", name=MAIN["name"], index=0, active=False, securityType="NONE")
        self.data[PATH] = [summary]
        body = self.expect(name="new-private")
        self.after[PATH] = [dict(summary, name=body["name"])]
        self.assertIn("applied_readback_verified", str(self.perform(NAME)[1]))
        self.assertEqual(self.writes, [("PUT", TARGET, dict(body, security={"type": "NONE"}))])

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
