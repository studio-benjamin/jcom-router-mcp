"""Align an existing reservation with the same client's current lease, offline."""
import json
from unittest.mock import patch

from jcom_router import RULE_PREVIEW
from rule_preview import ALIGN
from test_existing_change import (MockRouterCase, MCP, ROUTER, ENABLE, R, F, RESERVATION,
                                  DEV, MAC, IP, MOVE, preview, approval)

DEVICES = "/gateway/devices"
CURRENT = MOVE["new_lan_ipv4"]
CLIENT = dict(DEV, ipAddress=CURRENT)
CHANGE = dict(MOVE, kind=ALIGN)
CLI = ["apply-rule", ALIGN, *ROUTER, "--target", IP, "--new-lan-ipv4", CURRENT]


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[DEVICES] = [CLIENT]
        self.after[R] = dict(self.data[R], rules=[dict(RESERVATION, ipAddress=CURRENT)])

    def test_cli_dry_run_and_apply(self):
        for flags in ([], [ENABLE], ["--confirm"]):
            code, result = self.launch(CLI + flags)
            self.assertEqual((code, result["status"]), (0, "preview_only"))
            self.assertEqual(result["before"], {"lan_ipv4": IP})
            self.assertEqual(result["after_proposed"], {"lan_ipv4": CURRENT})
            self.assertFalse(self.writes)
        code, result = self.launch(CLI + [ENABLE, "--confirm"])
        self.assertEqual((code, result["status"]), (0, "applied_readback_verified"))
        self.assertEqual(self.writes, [("PUT", R + "/7", dict(macAddress=MAC, ipAddress=CURRENT,
                                                               deviceId=DEV["id"], deviceName=DEV["name"]))])
        self.assertEqual(self.calls[-4:-1], [("GET", R), ("GET", "/service/dmz"), ("GET", DEVICES)])

    def test_mcp_schema_privacy_and_replay(self):
        schema, = [item for item in RULE_PREVIEW["inputSchema"]["oneOf"]
                   if item["properties"]["kind"]["const"] == ALIGN]
        self.assertEqual(set(schema["required"]), set(CHANGE))
        first, last, replay = self.launch(MCP + [ENABLE], preview(CHANGE), approval(), approval())
        for private in (MAC, DEV["name"]):
            self.assertNotIn(private, str((first, last)))
        self.assertTrue(json.loads(last["content"][0]["text"])["changes_applied"])
        self.assertTrue(replay["isError"])
        self.assertEqual(len(self.writes), 1)

    def test_wrong_device_unknown_identity_and_dependencies(self):
        no_id = dict(RESERVATION)
        del no_id["deviceId"]
        for path, value in (
                (DEVICES, [dict(CLIENT, id=13)]),
                (DEVICES, [dict(CLIENT, macAddress="02:00:00:00:00:99")]),
                (DEVICES, [dict(CLIENT, connected=False)]),
                (DEVICES, [CLIENT, dict(CLIENT, ipAddress=IP, id=22, macAddress="02:00:00:00:00:02")]),
                (R, dict(self.data[R], rules=[no_id])),
                (R, dict(self.data[R], rules=[RESERVATION, dict(RESERVATION, id=8, ipAddress=CURRENT)])),
                (F, dict(self.data[F], rules=[dict(ipAddress=CURRENT)])),
                ("/service/upnp/portmapping", [dict(ipAddress=IP)]),
                ("/service/dmz", dict(active=True, destination=CURRENT)),
                ("/service/dmz", dict(active=True, destination=IP))):
            with self.subTest(path=path), patch.dict(self.data, {path: value}):
                first, last = self.launch(MCP + [ENABLE], preview(CHANGE), approval())
                self.assertIn("review", str(first))
                self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_existing_edit_cannot_change_target_implicitly(self):
        self.assertEqual(self.launch(["preview-rule", MOVE["kind"], *CLI[2:]])[1]["status"], "review")
        self.assertFalse(self.writes)

    def test_stale_client(self):
        self.stale[DEVICES] = [dict(CLIENT, ipAddress="192.168.1.22")]
        self.assertTrue(self.apply(CHANGE)["isError"])
        self.assertFalse(self.writes)

    def test_require_https_and_writable_session(self):
        self.assertNotEqual(self.launch(CLI + [ENABLE, "--confirm", "--http"])[0], 0)
        self.data["/gateway/users/login"]["readOnly"] = True
        self.assertNotEqual(self.launch(CLI + [ENABLE, "--confirm"])[0], 0)
        self.assertFalse(self.writes)

    def test_client_changed_during_write(self):
        self.after[DEVICES] = [dict(CLIENT, id=23)]
        result = json.loads(self.apply(CHANGE)["content"][0]["text"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertFalse(result["settings_match"])
        self.assertEqual(len(self.writes), 1)

    def test_failed_write_no_retry(self):
        self.fail_write = True
        result = json.loads(self.apply(CHANGE)["content"][0]["text"])
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertEqual(len(self.writes), 1)
