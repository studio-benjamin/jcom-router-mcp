import json

from change_contract import prepare
from forward_presets import PRESETS
from test_change_contract import DATA
from test_existing_change import (MockRouterCase, MCP, ENABLE, ROUTER, F, IP, FORWARD, DELETE_F,
                                  preview, approval, call)
from test_forward_ranges import CREATE, OPT
from test_forward_targets import GROUP
from test_port_trigger import PATH, ROW, UPNP

ADD = dict(kind="add_static_forward", lan_ipv4=IP, service_preset="FTP")
EDIT = dict(DELETE_F, kind="preset_forward", service_preset="HTTPS")
DUAL = dict(CREATE, protocol="TCP/UDP", rule_label="example")
FTP = dict(active=True, ipAddress=IP, serviceType="FTP", protocol="TCP",
           localPort=dict(start=20, end=21), externalPort=dict(start=20, end=21))


class Tests(MockRouterCase):
    def create(self, change):
        return self.launch(MCP + [OPT], call("apply_router_creation", dict(change, confirm=True)))[0]

    def test_all_presets(self):
        self.assertEqual(len(PRESETS), 15)
        for name, (start, end, protocol) in PRESETS.items():
            result = prepare(dict(DATA, triggers={"rules": []}), dict(ADD, service_preset=name), "2.1.5")
            self.assertEqual(result["request_body_preview"], dict(FTP, serviceType=name, protocol=protocol,
                             localPort=dict(start=start, end=end), externalPort=dict(start=start, end=end)))

    def test_cli_preset_dry_run(self):
        args = ["apply", ADD["kind"], *ROUTER, "--target", IP, "--service-preset", "FTP"]
        self.assertEqual(self.launch(args)[1]["request_body_preview"], FTP)
        self.assertNotEqual(self.launch(args + ["--protocol", "UDP", OPT, "--confirm"])[0], 0)
        self.assertFalse(self.writes)

    def test_mcp_preset_creation(self):
        self.after[F] = dict(self.data[F], rules=[dict(FTP, id=3)])
        self.assertIn("applied_readback_verified", str(self.create(ADD)))
        self.assertEqual(self.writes, [("POST", F, FTP)])

    def test_preset_replaces_range_with_single(self):
        self.data[F]["rules"] = [GROUP]
        updated = dict(GROUP, serviceType="HTTPS", protocol="TCP", localPort=dict(start=443, end=443),
                       externalPort=dict(start=443, end=443))
        self.after[F] = dict(self.data[F], rules=[updated])
        first, last = self.launch(MCP + [ENABLE], preview(dict(EDIT, external_port_end=50010)), approval())
        proposed = json.loads(first["content"][0]["text"])["after_proposed"]
        self.assertEqual(proposed, dict(service_preset="HTTPS", protocol="TCP", external_port=443,
                                        internal_port=443, active=True, lan_ipv4=IP))
        self.assertIn("applied_readback_verified", str(last))
        self.assertEqual(self.writes, [("PUT", F + "/4", updated)])

    def test_duplicate_label_and_mixed_input(self):
        for change in (dict(ADD, protocol="TCP"), dict(ADD, rule_label="manual"),
                       dict(ADD, service_preset="unknown"), dict(ADD, external_port_end=21)):
            self.assertTrue(self.create(change)["isError"])
        self.data[F]["rules"] = [dict(FORWARD, serviceType="ftp")]
        self.assertTrue(self.create(ADD)["isError"])
        self.assertFalse(self.writes)

    def test_dual_one_request(self):
        body = dict(GROUP, protocol="TCP/UDP")
        self.after[F] = dict(self.data[F], rules=[body])
        self.assertIn("applied_readback_verified", str(self.create(DUAL)))
        self.assertEqual(self.writes, [("POST", F, {k: v for k, v in body.items() if k != "id"})])

    def test_dual_conflicts_with_either_protocol(self):
        for proto in ("TCP", "UDP"):
            for path, table in [(F, dict(self.data[F], rules=[dict(FORWARD, protocol=proto)])),
                                (UPNP, [dict(externalPort=50010, protocol=proto)]),
                                (PATH, dict(rules=[dict(ROW, forwarded=dict(ROW["forwarded"], protocol=proto))]))]:
                old, self.data[path] = self.data[path], table
                self.assertIn("review", str(self.create(DUAL)))
                self.data[path] = old
        self.assertFalse(self.writes)

    def test_existing_dual_protocol_to_single(self):
        self.data[F]["rules"] = [dict(FORWARD, protocol="TCP/UDP")]
        change = dict(DELETE_F, kind="change_protocol_forward", protocol="TCP/UDP", new_protocol="UDP")
        self.verify(change, "PUT", F + "/4", FORWARD, F, dict(self.data[F], rules=[FORWARD]))

    def test_dual_cli(self):
        args = ["prepare", CREATE["kind"], *ROUTER, "--target", IP, "--external-port", "50000",
                "--internal-port", "50000", "--protocol", "TCP/UDP"]
        self.assertEqual(self.launch(args)[1]["request_body_preview"]["protocol"], "TCP/UDP")
        self.assertFalse(self.writes)
