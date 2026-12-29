import json

from docsis import modem
from inventory import CATALOG
from test_existing_change import MockRouterCase, MCP, ROUTER, call


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.values = {
            "docsis_get": dict(connectionState=10, BPIState=2, docsisCert=True, version="docsis 3.1",
                               cm={"macAddress": "private-label"}),
            "docsis_channel_get": dict(downstream=[dict(channel=1, powerLevel="-3.5", snrLevel=37)],
                                       upstream=[], errorCodewords=[dict(correctable=2, uncorrectable=0)]),
            "docsis_initial_procedure_get": dict(ds="Completed", us="In Progress"),
            "network_docsis_mta_get": {},
            "network_docsis_mta_line_get": [dict(lineno=1, hookState=False, number="private-label")],
            "network_docsis_mta_proceduce_get": dict(dhcp="Completed", tftp="private-label"),
            "frequency_get": dict(initialFrequency="321")}
        for op, value in self.values.items():
            self.data[CATALOG[op]["path"]] = value

    def screen(self, name):
        code, cli = self.launch(["screen", name, *ROUTER])
        reply, = self.launch(MCP, call("read_router_screen", {"screen": name}))
        self.assertEqual(code, 0)
        self.assertEqual(cli, json.loads(reply["content"][0]["text"]))
        self.assertNotIn("private-label", str(reply))
        for op in cli["panels"]:
            self.assertEqual(self.calls.count(("GET", CATALOG[op]["path"])), 2)
        self.assertFalse(self.writes)
        return cli

    def test_cable(self):
        panels = self.screen("CABLEMODEM")["panels"]
        self.assertEqual(panels["docsis_get"], dict(connection_state="operational", bpi_state="bpi_plus",
                                                    certificate_installed=True, version="DOCSIS 3.1"))
        row, = panels["docsis_channel_get"]["downstream"]
        self.assertEqual((row["power_dbmv"], row["snr_db"], row["correctable"]), (-3.5, 37, 2))
        self.assertEqual(panels["docsis_initial_procedure_get"]["us"], "In Progress")

    def test_phone(self):
        panels = self.screen("MTA")["panels"]
        self.assertEqual(panels["network_docsis_mta_line_get"], {"1": None, "2": "off_hook"})
        self.assertIsNone(panels["network_docsis_mta_proceduce_get"]["tftp"])

    def test_frequency(self):
        self.assertEqual(self.screen("INITIAL_SCAN")["panels"]["frequency_get"]["initial_frequency_mhz"], 321)

    def test_disagreeing_channel_count(self):
        self.values["docsis_channel_get"]["numOfDownstream"] = 2
        data = self.screen("CABLEMODEM")["panels"]["docsis_channel_get"]
        self.assertIn("errorCodewords", data["unavailable"])
        self.assertIsNone(data["downstream"][0]["correctable"])
        self.assertEqual(data["downstream"][0]["channel"], 1)

    def test_failed_response(self):
        self.values["docsis_get"]["success"] = False
        self.values["docsis_channel_get"]["downstream"][0]["error"] = True
        result = self.screen("CABLEMODEM")
        self.assertIn("docsis_get", result["unavailable"])
        row, = result["panels"]["docsis_channel_get"]["downstream"]
        self.assertTrue(all(value is None for value in row.values()))

    def test_no_guessed_states(self):
        for value in (True, -1, 99, "private-label", []):
            data = modem(dict(connectionState=value, BPIState=value, version=value))
            self.assertTrue(all(field is None for field in data.values()))
        self.assertEqual(modem(dict(connectionState=0))["connection_state"], "not_ready")
        self.assertEqual(modem(dict(connectionState=11))["connection_state"], "access_denied")
