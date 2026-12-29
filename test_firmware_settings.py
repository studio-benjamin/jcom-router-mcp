import io
import json
from unittest.mock import Mock

from existing_change import ChangeSession
from firmware_settings import AUTO, CHECK, CHECK_PATH, STATUS_PATH
from inventory import coverage
from jcom_router import SETTING_PREVIEW
from test_existing_change import MockRouterCase, ENABLE, MCP, ROUTER, call, approval

PATH = "/gateway/firmware"
CHANGE = dict(kind=AUTO, active=True)


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[PATH] = dict(autoUpdate=False, url="private-label")
        self.data["/network/wan/0"] = dict(id=0, connectivity="connected", address="private-label")
        self.progress = dict(status=41, token="private-label")
        self.check = dict(isUpgradable=True, version="private-label")
        self.queries = []

    def transport(self, req, timeout):
        path = req.full_url.split("/api/v1")[1]
        if path in (STATUS_PATH, CHECK_PATH):
            self.assertEqual(req.get_method(), "POST")
            self.assertEqual(req.get_header("Access-token"), "fake-token")
            self.assertEqual(json.loads(req.data), {})
            self.queries.append(path)
            if self.fail_write:
                raise TimeoutError
            return io.BytesIO(json.dumps(self.progress if path == STATUS_PATH else self.check).encode())
        return super().transport(req, timeout)

    def perform(self, change):
        return self.launch(MCP + [ENABLE], call("preview_router_setting", change), approval())

    def test_screen_never_checks_new(self):
        reply, = self.launch(MCP, call("read_router_screen", dict(screen="FIRMWARE_UPDATE")))
        data = json.loads(reply["content"][0]["text"])
        self.assertEqual(data["panels"]["firmware_get"], {"auto_update": False})
        self.assertEqual(data["panels"]["upgrade_status"], dict(reported_state="progress_value", percent=41))
        self.assertEqual(self.queries, [STATUS_PATH])
        self.assertFalse(self.writes)

    def test_current_release_cli_mcp_and_cached_about(self):
        self.data["/gateway/about"]["software"].update(buildTime="2024-02-29 15:16:17", serial="private-label")
        code, report = self.launch(["screen", "FIRMWARE_UPDATE", *ROUTER])
        self.assertEqual(code, 0)
        reply, = self.launch(MCP, call("read_router_screen", dict(screen="FIRMWARE_UPDATE")))
        self.assertEqual(json.loads(reply["content"][0]["text"]), report)
        self.assertEqual(report["panels"]["about"], dict(version="2.1.5", build_date="2024-02-29"))
        self.assertEqual(report["panels"]["wan_get_one"], dict(connectivity="connected"))
        self.assertEqual(self.calls.count(("GET", "/gateway/about")), 2)
        self.assertEqual(self.queries, [STATUS_PATH, STATUS_PATH])
        self.assertFalse(self.writes)

    def test_cached_notification_does_not_query_update_server(self):
        self.data["/gateway/about"]["software"]["isUpgradable"] = True
        reply, = self.launch(MCP, call("read_router_screen", dict(screen="FIRMWARE_UPDATE")))
        panel = json.loads(reply["content"][0]["text"])["panels"]["about"]
        self.assertIs(panel["update_badge"], True)
        self.assertEqual(self.queries, [STATUS_PATH])
        self.assertFalse(self.writes)

    def test_bad_fields_are_isolated(self):
        self.data["/gateway/about"]["software"]["buildTime"] = "2025-02-29"
        self.data["/network/wan/0"]["id"] = False
        self.data[PATH]["success"] = False
        self.progress["errors"] = ["private-label"]
        _, report = self.launch(["screen", "FIRMWARE_UPDATE", *ROUTER])
        self.assertEqual(report["panels"]["about"], dict(version="2.1.5"))
        self.assertCountEqual(report["unavailable"], ["wan_get_one", "firmware_get", "upgrade_status"])
        self.assertTrue(self.perform(CHANGE)[0]["isError"])
        self.assertFalse(self.writes)

    def test_candidate_version_only_after_approved_positive_check(self):
        self.check = dict(isUpgradable=True, version="2.2.1", url="private-label")
        _, last = self.perform(dict(kind=CHECK))
        self.assertEqual(json.loads(last["content"][0]["text"])["available_version"], "2.2.1")
        for flag, version in ((False, "2.2.1"), (True, "2.2.1-private-label"), (True, 123)):
            self.check = dict(isUpgradable=flag, version=version)
            code, result = self.launch(["apply-setting", CHECK, *ROUTER, ENABLE, "--confirm"])
            self.assertEqual(code, 0)
            self.assertEqual(result["update_available"], flag)
            self.assertNotIn("available_version", result)
        self.assertEqual(self.queries, [CHECK_PATH] * 4)
        self.assertFalse(self.writes)

    def test_failed_check_cannot_report_candidate(self):
        self.check = dict(isUpgradable=True, version="2.2.1", success=False)
        _, last = self.perform(dict(kind=CHECK))
        self.assertIn("firmware_check_uncertain", str(last))
        self.assertNotIn("available_version", str(last))
        self.assertEqual(self.queries, [CHECK_PATH])

    def test_progress_limits(self):
        for value, expected in [(-1, "error"), (101, "outside_progress_range"), (True, None)]:
            self.progress["status"] = value
            data = self.launch(["screen", "FIRMWARE_UPDATE", *ROUTER])[1]
            if expected:
                self.assertEqual(data["panels"]["upgrade_status"], {"reported_state": expected})
            else:
                self.assertEqual(data["unavailable"], ["upgrade_status"])

    def test_check_only_with_approval(self):
        args = ["apply-setting", CHECK, *ROUTER]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertFalse(self.queries)
        code, result = self.launch(args + [ENABLE, "--confirm"])
        self.assertEqual(code, 0)
        self.assertTrue(result["update_available"])
        self.assertFalse(result["upgrade_requested"])
        self.assertEqual(self.queries, [CHECK_PATH])
        self.assertFalse(self.writes)

    def test_check_requires_connected_wan_before_approval(self):
        for state in ("connecting", "disconnected", None, True):
            self.data["/network/wan/0"]["connectivity"] = state
            first, last = self.perform(dict(kind=CHECK))
            self.assertTrue(first["isError"])
            self.assertTrue(last["isError"])
            self.assertNotIn("private-label", str(first))
        self.assertFalse(self.queries or self.writes)

    def test_wan_loss_at_confirmation_or_after_check(self):
        path = "/network/wan/0"
        original = self.transport

        def drop(req, timeout):
            if req.full_url.endswith(path) and self.calls.count(("GET", path)) == loss_at:
                self.data[path]["connectivity"] = "disconnected"
            return original(req, timeout)

        self.transport = drop
        self.check = dict(isUpgradable=False)
        for loss_at in (1, 2):
            self.calls.clear()
            self.data[path]["connectivity"] = "connected"
            code, result = self.launch(["apply-setting", CHECK, *ROUTER, ENABLE, "--confirm"])
            self.assertNotEqual(code, 0)
            self.assertEqual(self.queries, [CHECK_PATH] * (loss_at - 1))
            if loss_at == 1:
                self.assertIsNone(result)
            else:
                self.assertNotIn("update_available", result)
                self.assertEqual(result["wan_connectivity_after"], "disconnected")
                self.assertEqual(result["status"], "firmware_check_uncertain")
        self.assertFalse(self.writes)

    def test_bad_or_missing_result(self):
        self.check = dict(isUpgradable=1)
        for timeout in (False, True):
            self.queries.clear()
            self.fail_write = timeout
            _, last = self.perform(dict(kind=CHECK))
            self.assertIn("firmware_check_uncertain", str(last))
            self.assertNotIn("update_available", str(last))
            self.assertEqual(self.queries, [CHECK_PATH])
        self.assertFalse(self.writes)

    def test_auto_update_minimal_put(self):
        self.after[PATH] = dict(self.data[PATH], autoUpdate=True)
        _, last = self.perform(CHANGE)
        result = json.loads(last["content"][0]["text"])
        self.assertTrue(result["changes_applied"])
        self.assertFalse(result["upgrade_requested"])
        self.assertEqual(self.writes, [("PUT", PATH, {"autoUpdate": True})])
        self.check_cli(CHANGE)
        self.assertEqual(self.calls.count(("GET", PATH)), 3)
        self.assertFalse(self.queries)

    def test_hidden_changes(self):
        self.stale[PATH] = dict(self.data[PATH], url="changed")
        self.assertTrue(self.perform(CHANGE)[1]["isError"])
        self.assertFalse(self.writes or self.queries)

    def test_unexpected_readback(self):
        self.after[PATH] = dict(autoUpdate=True, url="changed")
        self.assertIn("write_outcome_uncertain", str(self.perform(CHANGE)[1]))
        self.assertEqual(len(self.writes), 1)

    def test_version_and_arguments(self):
        for change in (dict(kind=CHECK, active=True), dict(CHANGE, active=1), dict(CHANGE, url="x")):
            self.assertTrue(self.perform(change)[0]["isError"])
        self.data["/gateway/about"]["software"]["version"] = "other"
        self.assertTrue(self.perform(CHANGE)[0]["isError"])
        self.launch(["screen", "FIRMWARE_UPDATE", *ROUTER])
        self.assertFalse(self.writes or self.queries)

    def test_ticket_and_coverage(self):
        session = ChangeSession()
        session.evaluate(Mock(return_value=self.data[PATH]), CHANGE, "2.1.5")
        self.assertNotIn("private-label", repr(vars(session.pending[3])))
        ops = {r["name"]: r["status"] for r in coverage("gateway")["operations"]}
        self.assertEqual(ops["upgrade_status"], "experimental_read")
        self.assertEqual(ops["check_new_update"], "experimental_action")
        self.assertEqual(ops["firmware_update"], "experimental_change")
        self.assertEqual(ops["upgrade"], "experimental_action")
        for kind in (CHECK, AUTO):
            self.assertIn(kind, SETTING_PREVIEW["inputSchema"]["properties"]["kind"]["enum"])
