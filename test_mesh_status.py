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
