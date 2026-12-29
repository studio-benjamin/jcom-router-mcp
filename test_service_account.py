import io
import json
import os
from unittest.mock import patch

from existing_change import ChangeSession
from inventory import coverage
from service_account import ACTIONS, select
from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, approval, call

FLAG = "--enable-device-action"
VPN = "delete_vpn_user"
SHARE = "delete_mediashare_user"
PATH = "/gateway/users/vpn"
TARGET = {"id": 9831, "userName": "private-label"}
OTHER = {"id": 2, "userName": "other"}
ENV = {"JCOM_DELETE_VPN_USER": "private-label", "JCOM_DELETE_MEDIASHARE_USER": "private-label"}


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data["/gateway/about"]["serialNo"] = "private-label"
        for scope in ("mediashare", "vpn"):
            path = "/gateway/users/" + scope
            self.data[path] = [TARGET, OTHER]
            self.after[path] = [OTHER]

    def transport(self, req, timeout):
        if req.get_method() == "DELETE":
            self.assertTrue(req.full_url.startswith("https://"))
            self.assertEqual(req.get_header("Access-token"), "fake-token")
            self.writes.append((req.get_method(), req.full_url.split("/api/v1")[1], json.loads(req.data)))
            if self.fail_write:
                raise TimeoutError
            return io.BytesIO(b"{}")
        return super().transport(req, timeout)

    def perform(self, kind=VPN, **extra):
        preview = call("preview_router_setting", dict(kind=kind, **extra))
        with patch.dict(os.environ, ENV):
            return self.launch(MCP + [ENABLE, FLAG, kind], preview, approval(), preview, approval())

    def test_scoped_delete_and_single_use(self):
        for kind, scope in ((VPN, "vpn"), (SHARE, "mediashare")):
            self.writes.clear()
            first, reply, repeated, denied = self.perform(kind)
            self.assertNotIn("9831", repr((first, reply)))
            preview = json.loads(first["content"][0]["text"])
            self.assertEqual(preview["before"], {"account_type": scope, "account_count": 2})
            self.assertEqual(preview["expires_in_seconds"], 30)
            result = json.loads(reply["content"][0]["text"])
            self.assertEqual(result["status"], "applied_readback_verified")
            self.assertFalse(result["write_verified_on_device"])
            self.assertTrue(repeated["isError"])
            self.assertTrue(denied["isError"])
            self.assertEqual(self.writes, [("DELETE", "/gateway/users/" + scope + "/9831", {})])

            if kind == SHARE:
                previous = self.writes
                self.writes = []
                args = ["apply-setting", kind, *ROUTER]
                with patch.dict(os.environ, ENV):
                    self.assertEqual(self.launch(args)[1]["status"], "preview_only")
                self.assertFalse(self.writes)
                with patch.dict(os.environ, ENV):
                    code, result = self.launch(args + [ENABLE, FLAG, kind, "--confirm"])
                self.assertEqual(code, 0)
                self.assertTrue(result["changes_applied"])
                self.assertEqual(self.writes, previous)

    def test_cli_permissions(self):
        args = ["apply-setting", VPN, *ROUTER]
        with patch.dict(os.environ, {"JCOM_DELETE_VPN_USER": ""}):
            self.assertNotEqual(self.launch(args + [ENABLE, FLAG, VPN, "--confirm"])[0], 0)
        for flags in ([], [ENABLE, FLAG, VPN], [FLAG, VPN, "--confirm"]):
            with patch.dict(os.environ, ENV):
                self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        for flags in ([], [FLAG, SHARE], [FLAG, VPN, "--http"]):
            with patch.dict(os.environ, ENV):
                self.assertNotEqual(self.launch(args + [ENABLE, "--confirm"] + flags)[0], 0)
        self.assertFalse(self.writes)
        with patch.dict(os.environ, ENV):
            self.assertEqual(self.launch(args + [ENABLE, FLAG, VPN, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("DELETE", PATH + "/9831", {})])

    def test_unsafe_or_ambiguous(self):
        for rows in ([], [OTHER], [TARGET, TARGET], [TARGET, dict(OTHER, userName="PRIVATE-LABEL")],
                     [dict(TARGET, type="web")], [dict(TARGET, id=True)], [dict(TARGET, id=0)],
                     [dict(TARGET, admin=True)], [dict(TARGET, password="private-label")]):
            self.data[PATH] = rows
            self.assertTrue(self.perform()[0]["isError"])
        self.data[PATH] = [TARGET]
        for extra in ({"account_id": 9831}, {"account_type": "web"}, {"userName": "private-label"}):
            self.assertTrue(self.perform(**extra)[0]["isError"])
        self.assertFalse(self.writes)

    def test_reserved_accounts_and_changed_device(self):
        for name in ("Anonymous", "ADMIN", "root", "user"):
            self.data[PATH] = [dict(TARGET, userName=name)]
            with patch.dict(os.environ, {"JCOM_DELETE_VPN_USER": name}):
                first, = self.launch(MCP + [ENABLE, FLAG, VPN], call("preview_router_setting", {"kind": VPN}))
            self.assertTrue(first["isError"])
        self.calls.clear()
        self.data[PATH] = [TARGET, OTHER]
        self.stale["/gateway/about"] = dict(self.data["/gateway/about"], serialNo="different")
        _, denied, repeated, _ = self.perform()
        self.assertTrue(denied["isError"])
        self.assertTrue(repeated["isError"])
        self.assertFalse(self.writes)

    def test_stale_or_unconfirmed(self):
        self.stale[PATH] = [dict(TARGET, id=10), OTHER]
        _, denied, repeated, replay = self.perform()
        self.assertTrue(denied["isError"])
        self.assertTrue(repeated["isError"])
        self.assertTrue(replay["isError"])
        self.assertFalse(self.writes)
        self.stale.clear()
        for self.fail_write, after in ((True, [OTHER]), (False, None), (False, []), (False, [TARGET, OTHER])):
            self.writes.clear()
            self.after[PATH] = after
            _, reply, repeated, _ = self.perform()
            self.assertEqual(json.loads(reply["content"][0]["text"])["status"], "write_outcome_uncertain")
            self.assertTrue(repeated["isError"])
            self.assertEqual(len(self.writes), 1)

    def test_ticket_and_coverage(self):
        session = ChangeSession(device_action=VPN)
        with patch.dict(os.environ, ENV):
            session.evaluate(lambda p, **kw: self.data[p], {"kind": VPN}, "2.1.5", username="user",
                             about=self.data["/gateway/about"], selected_account=select(VPN))
        self.assertNotIn("private-label", repr(session.pending))
        self.assertNotIn("/9831", repr(session.pending))
        self.assertEqual(set(ACTIONS.values()), {"mediashare", "vpn"})
        ops = {r["name"]: r["status"] for r in coverage("gateway")["operations"]}
        self.assertEqual(ops["user_delete"], "experimental_change")


class CreateTests(MockRouterCase):
    secret = "private-label-テスト"
    kind = "create_vpn_user"
    env = {"JCOM_CREATE_VPN_USER": "private-label", "JCOM_CREATE_MEDIASHARE_USER": "private-label"}

    def setUp(self):
        super().setUp()
        self.data["/gateway/about"]["serialNo"] = "private-label"
        for scope in ("mediashare", "vpn"):
            path = "/gateway/users/" + scope
            self.data[path] = [OTHER]
            self.after[path] = [OTHER, TARGET]
        self.credentials = []

    def lookup(self, account, service):
        if service == "test":
            return "dummy"
        self.assertEqual(account, "private-label")
        self.assertEqual(service, "jcom-router-new-" + ACTIONS[self.kind])
        return self.credentials.pop(0) if self.credentials else self.secret

    def transport(self, req, timeout):
        if req.get_method() == "POST" and req.full_url.endswith(("/users/vpn", "/users/mediashare")):
            self.assertTrue(req.full_url.startswith("https://"))
            self.assertEqual(req.get_header("Access-token"), "fake-token")
            self.writes.append((req.get_method(), req.full_url.split("/api/v1")[1], json.loads(req.data)))
            if self.fail_write:
                raise TimeoutError
            return io.BytesIO(b"{}")
        return super().transport(req, timeout)

    def perform(self, **extra):
        preview = call("preview_router_setting", dict(kind=self.kind, **extra))
        with patch.dict(os.environ, self.env):
            return self.launch(MCP + [ENABLE, FLAG, self.kind], preview, approval(), preview, approval(),
                               keychain=self.lookup)

    def test_create_each_scope_once(self):
        import base64
        for self.kind, scope in (("create_vpn_user", "vpn"), ("create_mediashare_user", "mediashare")):
            self.writes.clear()
            first, reply, repeated, replay = self.perform()
            preview = json.loads(first["content"][0]["text"])
            self.assertEqual(preview["expires_in_seconds"], 30)
            self.assertEqual(preview["before"], dict(account_type=scope, account_count=1))
            result = json.loads(reply["content"][0]["text"])
            self.assertEqual(result["status"], "applied_readback_verified")
            self.assertFalse(result["password_verified"])
            self.assertFalse(result["write_verified_on_device"])
            self.assertTrue(repeated["isError"])
            self.assertTrue(replay["isError"])
            encoded = base64.b64encode(("HS\x0eprivate-label\x0e" + self.secret).encode()).decode()
            self.assertNotIn(encoded, repr((first, reply)))
            self.assertEqual(self.writes, [("POST", "/gateway/users/" + scope,
                                           {"userName": "private-label", "password": encoded})])

            if scope == "mediashare":
                previous = self.writes
                self.writes = []
                args = ["apply-setting", self.kind, *ROUTER]
                with patch.dict(os.environ, self.env):
                    self.assertEqual(self.launch(args, keychain=self.lookup)[1]["status"], "preview_only")
                    self.assertFalse(self.writes)
                with patch.dict(os.environ, self.env):
                    code, result = self.launch(args + [ENABLE, FLAG, self.kind, "--confirm"], keychain=self.lookup)
                self.assertEqual(code, 0)
                self.assertFalse(result["password_verified"])
                self.assertEqual(self.writes, previous)

    def test_cli(self):
        cmd = ["apply-setting", self.kind, *ROUTER]
        for flags in ([], [ENABLE, FLAG, self.kind], [FLAG, self.kind, "--confirm"]):
            with patch.dict(os.environ, self.env):
                self.assertEqual(self.launch(cmd + flags, keychain=self.lookup)[1]["status"], "preview_only")
        for flags in ([], [FLAG, VPN], [FLAG, self.kind, "--http"]):
            with patch.dict(os.environ, self.env):
                self.assertNotEqual(self.launch(cmd + [ENABLE, "--confirm"] + flags, keychain=self.lookup)[0], 0)
        self.assertFalse(self.writes)
        with patch.dict(os.environ, self.env):
            self.assertEqual(self.launch(cmd + [ENABLE, "--confirm", FLAG, self.kind], keychain=self.lookup)[0], 0)
        self.assertEqual(len(self.writes), 1)

    def test_reject_untrusted_input_and_duplicate(self):
        for extra in ({"userName": "private-label"}, {"password": "private-label"}, {"account_type": "web"}):
            self.assertTrue(self.perform(**extra)[0]["isError"])
        for rows in ([dict(TARGET, userName="PRIVATE-LABEL")], [OTHER, OTHER], [dict(OTHER, type="web")]):
            self.data[PATH] = rows
            self.assertTrue(self.perform()[0]["isError"])
        self.assertFalse(self.writes)

    def test_changed_keychain(self):
        self.credentials = [self.secret, "replacement-12345", "replacement-12345"]
        _, reply, repeated, _ = self.perform()
        self.assertTrue(reply["isError"])
        self.assertTrue(repeated["isError"])
        self.assertFalse(self.writes)

    def test_readback_or_transport_failure(self):
        for self.fail_write, after in ((True, [OTHER, TARGET]), (False, [OTHER]), (False, None),
                                       (False, [TARGET]), (False, [OTHER, dict(TARGET, id=2)])):
            self.writes.clear()
            self.after[PATH] = after
            _, reply, repeated, _ = self.perform()
            self.assertEqual(json.loads(reply["content"][0]["text"])["status"], "write_outcome_uncertain")
            self.assertTrue(repeated["isError"])
            self.assertEqual(len(self.writes), 1)

    def test_ticket(self):
        from service_account import prepare_create
        session = ChangeSession(device_action=self.kind)
        with patch.dict(os.environ, self.env):
            selection = select(self.kind)
        with self.assertRaises(ValueError):
            prepare_create(self.kind, selection, "user", self.secret, self.lookup)
        prepared = prepare_create(self.kind, selection, "user", "dummy", self.lookup)
        session.evaluate(lambda p, **kw: self.data[p], {"kind": self.kind}, "2.1.5", username="user",
                         about=self.data["/gateway/about"], selected_account=prepared)
        self.assertNotIn("private-label", repr(session.pending))
        self.assertNotIn(prepared["payload"]["password"], repr(session.pending))
        self.assertNotIn(selection["pin"]["digest"], repr(session.pending))
        ops = {r["name"]: r["status"] for r in coverage("gateway")["operations"]}
        self.assertEqual(ops["user_create"], "experimental_create")
