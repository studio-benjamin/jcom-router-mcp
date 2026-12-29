import json

from existing_change import ChangeSession
from test_change_contract import DATA, MAC
from jcom_router import RULE_PREVIEW
from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, F, FORWARD, IP, DELETE_F, preview, approval
from test_forward_targets import GROUP
from test_port_trigger import PATH, ROW, UPNP

PROTOCOL = dict(DELETE_F, kind="change_protocol_forward", new_protocol="TCP")
EXTERNAL = dict(DELETE_F, kind="change_external_forward", new_external_port=50123)
RENAME = dict(DELETE_F, kind="rename_forward", new_rule_label="private-label")


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data[F]["rules"] = [FORWARD]

    def test_protocol_range(self):
        self.data[F]["rules"] = [GROUP]
        updated = dict(GROUP, protocol="TCP")
        self.verify(dict(PROTOCOL, external_port_end=50010), "PUT", F + "/4", updated,
                    F, dict(self.data[F], rules=[updated]))
        self.check_cli(dict(PROTOCOL, external_port_end=50010))

    def test_cli_external(self):
        args = ["apply-rule", EXTERNAL["kind"], *ROUTER, "--target", IP, "--protocol", "UDP",
                "--external-port", "50000", "--new-external-port", "50123"]
        plan = self.launch(args)[1]
        self.assertEqual(plan["after_proposed"]["external_port"], 50123)
        self.assertFalse(self.writes)
        updated = dict(FORWARD, externalPort=dict(start=50123, end=50123))
        self.after[F] = dict(self.data[F], rules=[updated])
        self.assertEqual(self.launch(args + [ENABLE, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("PUT", F + "/4", updated)])
        self.check_mcp(EXTERNAL)

    def test_rename_no_label_in_results(self):
        updated = dict(FORWARD, serviceType="private-label")
        self.verify(RENAME, "PUT", F + "/4", updated, F, dict(self.data[F], rules=[updated]))
        self.check_cli(RENAME)

    def test_rename_duplicate(self):
        self.data[F]["rules"].append(dict(FORWARD, id=5, serviceType="PRIVATE-LABEL",
                                          externalPort=dict(start=50200, end=50200)))
        first, last = self.launch(MCP + [ENABLE], preview(RENAME), approval())
        self.assertIn("review", str(first))
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_new_protocol_collision_after_preview(self):
        self.data[F]["rules"] = [GROUP]
        self.stale[PATH] = dict(rules=[dict(ROW, forwarded=dict(ROW["forwarded"], protocol="tcp",
                                                              startRange=50010))])
        self.assertTrue(self.apply(dict(PROTOCOL, external_port_end=50010))["isError"])
        self.assertFalse(self.writes)

    def test_upnp_conflict(self):
        self.data[UPNP] = [dict(externalPort=50123, protocol="UDP")]
        first, last = self.launch(MCP + [ENABLE], preview(EXTERNAL), approval())
        self.assertIn("review", str(first))
        self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_noop_or_invalid(self):
        for change in (dict(RENAME, new_rule_label="example"), dict(PROTOCOL, new_protocol="UDP"),
                       dict(EXTERNAL, new_external_port=50000), dict(RENAME, new_rule_label="a"*33),
                       dict(PROTOCOL, new_protocol="OTHER"), dict(EXTERNAL, new_external_port=True),
                       dict(RENAME, new_protocol="TCP"), dict(EXTERNAL, external_port_end=50010)):
            _, last = self.launch(MCP + [ENABLE], preview(change), approval())
            self.assertTrue(last["isError"])
        self.assertFalse(self.writes)

    def test_schema_allows_ranges_only_where_supported(self):
        for change, count in ((EXTERNAL, 1), (PROTOCOL, 2), (RENAME, 2)):
            variants = [set(case["required"]) for case in RULE_PREVIEW["inputSchema"]["oneOf"]
                        if case["properties"]["kind"]["const"] == change["kind"]]
            self.assertEqual(len(variants), count)
            self.assertIn(set(change), variants)
            if count == 2:
                self.assertIn(set(change) | {"external_port_end"}, variants)

    def test_unrelated_port_change_uncertain(self):
        self.after[F] = dict(self.data[F], rules=[dict(FORWARD, protocol="TCP", active=False)])
        _, result, retry = self.launch(MCP + [ENABLE], preview(PROTOCOL), approval(), approval())
        self.assertEqual(json.loads(result["content"][0]["text"])["status"], "write_outcome_uncertain")
        self.assertTrue(retry["isError"])
        self.assertEqual(len(self.writes), 1)

    def test_approval_retains_no_existing_labels_or_device_identifiers(self):
        session = ChangeSession()
        snapshot = dict(DATA, triggers={"rules": []}, forwarded=dict(
            DATA["forwarded"], rules=[dict(FORWARD, serviceType="private-label")]))
        result = session.evaluate(None, PROTOCOL, "2.1.5", snapshot)
        self.assertIn("preview_id", result)
        self.assertNotIn("private-label", repr(session.pending))
        self.assertNotIn(MAC, repr(session.pending))
