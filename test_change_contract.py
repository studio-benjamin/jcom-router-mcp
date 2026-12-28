from copy import deepcopy
import io
import json
import unittest
from unittest.mock import Mock, patch

from change_contract import prepare
from jcom_router import Router, mcp

IP = "192.168.1.20"
MAC = "02:00:00:00:00:01"
DEV = {"id": 9, "name": "Example Device", "ipAddress": IP, "macAddress": MAC, "connected": True}
RES = {"ipAddress": IP, "macAddress": MAC, "deviceId": 9}
FWD = {"active": True, "serviceType": "example", "ipAddress": IP, "protocol": "UDP",
       "externalPort": {"start": 50000, "end": 50000}, "localPort": {"start": 50001, "end": 50001}}
DATA = {"devices": [DEV], "reservation": {"active": True, "maxRules": 32, "rules": [RES]},
        "forwarded": {"active": True, "maxRules": 32, "rules": []}, "upnp": [],
        "lan": {"ipv4": {"ipAddress": "192.168.1.1", "subnet": "255.255.255.0",
                         "dhcp": {"active": True, "startIP": "192.168.1.2", "endIP": "192.168.1.254"}}}}
FORWARD = {"kind": "add_static_forward", "lan_ipv4": IP, "external_port": 50000,
           "internal_port": 50001, "protocol": "UDP"}
RESERVE = {"kind": "reserve_ip", "lan_ipv4": IP}


class Tests(unittest.TestCase):
    def test_forward_contract_only(self):
        result = prepare(DATA, FORWARD, "2.1.5")
        self.assertEqual(result["status"], "request_draft_only")
        self.assertEqual(result["request_contract"]["path"], "/service/portForwarding")
        self.assertEqual(result["request_body_preview"]["localPort"]["end"], 50001)
        self.assertEqual(result["request_body_preview"]["externalPort"]["start"], 50000)
        self.assertEqual(result["request_body_preview"]["protocol"], "UDP")
        self.assertFalse(result["can_apply"])
        self.assertFalse(result["changes_applied"])
        self.assertFalse(result["write_verified_on_device"])

    def test_reserve_contract_and_privacy(self):
        data = deepcopy(DATA)
        data["reservation"]["rules"] = []
        result = prepare(data, RESERVE, "2.1.5")
        self.assertEqual(result["status"], "request_draft_only")
        self.assertEqual(result["request_contract"]["path"], "/service/reservedIP")
        self.assertEqual(result["request_body_preview"]["rule"]["ipAddress"], IP)
        self.assertNotIn(MAC, json.dumps(result))
        self.assertNotIn(DEV["name"], json.dumps(result))
        self.assertFalse(result["can_apply"])

    def test_idempotent(self):
        data = deepcopy(DATA)
        data["forwarded"]["rules"] = [FWD]
        for change in (FORWARD, RESERVE):
            result = prepare(data, change, "2.1.5")
            self.assertEqual(result["status"], "already_configured")
            self.assertIsNone(result["request_body_preview"])

    def test_block_conflict_and_unknown_rule(self):
        for rule in (dict(FWD, ipAddress="192.168.1.98"), {"externalPort": "unknown"}):
            data = deepcopy(DATA)
            data["forwarded"]["rules"] = [rule]
            result = prepare(data, FORWARD, "2.1.5")
            self.assertEqual(result["status"], "review")
            self.assertIsNone(result["request_body_preview"])

    def test_block_duplicate_and_other_ip_reservations(self):
        for reservation in (dict(RES), dict(RES, ipAddress="192.168.1.50")):
            data = deepcopy(DATA)
            data["reservation"]["rules"].append(reservation)
            result = prepare(data, FORWARD, "2.1.5")
            self.assertEqual(result["status"], "review")
            self.assertFalse(result["can_apply"])

    def test_lan_gateway_wrong_subnet_and_capacity(self):
        for key, value in (("ipAddress", IP), ("subnet", "255.255.255.255")):
            data = deepcopy(DATA)
            data["lan"]["ipv4"][key] = value
            self.assertEqual(prepare(data, FORWARD, "2.1.5")["status"], "review")
        data = deepcopy(DATA)
        data["forwarded"]["maxRules"] = 0
        self.assertEqual(prepare(data, FORWARD, "2.1.5")["status"], "review")

    def test_failed_closed_firmware_and_bad_tables(self):
        with self.assertRaises(RuntimeError):
            prepare(DATA, FORWARD, "2.1.6")
        for key in ("devices", "reservation", "forwarded", "upnp", "lan"):
            data = deepcopy(DATA)
            data.pop(key)
            with self.assertRaises(RuntimeError):
                prepare(data, FORWARD, "2.1.5")

    def test_mcp_entrypoint_uses_only_mock_get(self):
        # Login/logout are normal session management; no config write is permitted.
        r = Router("192.168.1.1")
        r._request = Mock(side_effect=[
            {"web_key":"test"}, {"accessToken":"test"},
            {"modelName":"HGJ310V4","software":{"version":"2.1.5"}}, {},
            DATA["forwarded"], DATA["reservation"], DATA["devices"], DATA["upnp"], DATA["lan"], {},
        ])
        def live(name, args):
            return r.diagnostics("user", "dummy", change=args, prepare_change=True)
        messages = [{"jsonrpc":"2.0","id":1,"method":"tools/list"},
                    {"jsonrpc":"2.0","id":2,"method":"tools/call",
                     "params":{"name":"prepare_router_change","arguments":FORWARD}}]
        stdin = io.StringIO("\n".join(json.dumps(x) for x in messages))
        stdout = io.StringIO()
        with patch("sys.stdin", stdin), patch("sys.stdout", stdout):
            mcp(live=live)
        replies = [json.loads(line) for line in stdout.getvalue().splitlines()]
        tool = next(t for t in replies[0]["result"]["tools"] if t["name"]=="prepare_router_change")
        self.assertTrue(tool["annotations"]["readOnlyHint"])
        result = json.loads(replies[1]["result"]["content"][0]["text"])
        self.assertEqual(result["status"], "request_draft_only")
        writes = [c.args[0] for c in r._request.call_args_list if len(c.args) > 1]
        self.assertEqual(writes, ["/gateway/users/login", "/gateway/users/logout"])
        self.assertIsNone(r.token)


if __name__ == "__main__":
    unittest.main()
