import json

import mesh_status
from test_connected_devices import HOME, ONE, ROW, DEVICES
from test_existing_change import MockRouterCase, MCP, ROUTER, call

PATH = "/gateway/meshDevices"
ROOT = "02:00:00:00:00:ab"
AGENT = "02:00:00:00:00:cd"


class MeshTests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.client = dict(macAddress=ROW["macAddress"], palmac=AGENT.upper(), interface="2g",
                           rssi="-56", linkrate="144", name="private-label")
        self.mesh = dict(almac=ROOT, slave=[dict(almac=AGENT, interface="eth", rssi=-44)],
                         station=[self.client, dict(macAddress="02:00:00:00:00:03", palmac=ROOT,
                                                    interface="5g", rssi=-76, linkrate=400)])
        self.data.update({PATH: self.mesh, DEVICES: [ROW], ONE: ROW, "/gateway/connectivity": {},
                          "/network/interfaces": {"lan": [], "wan": []},
                          "/service/opensync": {"validCAs": "Installed"},
                          "/gateway/statuses/cpuUsage": [], "/gateway/statuses/memoryUsage": {}})

    def test_home_target(self):
        code, data = self.launch(["screen", "HOMEPAGE", *ROUTER, "--target", HOME["lan_ipv4"]])
        reply, = self.launch(MCP, call("read_router_screen", HOME))
        self.assertEqual(code, 0)
        self.assertEqual(data, json.loads(reply["content"][0]["text"]))
        root, agent = data["panels"][mesh_status.READ]["nodes"]
        self.assertEqual(root["stations"], [dict(interface="5g", rssi=-76, signal="weak", link_mbps=400)])
        self.assertEqual(agent["interface"], "wired")
        self.assertNotIn("rssi", agent)
        self.assertEqual(agent["stations"], [
            dict(interface="2.4g", rssi=-56, signal="good", link_mbps=144, selected=True)])
        for secret in (AGENT, ROOT, ROW["macAddress"], HOME["lan_ipv4"], ROW["name"], "private-label"):
            self.assertNotIn(secret.lower(), str(reply).lower())
        for path in (PATH, DEVICES, ONE):
            self.assertEqual(self.calls.count(("GET", path)), 2)
        self.assertFalse(self.writes)

    def test_standalone_and_failed_detail(self):
        code, data = self.launch(["get", mesh_status.READ, *ROUTER])
        reply, = self.launch(MCP, call("read_router_configuration", {"operation": mesh_status.READ}))
        self.assertEqual(code, 0)
        self.assertEqual(data, json.loads(reply["content"][0]["text"]))
        self.assertEqual(data["settings"]["station_rows"], 2)
        self.assertNotIn("selected", str(data))
        for bad in (dict(ROW, id=4), dict(ROW, success=False)):
            self.data[ONE] = bad
            result, = self.launch(MCP, call("read_router_screen", HOME))
            self.assertNotIn("selected", str(result))
            self.assertIn("devices_getOne", json.loads(result["content"][0]["text"])["unavailable"])
        self.assertFalse(self.writes)

    def test_ambiguous_associations(self):
        for changes, count in [(dict(slave=[dict(almac=ROOT)]), 2),
                               (dict(station=[self.client, self.client]), 2),
                               (dict(station=[dict(self.client, palmac="invalid")]), 1)]:
            data = mesh_status.describe(dict(self.mesh, **changes), ROW["macAddress"])
            self.assertEqual(data["unresolved_rows"], count)
            self.assertNotIn("selected", str(data))

    def test_signal_boundaries(self):
        for rssi, expected in [(0, "very_good"), (-55, "very_good"), (-75, "good"), (-100, "weak"),
                               (-101, None), (True, None), ("private-label", None), ([], None)]:
            self.client.update(rssi=rssi, linkrate=True)
            row = mesh_status.describe(self.mesh)["nodes"][1]["stations"][0]
            self.assertEqual(row["signal"], expected)
            self.assertIsNone(row["link_mbps"])

    def test_unavailable_and_empty(self):
        for bad in ([], {}, dict(self.mesh, success=False), dict(self.mesh, station=[{"error": True}])):
            self.assertEqual(mesh_status.describe(bad), {"format_unavailable": True})
        self.assertEqual(mesh_status.describe(dict(slave=[], station=[]))["station_rows"], 0)

    def test_backhaul_cli_and_mcp(self):
        relay = "02:00:00:00:00:ee"
        self.mesh["slave"][0].update(palmac=relay.upper(), uplink_rate="123", dnlink_rate=345)
        self.mesh["slave"].append(dict(almac=relay, palmac=ROOT, interface="5g", name="private-label"))
        code, result = self.launch(["screen", "HOMEPAGE", *ROUTER, "--target", HOME["lan_ipv4"]])
        reply, = self.launch(MCP, call("read_router_screen", HOME))
        self.assertEqual(code, 0)
        self.assertEqual(result, json.loads(reply["content"][0]["text"]))
        panel = result["panels"][mesh_status.READ]
        self.assertEqual(panel["selected_path"], [0, 2, 1])
        self.assertEqual(panel["unresolved_agents"], 0)
        _, child, parent = panel["nodes"]
        self.assertEqual((child["parent_node"], child["hops_to_router"]), (2, 2))
        self.assertEqual((parent["parent_node"], parent["hops_to_router"]), (0, 1))
        self.assertEqual((child["uplink_rate"], child["dnlink_rate"]), (123, 345))
        for secret in (relay, ROOT, AGENT, HOME["lan_ipv4"], ROW["macAddress"]):
            self.assertNotIn(secret.lower(), str(reply).lower())
        self.assertEqual(self.calls.count(("GET", PATH)), 2)
        self.assertFalse(self.writes)

    def test_broken_backhaul_keeps_direct_association(self):
        relay = "02:00:00:00:00:ee"
        for upstream in (None, AGENT, relay, "private-label"):
            agents = [dict(almac=AGENT, palmac=upstream, uplink_rate=True, dnlink_rate="private-label"),
                      dict(almac=relay, palmac=AGENT)]
            result = mesh_status.describe(dict(self.mesh, slave=agents), ROW["macAddress"].lower())
            self.assertEqual(result["unresolved_agents"], 2)
            self.assertIsNone(result["selected_path"])
            self.assertTrue(result["nodes"][1]["stations"][0]["selected"])
            for agent in result["nodes"][1:]:
                self.assertIsNone(agent["parent_node"])
                self.assertIsNone(agent["hops_to_router"])
            self.assertIsNone(result["nodes"][1]["uplink_rate"])
            self.assertIsNone(result["nodes"][1]["dnlink_rate"])
            self.assertNotIn("private-label", str(result))

    def test_duplicate_agent_and_direct_router(self):
        agent = dict(almac=AGENT, palmac=ROOT)
        data = dict(self.mesh, slave=[agent, dict(agent, almac=AGENT.upper())])
        result = mesh_status.describe(data, self.client["macAddress"].lower())
        self.assertEqual(result["unresolved_agents"], 2)
        self.assertNotIn("selected_path", result)
        self.assertEqual(mesh_status.describe(data, data["station"][1]["macAddress"])["selected_path"], [0])

    def test_client_fields_on_both_paths(self):
        self.mesh["slave"][0].update(interface="5g", security_type="WPA3-SAE")
        self.client.update(security_type="wpa2-psk", wirelessMode="802.11n",
                           uplink_rate="132", dnlink_rate=120)
        self.mesh["station"][1].update(security_type="NONE", wirelessMode="802.11ac",
                                        uplink_rate=256, dnlink_rate="512")
        code, cli = self.launch(["get", mesh_status.READ, *ROUTER])
        reply, = self.launch(MCP, call("read_router_screen", HOME))
        self.assertEqual(code, 0)
        for panel in (cli["settings"], json.loads(reply["content"][0]["text"])["panels"][mesh_status.READ]):
            root, agent = panel["nodes"]
            self.assertEqual(agent["security_type"], "WPA3-SAE")
            for node, expected in ((root, ("NONE", "802.11ac", 256, 512)),
                                   (agent, ("WPA2-PSK", "802.11n", 132, 120))):
                row, = node["stations"]
                self.assertEqual(tuple(row[k] for k in ("security_type", "wireless_mode",
                                                         "uplink_rate", "dnlink_rate")), expected)
        self.assertEqual(self.calls.count(("GET", PATH)), 2)
        self.assertFalse(self.writes)

    def test_unknown_client_fields_are_redacted(self):
        for mode in ("802.11ac", "private-label", [], None):
            self.client.update(wirelessMode=mode, security_type="private-label",
                               uplink_rate="private-label", dnlink_rate=False)
            result = mesh_status.describe(self.mesh)
            self.assertNotIn("private-label", str(result))
            row, = result["nodes"][1]["stations"]
            for field in ("security_type", "wireless_mode", "uplink_rate", "dnlink_rate"):
                self.assertIsNone(row[field])

    def test_wired_client_has_rates_without_radio_fields(self):
        self.client.update(interface="eth", security_type="NONE", wirelessMode="802.11n",
                           uplink_rate=0, dnlink_rate="65535")
        row, = mesh_status.describe(self.mesh)["nodes"][1]["stations"]
        self.assertEqual(row, dict(interface="wired", uplink_rate=None, dnlink_rate=65535))
