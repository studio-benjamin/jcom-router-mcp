import io
import json
import os
from unittest.mock import Mock, patch

import ddns
from existing_change import ChangeSession
from inventory import coverage, read_panel
from test_existing_change import MockRouterCase, MCP, ENABLE, ROUTER, approval, call, preview

PATH = "/service/ddns"
PROFILE = dict(currentProvider=0, hostname="private-label.example", username="private-label",
               password="private-label-password", token=None)
DATA = dict(active=False, supportingProvider=[{"name": "private-label-provider"}],
            configuration=PROFILE, result={"returnCode": 0, "message": "private-label"})
ON = dict(kind="set_ddns_active", active=True)


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[PATH] = DATA

    def test_read_status_only(self):
        for code, expected in enumerate(("disconnected", "normal", "failed", "error", "duplicate_host",
                                         "unknown_host", "incorrect_user", "other")):
            result = read_panel(Mock(return_value=dict(DATA, result={"returnCode": code})), "ddns_get")
            self.assertEqual(result["settings"], {"active": False, "connection_status": expected})
            self.assertNotIn("private-label", json.dumps(result))
        for code in (True, 8, -1, "1"):
            result = read_panel(Mock(return_value=dict(DATA, result={"returnCode": code})), "ddns_get")
            self.assertIsNone(result["settings"]["connection_status"])
        _, screen = self.launch(["screen", "DDNS", *ROUTER])
        self.assertEqual(screen["panels"]["ddns_get"]["connection_status"], "disconnected")
        self.assertIn(ON["kind"], coverage(screen="DDNS")["screens"]["DDNS"]["experimental_change"])

    def test_cli_disable_preserves_form(self):
        self.data[PATH] = dict(DATA, active=True)
        args = ["apply-setting", ON["kind"], *ROUTER, "--active", "off"]
        for flags in ([], [ENABLE], ["--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.after[PATH] = DATA
        code, report = self.launch(args + [ENABLE, "--confirm"])
        self.assertEqual(code, 0)
        self.assertTrue(report["changes_applied"])
        self.assertEqual(self.writes, [("PUT", PATH, {"active": False, "configuration": PROFILE})])

    def test_mcp_enable_and_reject_replay(self):
        self.after[PATH] = dict(DATA, active=True, result={"returnCode": 2})
        first, second, replay = self.launch(MCP + [ENABLE], preview(ON), approval(), approval())
        self.assertIn("外部", json.loads(first["content"][0]["text"])["warnings"][0])
        result = json.loads(second["content"][0]["text"])
        self.assertEqual(result["status"], "applied_readback_verified")
        self.assertFalse(result["write_verified_on_device"])
        self.assertEqual(result["connection_status_after"], "failed")
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("PUT", PATH, {"active": True, "configuration": PROFILE})])
        self.assertEqual(self.calls.count(("GET", PATH)), 3)

    def test_token_provider_not_retained(self):
        profile = dict(PROFILE, currentProvider=2, username="", password="", token="private-label")
        data = dict(DATA, supportingProvider=DATA["supportingProvider"] * 3, configuration=profile)
        session = ChangeSession()
        result = session.evaluate(Mock(return_value=data), ON, "2.1.5")
        self.assertNotIn("private-label", repr((result, session.pending[2], vars(session.pending[3]))))
        self.assertEqual(session.pending[3].body, {"active": True})

    def test_fail_closed_on_masks_missing_fields_and_unknown_provider(self):
        for profile in (dict(PROFILE, password="********"), dict(PROFILE, password="●●●"),
                        dict(PROFILE, password=None), dict(PROFILE, username=""), dict(PROFILE, token="xxxxx"),
                        dict(PROFILE, currentProvider=-1), dict(PROFILE, currentProvider=True),
                        dict(PROFILE, currentProvider=2), dict(PROFILE, hostname=""), dict(PROFILE, extra=True), {}):
            self.data[PATH] = dict(DATA, configuration=profile)
            reply, = self.launch(MCP, preview(ON))
            self.assertTrue(reply["isError"])
        self.assertFalse(self.writes)

    def test_no_credentials_overrides_or_http(self):
        for change in (dict(ON, password="private-label"), dict(ON, active=1), dict(ON, token="private-label")):
            reply, = self.launch(MCP, preview(change))
            self.assertTrue(reply["isError"])
        reply, = self.launch(MCP + ["--http"], preview(ON))
        self.assertTrue(reply["isError"])
        self.data["/gateway/users/login"]["readOnly"] = True
        reply, = self.launch(MCP, preview(ON))
        self.assertTrue(reply["isError"])
        self.assertNotIn(("GET", PATH), self.calls)
        self.assertFalse(self.writes)

    def test_credential_drift_blocks_write(self):
        self.stale[PATH] = dict(DATA, configuration=dict(PROFILE, password="changed"))
        self.assertTrue(self.apply(ON)["isError"])
        self.assertFalse(self.writes)

    def test_noop_has_no_ticket(self):
        result, = self.launch(MCP, preview(dict(ON, active=False)))
        self.assertNotIn("preview_id", json.loads(result["content"][0]["text"]))

    def test_readback_other_change(self):
        self.after[PATH] = dict(DATA, active=True, configuration=dict(PROFILE, hostname="changed.example"))
        result = json.loads(self.apply(ON)["content"][0]["text"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)

    def test_timeout_readback_no_resend(self):
        self.fail_write = True
        result = json.loads(self.apply(ON)["content"][0]["text"])
        self.assertFalse(result["write_response_received"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertEqual(self.calls.count(("GET", PATH)), 3)
        self.assertEqual(len(self.writes), 1)

    def test_toggle_timeout_matching_readback_is_uncertain(self):
        self.fail_write = True
        self.after[PATH] = dict(DATA, active=True)
        result = json.loads(self.apply(ON)["content"][0]["text"])
        self.assertTrue(result["settings_match"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)


@patch.dict(os.environ, JCOM_DDNS_HOSTNAME="new-label.example")
class HostnameTests(MockRouterCase):
    change = {"kind": ddns.HOSTNAME}
    flags = [ENABLE, "--enable-device-action", ddns.HOSTNAME]

    def setUp(self):
        super().setUp()
        self.about = self.data["/gateway/about"]
        self.about["serialNo"] = "private-label"
        self.data[PATH] = dict(DATA, active=True)
        self.new = dict(PROFILE, hostname="new-label.example")
        self.after[PATH] = dict(self.data[PATH], configuration=self.new)

    def perform(self, **fields):
        first, last, replay = self.launch(MCP + self.flags, call("preview_router_setting", dict(self.change, **fields)),
                                          approval(), approval())
        self.assertTrue(replay["isError"])
        for value in ("private-label", "new-label"):
            self.assertNotIn(value, str((first, last, replay)))
        return first, last

    def test_mcp_preserves_form(self):
        first, last = self.perform()
        self.assertEqual(json.loads(first["content"][0]["text"])["expires_in_seconds"], 30)
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(self.writes, [("PUT", PATH, dict(active=True, configuration=self.new))])
        self.assertEqual(self.calls.count(("GET", PATH)), 3)
        self.assertIn(ddns.HOSTNAME, coverage(screen="DDNS")["screens"]["DDNS"]["experimental_change"])

    def test_no_secrets_in_plan(self):
        session = ChangeSession(device_action=ddns.HOSTNAME)
        result = session.evaluate(Mock(return_value=self.data[PATH]), self.change, "2.1.5",
                                  username="user", about=self.about)
        for value in ("private-label", "new-label"):
            self.assertNotIn(value, repr((result, session.pending[2], vars(session.pending[3]))))
        self.assertEqual(session.pending[3].body, {})

    def test_cli_gates(self):
        args = ["apply-setting", ddns.HOSTNAME, *ROUTER]
        for flags in ([], self.flags, ["--confirm"], [*self.flags, "--http", "--confirm"],
                      [ENABLE, "--confirm", "--enable-device-action", "export_router_log"]):
            self.launch(args + flags)
        self.assertFalse(self.writes)
        code, result = self.launch(args + self.flags + ["--confirm"])
        self.assertEqual(code, 0)
        self.assertNotIn("new-label", str(result))
        self.assertEqual(self.writes, [("PUT", PATH, dict(active=True, configuration=self.new))])

    def test_no_remote_value_or_inactive_profile(self):
        self.assertTrue(self.perform(hostname="bad.example")[0]["isError"])
        self.data[PATH] = DATA
        self.assertTrue(self.perform()[0]["isError"])
        self.data[PATH] = dict(DATA, active=True, configuration=dict(PROFILE, password="********"))
        self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_invalid_and_unchanged(self):
        for name in ("", "a"*33, "bad..host", ".host", "host-", "a.-b", "bad/name", "1.2.3.4", "a\n"):
            os.environ["JCOM_DDNS_HOSTNAME"] = name
            self.assertTrue(self.perform()[0]["isError"])
        os.environ["JCOM_DDNS_HOSTNAME"] = PROFILE["hostname"].upper()
        self.assertIn("already_configured", str(self.perform()[0]))
        self.assertFalse(self.writes)

    def test_token_provider_single_label(self):
        config = dict(PROFILE, currentProvider=2, hostname="private-label", username="", password="", token="private-label")
        self.data[PATH] = dict(DATA, active=True, configuration=config, supportingProvider=DATA["supportingProvider"] * 3)
        self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)
        os.environ["JCOM_DDNS_HOSTNAME"] = "new-label"
        updated = dict(config, hostname="new-label")
        self.after[PATH] = dict(self.data[PATH], configuration=updated)
        self.assertIn("applied_readback_verified", str(self.perform()[1]))
        self.assertEqual(self.writes, [("PUT", PATH, dict(active=True, configuration=updated))])

    def test_local_drift(self):
        original = self.transport
        def transport(req, timeout):
            response = original(req, timeout)
            if req.full_url.endswith(PATH) and self.calls.count(("GET", PATH)) == 2:
                os.environ["JCOM_DDNS_HOSTNAME"] = "other.example"
            return response
        self.transport = transport
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_timeout_no_retry(self):
        self.fail_write = True
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.calls.count(("GET", PATH)), 3)

    def test_credential_drift_after(self):
        self.after[PATH]["configuration"] = dict(self.new, password="changed")
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)

    def test_rejected_put_with_matching_readback(self):
        original = self.transport

        def reject(req, timeout):
            response = original(req, timeout)
            if req.get_method() == "PUT":
                return io.BytesIO(json.dumps(payload).encode())
            return response

        self.transport = reject
        for payload in ({"success": False}, {"success": True, "failure": True}):
            self.writes.clear()
            result = json.loads(self.perform()[1]["content"][0]["text"])
            self.assertTrue(result["settings_match"])
            self.assertIsNone(result["changes_applied"])
            self.assertEqual(result["status"], "write_outcome_uncertain")
            self.assertEqual(len(self.writes), 1)


@patch.dict(os.environ, JCOM_DDNS_TARGET="private-label.example", JCOM_DDNS_NEW_TOKEN="private-label-new")
class TokenTests(MockRouterCase):
    change = {"kind": ddns.TOKEN}
    flags = [ENABLE, "--enable-device-action", ddns.TOKEN]

    def setUp(self):
        super().setUp()
        self.about = self.data["/gateway/about"]
        self.about["serialNo"] = "private-label"
        self.config = dict(currentProvider=2, username="", password=None, hostname="private-label",
                           token="private-label-old")
        providers = [{"name": "A"}, {"name": "B"}, {"name": "C", "domainName": ["example"]}]
        self.data[PATH] = dict(DATA, active=True, configuration=self.config, supportingProvider=providers)
        self.new = dict(self.config, token="private-label-new")
        self.after[PATH] = dict(self.data[PATH], configuration=self.new)

    def perform(self, **extra):
        first, last, replay = self.launch(MCP + self.flags, call("preview_router_setting", dict(self.change, **extra)), approval(), approval())
        self.assertTrue(replay["isError"])
        return first, last

    def test_token_mcp(self):
        first, last = self.perform()
        self.assertEqual(json.loads(first["content"][0]["text"])["expires_in_seconds"], 30)
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(self.writes, [("PUT", PATH, dict(active=True, configuration=self.new))])
        self.assertEqual(self.calls.count(("GET", PATH)), 3)

    def test_token_cli_gates(self):
        cli = ["apply-setting", ddns.TOKEN, *ROUTER]
        for flags in ([], self.flags, ["--confirm"], [*self.flags, "--confirm", "--http"],
                      [ENABLE, "--enable-device-action", ddns.HOSTNAME, "--confirm"]):
            self.launch(cli + flags)
        self.assertFalse(self.writes)
        code, result = self.launch(cli + self.flags + ["--confirm"])
        self.assertEqual(code, 0)
        self.assertTrue(result["changes_applied"])
        self.assertEqual(self.writes, [("PUT", PATH, dict(active=True, configuration=self.new))])

    def test_token_rejects_ambiguous_inputs(self):
        for override in (dict(active=False), dict(supportingProvider=[]),
                         dict(configuration=dict(self.config, currentProvider=0)),
                         dict(configuration=dict(self.config, token="******")),
                         dict(configuration=dict(self.config, username="unexpected"))):
            with patch.dict(self.data, {PATH: dict(self.data[PATH], **override)}):
                self.assertTrue(self.perform()[0]["isError"])
        for key, value in (("TARGET", ""), ("TARGET", "private-label.other"), ("NEW_TOKEN", "a"*37),
                           ("NEW_TOKEN", "redacted"), ("NEW_TOKEN", "a b"), ("NEW_TOKEN", "")):
            with patch.dict(os.environ, {"JCOM_DDNS_" + key: value}):
                self.assertTrue(self.perform()[0]["isError"])
        self.assertTrue(self.perform(token="unexpected")[0]["isError"])
        self.assertFalse(self.writes)

    def test_token_no_change(self):
        os.environ["JCOM_DDNS_NEW_TOKEN"] = self.config["token"]
        self.assertIn("already_configured", str(self.perform()[0]))
        self.assertFalse(self.writes)

    def test_token_not_in_pending_or_output_and_drift_rejected(self):
        session = ChangeSession(device_action=ddns.TOKEN)
        request = Mock(return_value=self.data[PATH])
        result = session.evaluate(request, self.change, "2.1.5", username="user", about=self.about)
        self.assertNotIn("private-label", repr((result, session.pending[2], vars(session.pending[3]))))
        original = self.transport
        def transport(req, timeout):
            response = original(req, timeout)
            if self.calls.count(("GET", PATH)) == 2:
                os.environ["JCOM_DDNS_NEW_TOKEN"] = "different"
            return response
        self.transport = transport
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_token_timeout_no_retry(self):
        self.fail_write = True
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.calls.count(("GET", PATH)), 3)

    def test_token_readback_drift(self):
        self.after[PATH]["configuration"] = dict(self.new, hostname="other")
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)


@patch.dict(os.environ, JCOM_DDNS_TARGET="private-label.example", JCOM_DDNS_PROVIDER="0",
            JCOM_DDNS_CURRENT_USER="private-label", JCOM_DDNS_NEW_USER="private-label-next")
class CredentialTests(MockRouterCase):
    change = {"kind": ddns.CREDENTIALS}
    flags = [ENABLE, "--enable-device-action", ddns.CREDENTIALS]

    def setUp(self):
        super().setUp()
        self.about = self.data["/gateway/about"]
        self.about["serialNo"] = "private-label"
        self.data[PATH] = dict(DATA, active=True)
        self.new = dict(PROFILE, username="private-label-next", password="private-label-new-secret")
        self.after[PATH] = dict(self.data[PATH], configuration=self.new)
        self.secrets = []

    def lookup(self, account, service):
        if service == "test":
            return "dummy"
        self.assertEqual((account, service), ("replacement", "jcom-router-ddns-" + os.environ["JCOM_DDNS_PROVIDER"]))
        self.secrets.append(service)
        return self.new["password"]

    def perform(self, **extra):
        first, last, replay = self.launch(MCP + self.flags, call("preview_router_setting", dict(self.change, **extra)),
                                          approval(), approval(), keychain=self.lookup)
        self.assertTrue(replay["isError"])
        return first, last

    def test_mcp_credentials(self):
        first, last = self.perform()
        output = json.loads(first["content"][0]["text"])
        self.assertEqual(output["after_proposed"], dict(active=True, username_changed=True, password_changed=True))
        self.assertEqual(output["expires_in_seconds"], 30)
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(self.writes, [("PUT", PATH, dict(active=True, configuration=self.new))])
        self.assertEqual(len(self.secrets), 2)
        self.assertEqual(self.calls.count(("GET", PATH)), 3)

    def test_password_only_cli_and_gates(self):
        os.environ.pop("JCOM_DDNS_NEW_USER")
        os.environ["JCOM_DDNS_PROVIDER"] = "1"
        self.new.update(currentProvider=1, username=PROFILE["username"])
        self.data[PATH] = dict(DATA, active=True, configuration=dict(PROFILE, currentProvider=1),
                               supportingProvider=[{"name": "A"}, {"name": "B"}])
        self.after[PATH] = dict(self.data[PATH], configuration=self.new)
        cli = ["apply-setting", ddns.CREDENTIALS, *ROUTER]
        for flags in ([], self.flags, ["--confirm"], [*self.flags, "--confirm", "--http"],
                      [ENABLE, "--enable-device-action", ddns.TOKEN, "--confirm"]):
            self.launch(cli + flags, keychain=self.lookup)
        self.assertFalse(self.writes)
        code, result = self.launch(cli + self.flags + ["--confirm"], keychain=self.lookup)
        self.assertEqual(code, 0)
        self.assertFalse(result["after_proposed"]["username_changed"])
        self.assertEqual(self.writes, [("PUT", PATH, dict(active=True, configuration=self.new))])

    def test_target_checks_before_lookup(self):
        for field, value in (("TARGET", "other.example"), ("PROVIDER", "1"), ("CURRENT_USER", "other"),
                             ("NEW_USER", "a"*33), ("NEW_USER", "invalid name")):
            with patch.dict(os.environ, {"JCOM_DDNS_" + field: value}):
                self.assertTrue(self.perform()[0]["isError"])
        for key in ("username", "password", "provider"):
            self.assertTrue(self.perform(**{key: "unexpected"})[0]["isError"])
        for override in (dict(active=False), dict(configuration=dict(PROFILE, password="********")),
                         dict(configuration=dict(PROFILE, token="unexpected"))):
            with patch.dict(self.data, {PATH: dict(self.data[PATH], **override)}):
                self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.secrets or self.writes)

    def test_credentials_redacted_in_pending_plan(self):
        session = ChangeSession(device_action=ddns.CREDENTIALS)
        result = session.evaluate(Mock(return_value=self.data[PATH]), self.change, "2.1.5", username="user",
                                  about=self.about, selected_account=lambda index: self.new["password"])
        self.assertNotIn("private-label", repr((result, session.pending[2], vars(session.pending[3]))))
        self.assertEqual(session.pending[3].body, {})

    def test_keychain_drift_before_send(self):
        lookup = self.lookup
        def changing(account, service):
            value = lookup(account, service)
            return value if len(self.secrets) < 2 else "private-label-changed"
        self.lookup = changing
        first, last = self.perform()
        self.assertIn("preview_id", str(first))
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_invalid_or_reused_password(self):
        for value in ("short", "a"*33, "masked", "space in password", PROFILE["password"]):
            self.new["password"] = value
            self.assertTrue(self.perform()[0]["isError"])
        self.new["password"] = PROFILE["password"]
        os.environ.pop("JCOM_DDNS_NEW_USER")
        self.assertIn("already_configured", str(self.perform()[0]))
        self.assertFalse(self.writes)

    def test_timeout_no_retry(self):
        self.fail_write = True
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.calls.count(("GET", PATH)), 3)

    def test_masked_readback_is_uncertain(self):
        self.after[PATH]["configuration"] = dict(self.new, password="********")
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)


@patch.dict(os.environ, JCOM_DDNS_TARGET="private-label.example", JCOM_DDNS_PROVIDER="0",
            JCOM_DDNS_NEW_PROVIDER="2", JCOM_DDNS_NEW_PROVIDER_NAME="private-label-2",
            JCOM_DDNS_NEW_TARGET="private-label-next.example", JCOM_DDNS_NEW_USER="private-label-new")
class SwitchTests(MockRouterCase):
    flags = [ENABLE, "--enable-device-action", ddns.SWITCH]
    change = {"kind": ddns.SWITCH}

    def setUp(self):
        super().setUp()
        self.data["/gateway/about"]["serialNo"] = "private-label"
        providers = [dict(name=f"private-label-{i}", domainName=["example"]) for i in range(4)]
        self.data[PATH] = dict(DATA, active=True, supportingProvider=providers)
        self.secret = "private-label-secret"
        self.new = dict(currentProvider=2, hostname="private-label-next", username="", password="", token=self.secret)
        self.after[PATH] = dict(self.data[PATH], configuration=self.new)
        self.lookups = []

    def lookup(self, account, service):
        if service == "test":
            return "dummy"
        self.assertEqual(account, "switch")
        self.assertEqual(service, "jcom-router-ddns-" + os.environ["JCOM_DDNS_NEW_PROVIDER"])
        self.lookups.append(service)
        return self.secret

    def perform(self, **extra):
        first, last, replay = self.launch(MCP + self.flags, call("preview_router_setting", dict(self.change, **extra)),
                                          approval(), approval(), keychain=self.lookup)
        self.assertTrue(replay["isError"])
        return first, last

    def test_mcp_switch_to_token_resets_old_credentials(self):
        first, last = self.perform()
        report = json.loads(first["content"][0]["text"])
        self.assertEqual(report["expires_in_seconds"], 30)
        self.assertEqual(report["before"]["provider_index"], 0)
        self.assertEqual(report["after_proposed"]["provider_index"], 2)
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(self.writes, [("PUT", PATH, dict(active=True, configuration=self.new))])
        self.assertEqual(self.calls.count(("GET", PATH)), 3)

    def test_cli_switch_to_password_from_token(self):
        os.environ.update(JCOM_DDNS_PROVIDER="2", JCOM_DDNS_NEW_PROVIDER="1",
                          JCOM_DDNS_NEW_PROVIDER_NAME="private-label-1")
        self.data[PATH]["configuration"] = dict(self.new, hostname="private-label", token="private-label-old")
        self.new.update(currentProvider=1, hostname="private-label-next.example", username="private-label-new",
                        password=self.secret, token=None)
        cli = ["apply-setting", ddns.SWITCH, *ROUTER]
        for flags in ([], self.flags, ["--confirm"], [*self.flags, "--http", "--confirm"],
                      [ENABLE, "--enable-device-action", ddns.CREDENTIALS, "--confirm"]):
            self.launch(cli + flags, keychain=self.lookup)
        self.assertFalse(self.writes)
        code, result = self.launch(cli + self.flags + ["--confirm"], keychain=self.lookup)
        self.assertEqual(code, 0)
        self.assertTrue(result["changes_applied"])
        self.assertEqual(self.writes, [("PUT", PATH, dict(active=True, configuration=self.new))])

    def test_no_credentials_for_provider_three(self):
        os.environ.update(JCOM_DDNS_NEW_PROVIDER="3", JCOM_DDNS_NEW_PROVIDER_NAME="private-label-3")
        self.new.update(currentProvider=3, token=None)
        self.assertIn("applied_readback_verified", str(self.perform()[1]))
        self.assertFalse(self.lookups)
        self.assertEqual(self.writes, [("PUT", PATH, dict(active=True, configuration=self.new))])

    def test_invalid_or_ambiguous_targets_stop_before_lookup(self):
        for field, value in (("PROVIDER", "1"), ("TARGET", "other.example"), ("NEW_PROVIDER", "0"),
                             ("NEW_PROVIDER", "4"), ("NEW_PROVIDER_NAME", "B"), ("NEW_TARGET", "a.invalid"),
                             ("NEW_TARGET", "bad.name.example"), ("NEW_TARGET", "bad-.example")):
            with patch.dict(os.environ, {"JCOM_DDNS_" + field: value}):
                self.assertTrue(self.perform()[0]["isError"])
        self.assertTrue(self.perform(password="unexpected")[0]["isError"])
        self.data[PATH]["supportingProvider"][1]["name"] = "private-label-2"
        self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.lookups or self.writes)

    def test_reuse_and_approval_drift(self):
        self.secret = PROFILE["password"]
        self.assertTrue(self.perform()[0]["isError"])
        self.secret = "private-label-secret"
        original = self.lookup
        def lookup(account, service):
            value = original(account, service)
            return "private-label-different" if len(self.lookups) == 2 else value
        self.lookup = lookup
        first, last = self.perform()
        self.assertIn("preview_id", str(first))
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_timeout_readback_no_retry(self):
        self.fail_write = True
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.calls.count(("GET", PATH)), 3)

    def test_unrelated_provider_drift(self):
        self.after[PATH]["supportingProvider"] = self.data[PATH]["supportingProvider"][:3]
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)


@patch.dict(os.environ, JCOM_DDNS_NEW_PROVIDER="0", JCOM_DDNS_NEW_PROVIDER_NAME="private-label-0",
            JCOM_DDNS_NEW_TARGET="private-label.example", JCOM_DDNS_NEW_USER="private-label")
class InitialTests(MockRouterCase):
    flags = [ENABLE, "--enable-device-action", ddns.INITIAL]
    change = {"kind": ddns.INITIAL}

    def setUp(self):
        super().setUp()
        self.data["/gateway/about"]["serialNo"] = "private-label"
        providers = [dict(name=f"private-label-{i}", domainName=["example"]) for i in range(4)]
        self.empty = dict(currentProvider=-1, hostname="", password="", username="", token=None)
        self.data[PATH] = dict(DATA, configuration=self.empty, supportingProvider=providers)
        self.after[PATH] = dict(self.data[PATH], active=True, configuration=PROFILE)
        self.lookups = []

    def lookup(self, account, service):
        if service == "test":
            return "dummy"
        self.assertEqual((account, service), ("setup", "jcom-router-ddns-" + os.environ["JCOM_DDNS_NEW_PROVIDER"]))
        self.lookups.append(service)
        return PROFILE["password"]

    def perform(self, **extra):
        first, last, replay = self.launch(MCP + self.flags, call("preview_router_setting", dict(self.change, **extra)),
                                          approval(), approval(), keychain=self.lookup)
        self.assertTrue(replay["isError"])
        return first, last

    def test_setup_password_and_enable_once(self):
        first, last = self.perform()
        report = json.loads(first["content"][0]["text"])
        self.assertFalse(report["before"]["active"])
        self.assertEqual(report["after_proposed"], dict(active=True, provider_index=0, initial_setup=True))
        self.assertEqual(report["expires_in_seconds"], 30)
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(self.writes, [("PUT", PATH, dict(active=True, configuration=PROFILE))])
        self.assertEqual(self.calls.count(("GET", PATH)), 3)

    def test_token_setup_cli_gates(self):
        os.environ.update(JCOM_DDNS_NEW_PROVIDER="2", JCOM_DDNS_NEW_PROVIDER_NAME="private-label-2")
        proposed = dict(self.empty, currentProvider=2, hostname="private-label", token=PROFILE["password"])
        self.after[PATH]["configuration"] = proposed
        args = ["apply-setting", ddns.INITIAL, *ROUTER]
        for flags in ([], self.flags, ["--confirm"], [*self.flags, "--http", "--confirm"],
                      [ENABLE, "--enable-device-action", ddns.SWITCH, "--confirm"]):
            self.launch(args + flags, keychain=self.lookup)
        self.assertFalse(self.writes)
        code, result = self.launch(args + self.flags + ["--confirm"], keychain=self.lookup)
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "applied_readback_verified")
        self.assertEqual(self.writes, [("PUT", PATH, dict(active=True, configuration=proposed))])

    def test_never_infer_default_provider(self):
        os.environ.pop("JCOM_DDNS_NEW_PROVIDER")
        self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.lookups or self.writes)
        os.environ.update(JCOM_DDNS_NEW_PROVIDER="3", JCOM_DDNS_NEW_PROVIDER_NAME="private-label-3")
        proposed = dict(self.empty, currentProvider=3, hostname="private-label")
        self.after[PATH]["configuration"] = proposed
        self.assertIn("applied_readback_verified", str(self.perform()[1]))
        self.assertEqual(self.writes, [("PUT", PATH, dict(active=True, configuration=proposed))])
        self.assertFalse(self.lookups)

    def test_no_overwrite_or_remote_credentials(self):
        for override in (dict(currentProvider=0), dict(currentProvider=True), dict(currentProvider="-1"),
                         dict(hostname="existing"), dict(password="***"), dict(token="existing"),
                         dict(username="existing"), dict(extra=True)):
            with patch.dict(self.data[PATH], configuration=dict(self.empty, **override)):
                self.assertTrue(self.perform()[0]["isError"])
        with patch.dict(self.data[PATH], active=True):
            self.assertTrue(self.perform()[0]["isError"])
        self.assertTrue(self.perform(token="unexpected")[0]["isError"])
        self.assertFalse(self.lookups or self.writes)

    def test_registration_during_approval_stops_write(self):
        self.stale[PATH] = dict(self.data[PATH], configuration=PROFILE)
        first, last = self.perform()
        self.assertIn("preview_id", str(first))
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_no_secrets_in_setup_ticket(self):
        session = ChangeSession(device_action=ddns.INITIAL)
        report = session.evaluate(Mock(return_value=self.data[PATH]), self.change, "2.1.5", username="user",
                                  about=self.data["/gateway/about"], selected_account=lambda _: PROFILE["password"])
        self.assertNotIn("private-label", repr((report, session.pending[2], vars(session.pending[3]))))

    def test_disabled_readback_is_uncertain(self):
        self.after[PATH]["active"] = False
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)

    def test_timeout_no_retry(self):
        self.fail_write = True
        self.assertIn("write_outcome_uncertain", str(self.perform()[1]))
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.calls.count(("GET", PATH)), 3)
