from copy import deepcopy
import io
import json
import unittest
from unittest.mock import Mock, patch

from change_contract import prepare, apply_creation
from jcom_router import Router, mcp, STATIC_WRITE

IP = "192.168.1.20"
MAC = "02:00:00:00:00:01"
DEV = {"id": 9, "name": "Example Device", "ipAddress": IP, "macAddress": MAC, "connected": True}
RES = {"ipAddress": IP, "macAddress": MAC, "deviceId": 9}
FWD = {"active": True, "serviceType": "example", "ipAddress": IP, "protocol": "UDP",
       "externalPort": {"start": 50000, "end": 50000}, "localPort": {"start": 50001, "end": 50001}}
DATA = {"dmz": {"active": False}, "triggers": {"rules": []}, "devices": [DEV], "reservation": {"active": True, "maxRules": 32, "rules": [RES]},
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

    def test_error_in_unrelated_mapping_blocks_forward_before_post(self):
        for row in (dict(externalPort=52000, failure=True), dict(externalPort=52000, errorCode=1),
                    dict(externalPort=dict(start=52000, end=52000, errorCode=1))):
            request = Mock()
            result = apply_creation(dict(DATA, upnp=[row]), FORWARD, "2.1.5", request,
                                    confirm=True, rule_label="example")
            self.assertEqual(result["status"], "review")
            self.assertFalse(result["write_attempted"])
            self.assertIsNone(result["request_body_preview"])
            request.assert_not_called()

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

    def test_dhcp_and_individual_reservation_state(self):
        for change in (FORWARD, RESERVE):
            for field in ("lan", "ipv4", "dhcp"):
                data = deepcopy(DATA)
                if change == RESERVE:
                    data["reservation"]["rules"] = []
                lan = data["lan"]
                {"lan": lan, "ipv4": lan["ipv4"], "dhcp": lan["ipv4"]["dhcp"]}[field]["success"] = False
                self.assertEqual(prepare(data, change, "2.1.5")["status"], "review")
        for flag in (False, 1, None):
            data = deepcopy(DATA)
            data["reservation"]["rules"][0]["active"] = flag
            self.assertEqual(prepare(data, FORWARD, "2.1.5")["status"], "review")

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
            DATA["forwarded"], DATA["reservation"], DATA["devices"], DATA["upnp"], {"rules":[]}, DATA["lan"], {},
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

    def test_apply_forward_success_once(self):
        post = Mock(side_effect=[{}, dict(DATA["forwarded"],rules=[FWD]), DATA["reservation"], DATA["devices"],
                                 DATA["lan"], DATA["upnp"], DATA["triggers"]])
        result = apply_creation(DATA, FORWARD, "2.1.5", post, confirm=True, rule_label="example")
        self.assertEqual(result["status"], "applied_readback_verified")
        self.assertTrue(result["changes_applied"])
        self.assertFalse(result["write_verified_on_device"])
        self.assertTrue(result["destination_verified"])
        self.assertEqual(post.call_count, 7)
        self.assertEqual(post.call_args_list[0].args, ("/service/portForwarding", FWD))
        self.assertEqual(post.call_args_list[1].args, ("/service/portForwarding",))

    def test_forward_requires_trigger_table_before_submission(self):
        data = deepcopy(DATA)
        del data["triggers"]
        request = Mock()
        with self.assertRaises(ValueError):
            apply_creation(data, FORWARD, "2.1.5", request, confirm=True, rule_label="example")
        request.assert_not_called()

    def test_forward_context_drift_after_creation(self):
        for key, value in (("lan", {}), ("upnp", [{"externalPort": 50000}]),
                           ("triggers", {"rules": [], "active": True}),
                           ("triggers", RuntimeError("private-label"))):
            context = dict(DATA, **{key: value})
            request = Mock(side_effect=[{}, dict(DATA["forwarded"], rules=[FWD]), DATA["reservation"],
                                        DATA["devices"], context["lan"], context["upnp"], context["triggers"]])
            result = apply_creation(DATA, FORWARD, "2.1.5", request, confirm=True, rule_label="example")
            self.assertEqual(result["status"], "write_outcome_uncertain")
            self.assertTrue(result["destination_verified"])
            self.assertIs(result["forwarding_context_match"], None if isinstance(value, Exception) else False)
            self.assertIsNone(result["changes_applied"])
            self.assertNotIn("private-label", str(result))
            self.assertEqual(sum(len(c.args) > 1 for c in request.call_args_list), 1)

    def test_forward_destination_read_failure(self):
        for reads in ([RuntimeError("private-label")], [DATA["reservation"], RuntimeError("private-label")]):
            request = Mock(side_effect=[{}, dict(DATA["forwarded"], rules=[FWD]), *reads])
            result = apply_creation(DATA, FORWARD, "2.1.5", request, confirm=True, rule_label="example")
            self.assertTrue(result["settings_match"])
            self.assertIsNone(result["destination_verified"])
            self.assertIsNone(result["changes_applied"])
            self.assertEqual(result["status"], "write_outcome_uncertain")
            self.assertNotIn("private-label", str(result))
            self.assertEqual(request.call_count, 2 + len(reads))
            self.assertEqual(sum(len(c.args) > 1 for c in request.call_args_list), 1)

    def test_apply_reservation_resolves_target_locally(self):
        data = deepcopy(DATA)
        data["reservation"]["rules"] = []
        post = Mock(side_effect=[{}, DATA["reservation"], DATA["lan"], DATA["dmz"],
                                DATA["forwarded"], DATA["upnp"], DATA["devices"]])
        result = apply_creation(data, RESERVE, "2.1.5", post, confirm=True)
        self.assertEqual(result["status"], "applied_readback_verified")
        self.assertEqual(post.call_args_list[0].args, ("/service/reservedIP", {"rule":{
            "ipAddress":IP,"macAddress":MAC,"deviceId":DEV["id"],"deviceName":DEV["name"]}}))
        self.assertNotIn(MAC,json.dumps(result))
        self.assertNotIn(DEV["name"],json.dumps(result))

    def test_apply_uncertain_no_retry(self):
        for post_outcome, readback in [
            (RuntimeError("transport"), DATA["forwarded"]),
            ({}, RuntimeError("readback")),
            ({}, dict(DATA["forwarded"],rules=[dict(FWD,ipAddress="192.168.1.99")])),
            ({}, dict(DATA["forwarded"],rules=[FWD,FWD])),
            ({}, dict(DATA["forwarded"],active=False,rules=[FWD])),
        ]:
            post = Mock(side_effect=[post_outcome,readback])
            result = apply_creation(DATA, FORWARD, "2.1.5", post, confirm=True,rule_label="example")
            self.assertEqual(result["status"], "write_outcome_uncertain")
            self.assertIsNone(result["changes_applied"])
            self.assertEqual(post.call_count,2)

    def test_matching_table_does_not_override_failed_post(self):
        for reply in (RuntimeError("lost response"), {"success": False}, {"success": 1},
                      {"error": "private-label"}, {"errors": ["private-label"]},
                      {"errorCode": 1, "success": True}, {"failure": True}, {"errors": []}):
            with self.subTest(reply=reply):
                post = Mock(side_effect=[reply, dict(DATA["forwarded"], rules=[FWD])])
                result = apply_creation(DATA, FORWARD, "2.1.5", post, confirm=True, rule_label="example")
                self.assertEqual(result["status"], "write_outcome_uncertain")
                self.assertIsNone(result["changes_applied"])
                self.assertTrue(result["settings_match"])
                self.assertEqual(result["post_response_received"], isinstance(reply, dict))
                self.assertNotIn("private-label", str(result))
                self.assertEqual(post.call_count, 2)

    def test_apply_reject_invalid_and_duplicate(self):
        post = Mock()
        for change, firmware, confirm, label in [
            (FORWARD, "2.1.5", False,"example"),
            (FORWARD, "2.1.5", 1,"example"),
            (FORWARD, "2.1.5", True,"a/b"),
            (dict(FORWARD,internal_port=True), "2.1.5",True,"example"),
            (dict(FORWARD,path="/wifi"), "2.1.5",True,"example"),
            (FORWARD, "2.1.6",True,"example"),
            (RESERVE, "2.1.5",True,"example"),
        ]:
            with self.assertRaises((ValueError,RuntimeError)):
                apply_creation(DATA,change,firmware,post,confirm=confirm,rule_label=label)
        for rows,status in [([FWD],"already_configured"),([dict(FWD,ipAddress="192.168.1.99")],"review")]:
            data = deepcopy(DATA)
            data["forwarded"]["rules"] = rows
            result = apply_creation(data,FORWARD,"2.1.5",post,confirm=True,rule_label="example")
            self.assertEqual(result["status"],status)
            self.assertFalse(result["write_attempted"])
        post.assert_not_called()

    def test_ambiguous_reservations_block_writes(self):
        for row in (dict(RES, deviceId=10), {}, dict(RES, macAddress="invalid")):
            data = deepcopy(DATA)
            data["reservation"]["rules"] = [row]
            request = Mock()
            result = apply_creation(data, FORWARD, "2.1.5", request, confirm=True, rule_label="example")
            self.assertEqual(result["status"], "review")
            request.assert_not_called()

    def test_apply_no_unrelated_changes(self):
        old = dict(FWD,externalPort={"start":50002,"end":50002})
        data = deepcopy(DATA)
        data["forwarded"]["rules"] = [old]
        post = Mock(side_effect=[{},dict(DATA["forwarded"],rules=[FWD])])
        result=apply_creation(data,FORWARD,"2.1.5",post,confirm=True,rule_label="example")
        self.assertEqual(result["status"],"write_outcome_uncertain")

    def test_router_dispatch_and_readback(self):
        r = Router("192.168.1.1")
        r._request = Mock(side_effect=[
            {"web_key":"test"},{"accessToken":"test"},
            {"modelName":"HGJ310V4","software":{"version":"2.1.5"}},{},
            DATA["forwarded"],DATA["reservation"],DATA["devices"],DATA["upnp"],{"rules":[]},DATA["lan"],
            {},dict(DATA["forwarded"],rules=[FWD]),DATA["reservation"],DATA["devices"],
            DATA["lan"],DATA["upnp"],DATA["triggers"],{}
        ])
        result = r.diagnostics("user","dummy",change=FORWARD,apply_change=True,confirm=True,rule_label="example")
        self.assertEqual(result["status"],"applied_readback_verified")
        writes = [c.args[0] for c in r._request.call_args_list if len(c.args)>1]
        self.assertEqual(writes,["/gateway/users/login","/service/portForwarding","/gateway/users/logout"])
        self.assertIsNone(r.token)

    def test_mcp_write_not_visible_by_default(self):
        def launch(writers):
            stdin=io.StringIO(json.dumps({"jsonrpc":"2.0","id":1,"method":"tools/list"})+"\n")
            stdout=io.StringIO()
            with patch("sys.stdin",stdin),patch("sys.stdout",stdout):
                mcp(live=Mock(),writers=writers)
            return json.loads(stdout.getvalue())["result"]["tools"]
        self.assertNotIn(STATIC_WRITE["name"],[t["name"] for t in launch({})])
        tool=next(t for t in launch({STATIC_WRITE["name"]:Mock()}) if t["name"]==STATIC_WRITE["name"])
        self.assertFalse(tool["annotations"]["readOnlyHint"])
        self.assertTrue(tool["annotations"]["destructiveHint"])


if __name__ == "__main__":
    unittest.main()
