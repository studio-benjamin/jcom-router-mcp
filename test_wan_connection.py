import json

from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, approval, call
from wan_connection import CONNECT, DISCONNECT, BRIDGE, ROUTER as WAN_ROUTER
from inventory import coverage

MODE = "/network/qmode"
WAN = "/network/wan"
FLAG = "--enable-device-action"


def data(**fields):
    row = dict(id=0, switchMode="router", connectivity="disconnected",
               ipv6Connectivity="disconnected", name="private-label")
    row.update(fields)
    return {"interfaces": [row]}


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data["/gateway/about"]["serialNo"] = "private-label"
        self.data[MODE] = {"operation": "router"}
        self.data[WAN] = data()
        self.after[WAN] = data(connectivity="connected")

    def run_mcp(self, kind=CONNECT, **extra):
        return self.launch(MCP + [ENABLE, FLAG, kind],
                           call("preview_router_setting", dict(kind=kind, **extra)), approval(), approval())

    def test_connect_once(self):
        first, second, replay = self.run_mcp()
        self.assertEqual(json.loads(first["content"][0]["text"])["expires_in_seconds"], 30)
        result = json.loads(second["content"][0]["text"])
        self.assertEqual(result["status"], "wan_connection_state_observed")
        self.assertTrue(result["other_fields_match"])
        self.assertFalse(result["write_verified_on_device"])
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("POST", WAN + "/0/connect", {})])
        self.assertEqual(self.calls[-2], ("GET", WAN))

    def test_disconnect_v6_only_and_dry_run(self):
        self.data[WAN] = data(ipv6Connectivity="connected")
        self.after[WAN] = data()
        args = ["apply-setting", DISCONNECT, *ROUTER]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        for flags in ([ENABLE], [ENABLE, FLAG, CONNECT], [FLAG, DISCONNECT]):
            code, result = self.launch(args + flags + ["--confirm"])
            if ENABLE in flags:
                self.assertNotEqual(code, 0)
            else:
                self.assertEqual(result["status"], "preview_only")
        self.assertFalse(self.writes)
        code, result = self.launch(args + [ENABLE, FLAG, DISCONNECT, "--confirm"])
        self.assertEqual(code, 0)
        self.assertTrue(result["action_verified"])
        self.assertEqual(self.writes, [("POST", WAN + "/0/disconnect", {})])

    def test_refuse_invalid_target_or_state(self):
        self.assertTrue(self.run_mcp(interface_id=1)[0]["isError"])
        self.assertTrue(self.run_mcp(DISCONNECT)[0]["isError"])
        for value in (data(id=False), data(id=1), data(switchMode="bridge"), data(connectivity="connecting"),
                      data(ipv6Connectivity=None), data(ipv6Connectivity="connected"),
                      {"interfaces": data()["interfaces"] * 2}):
            self.data[WAN] = value
            self.assertTrue(self.run_mcp()[0]["isError"])
        self.assertFalse(self.writes)

    def test_stale_ticket(self):
        for value in (data(name="changed"), data(connectivity="connected")):
            self.stale[WAN] = value
            self.assertTrue(self.run_mcp()[1]["isError"])
        self.assertFalse(self.writes)

    def test_timeout_even_if_state_changed(self):
        self.fail_write = True
        code, result = self.launch(["apply-setting", CONNECT, *ROUTER, ENABLE, FLAG, CONNECT, "--confirm"])
        self.assertNotEqual(code, 0)
        self.assertEqual(result["after"]["ipv4"], "connected")
        self.assertFalse(result["action_verified"])
        self.assertEqual(len(self.writes), 1)

    def test_drift_and_missing_readback(self):
        for value in (None, data(), data(connectivity="connected", dynamicIp={"address": "private-label"})):
            self.writes.clear()
            self.after[WAN] = value
            result = json.loads(self.run_mcp()[1]["content"][0]["text"])
            self.assertEqual(result["status"], "wan_connection_uncertain")
            self.assertIsNone(result["changes_applied"])
            self.assertEqual(len(self.writes), 1)

    def test_bridge_mcp(self):
        self.after[WAN] = data(switchMode="bridge")
        preview, response, replay = self.run_mcp(BRIDGE)
        first = json.loads(preview["content"][0]["text"])
        self.assertEqual(first["expires_in_seconds"], 30)
        self.assertEqual(first["before"]["switch_mode"], "router")
        result = json.loads(response["content"][0]["text"])
        self.assertEqual(result["after"], {"interface_id": 0, "switch_mode": "bridge"})
        self.assertTrue(result["other_fields_match"])
        self.assertFalse(result["write_verified_on_device"])
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("POST", WAN + "/0/bridge", {})])
        for path in (MODE, WAN):
            self.assertEqual(self.calls.count(("GET", path)), 3)

    def test_router_cli(self):
        self.data[WAN], self.after[WAN] = data(switchMode="bridge"), data()
        args = ["apply-setting", WAN_ROUTER, *ROUTER]
        for flags in ([], [ENABLE, FLAG, WAN_ROUTER], [FLAG, WAN_ROUTER, "--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        for flags in ([], [FLAG, BRIDGE], [FLAG, "switch_to_router"], [FLAG, WAN_ROUTER, "--http"]):
            self.assertNotEqual(self.launch(args + [ENABLE, "--confirm"] + flags)[0], 0)
        self.assertFalse(self.writes)
        code, result = self.launch(args + [ENABLE, FLAG, WAN_ROUTER, "--confirm"])
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "wan_connection_state_observed")
        self.assertEqual(self.writes, [("POST", WAN + "/0/router", {})])

    def test_refuse_ambiguous_or_other_modes(self):
        self.assertTrue(self.run_mcp(WAN_ROUTER)[0]["isError"])
        self.assertTrue(self.run_mcp(BRIDGE, interface_id=1)[0]["isError"])
        for mode in ("ap", "mesh router", None):
            self.data[MODE] = {"operation": mode}
            self.assertTrue(self.run_mcp(BRIDGE)[0]["isError"])
        self.data[MODE] = {"operation": "router"}
        for value in (data(id=True), data(id=1), data(switchMode="ap"), data(success=False),
                      {"interfaces": data()["interfaces"] * 2}, dict(data(), error="private-label")):
            self.data[WAN] = value
            self.assertTrue(self.run_mcp(BRIDGE)[0]["isError"])
        self.assertFalse(self.writes)

    def test_mode_stale_configuration(self):
        for path, value in ((MODE, {"operation": "router", "qmode": "router"}), (WAN, data(name="different"))):
            self.calls.clear()
            self.stale = {path: value}
            self.assertTrue(self.run_mcp(BRIDGE)[1]["isError"])
        self.assertFalse(self.writes)

    def test_mode_drift_or_lost_response(self):
        for self.fail_write, value in ((False, None), (False, data()), (True, data(switchMode="bridge")),
                                       (False, data(switchMode="bridge", connectivity="connected"))):
            self.writes.clear()
            self.after[WAN] = value
            result = json.loads(self.run_mcp(BRIDGE)[1]["content"][0]["text"])
            self.assertEqual(result["status"], "wan_connection_uncertain")
            self.assertIsNone(result["changes_applied"])
            self.assertEqual(self.writes, [("POST", WAN + "/0/bridge", {})])

    def test_modes_coverage(self):
        ops = {row["name"]: row["status"] for row in coverage("network")["operations"]}
        for name in ("switchmode_bridge", "switchmode_router"):
            self.assertEqual(ops[name], "experimental_action")
        page = coverage(screen="INTERNET_SETTING")["screens"]["INTERNET_SETTING"]
        self.assertTrue({BRIDGE, WAN_ROUTER}.issubset(page["experimental_action"]))
