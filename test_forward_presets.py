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

    def test_preset_display_only_for_exact_matches(self):
        self.data[F]["rules"] = [dict(FTP, id=1), dict(FTP, id=2, localPort=dict(start=22, end=23)),
                                  dict(FTP, id=3, serviceType="private-label"), dict(FTP, id=4, protocol="UDP")]
        code, cli = self.launch(["get", "portforwarding_list", *ROUTER])
        self.assertEqual(code, 0)
        reply, = self.launch(MCP, call("read_router_screen", dict(screen="PORT_FORWARDING", lan_ipv4=IP)))
        target = json.loads(reply["content"][0]["text"])["panels"]["target_summary"]
        for rows in (cli["settings"]["entries"], target["port_rules"]):
            self.assertEqual([row.get("service_preset") for row in rows], ["FTP", None, None, None])
            self.assertNotIn("private-label", str(rows))
        self.assertFalse(self.writes)

    def test_preview_reports_current_preset_independently_of_new_choice(self):
        self.data[F]["rules"] = [dict(FTP, id=4)]
        edit = dict(EDIT, external_port=20, external_port_end=21, protocol="TCP")
        first, same = self.launch(MCP, preview(edit), preview(dict(edit, service_preset="FTP")))
        result = json.loads(first["content"][0]["text"])
        self.assertEqual(result["before"]["service_preset"], "FTP")
        self.assertEqual(result["after_proposed"]["service_preset"], "HTTPS")
        self.assertEqual(json.loads(same["content"][0]["text"])["status"], "already_configured")
        self.data[F]["rules"] = [dict(FORWARD, serviceType="HTTPS")]
        mismatch, = self.launch(MCP, preview(EDIT))
        self.assertIsNone(json.loads(mismatch["content"][0]["text"])["before"]["service_preset"])
        self.assertFalse(self.writes)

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
        self.check_cli(dict(EDIT, external_port_end=50010))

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


class OfflinePlans(MockRouterCase):
    def compare(self, args, fields):
        code, cli = self.launch(["plan", *args])
        self.assertEqual(code, 0)
        reply, = self.launch(["mcp"], call("plan_port_forwarding", fields))
        self.assertEqual(cli, json.loads(reply["content"][0]["text"]))
        self.assertFalse(cli["conflicts_checked"])
        self.assertFalse(cli["changes_applied"])
        self.assertFalse(self.calls)
        return cli

    def test_all_presets_offline(self):
        for name, (start, end, protocol) in PRESETS.items():
            result = self.compare(["--service-preset", name], dict(service_preset=name))
            self.assertEqual(result["service_preset"], name)
            self.assertEqual(result["protocol"], protocol)
            self.assertEqual(result["port_count"], end - start + 1)
            for side in ("external", "internal"):
                self.assertEqual(result[side + "_port"], start)
                self.assertEqual(result[side + "_port_end"], end)

    def test_range_and_single_translation(self):
        result = self.compare(["--port", "65530", "--external-port-end", "65535", "--protocol", "TCP/UDP"],
                              dict(port=65530, external_port_end=65535, protocol="TCP/UDP"))
        self.assertEqual(result["port_count"], 6)
        self.assertEqual(result["internal_port_end"], 65535)
        self.assertIn("UPnP", str(result["cautions"]))
        single = self.compare(["--port", "55000", "--internal-port", "55001", "--protocol", "UDP"],
                              dict(port=55000, internal_port=55001, protocol="UDP"))
        self.assertEqual(single["internal_port_end"], 55001)
        self.assertEqual(single["port_count"], 1)

    def test_fail_closed(self):
        base = dict(port=55000, protocol="TCP")
        for fields in (dict(port=55000), dict(base, external_port_end=True), dict(base, internal_port=None),
                       dict(base, external_port_end=54999), dict(base, external_port_end=65536),
                       dict(base, external_port_end=55010, internal_port=55001), dict(base, confirm=True),
                       dict(service_preset=[]), dict(service_preset="unknown"), dict(base, service_preset="HTTP")):
            reply, = self.launch(["mcp"], call("plan_port_forwarding", fields))
            self.assertTrue(reply["isError"])
        for flags in (["--port", "55000"], ["--service-preset", "FTP", "--protocol", "TCP"],
                      ["--port", "55000", "--protocol", "UDP", "--external-port-end", "50000"]):
            self.assertNotEqual(self.launch(["plan", *flags])[0], 0)
        self.assertFalse(self.calls)
