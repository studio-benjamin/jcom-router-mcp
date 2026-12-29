import json

from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, F, FORWARD, IP, call, preview, approval
from test_forward_targets import GROUP, DELETE, CHANGE, NEW, DEVICE, RESERVED, R, DEVICES
from test_port_trigger import ROW, UPNP, PATH

CREATE = dict(kind="add_static_forward", lan_ipv4=IP, protocol="UDP", external_port=50000,
              internal_port=50000, external_port_end=50010)
RESIZE = dict(DELETE, kind="resize_forward", new_range_start=50100, new_range_end=50120)
OPT = "--enable-experimental-creation"
BODY = {k: v for k, v in GROUP.items() if k != "id"}


class Tests(MockRouterCase):
    def create(self, **overrides):
        return self.launch(MCP + [OPT], call("apply_router_creation",
                           dict(CREATE, rule_label="example", confirm=True) | overrides))[0]

    def test_ambiguous_binding_blocks_all_creation_stages(self):
        device, = self.data[DEVICES]
        reservation, = self.data[R]["rules"]
        for path, value in (
                (DEVICES, [device, dict(DEVICE, id=device["id"], connected=False)]),
                (DEVICES, [device, dict(DEVICE, macAddress=device["macAddress"], connected=False)]),
                (DEVICES, [device, dict(DEVICE, ipAddress=IP, connected=False)]),
                (DEVICES, [dict(device, errorCode=1)]),
                (R, dict(self.data[R], rules=[reservation, dict(RESERVED, deviceId=device["id"])])),
                (R, dict(self.data[R], rules=[{k: v for k, v in reservation.items() if k != "deviceId"}])),
                (R, dict(self.data[R], rules=[dict(reservation, failure=True)]))):
            with self.subTest(path=path):
                old, self.data[path] = self.data[path], value
                for tool in ("preview_router_change", "prepare_router_change"):
                    reply, = self.launch(MCP, call(tool, CREATE))
                    self.assertEqual(json.loads(reply["content"][0]["text"])["status"], "review")
                result = json.loads(self.create()["content"][0]["text"])
                self.assertFalse(result["write_attempted"])
                self.assertNotIn(device["macAddress"], str(result))
                self.data[path] = old
        self.assertFalse(self.writes)

    def test_cli_ambiguous_reservation(self):
        self.data[R]["rules"].append(dict(RESERVED, deviceId=self.data[DEVICES][0]["id"]))
        args = ["apply", CREATE["kind"], *ROUTER, "--target", IP, "--external-port", "50000",
                "--internal-port", "50000", "--protocol", "UDP", "--rule-label", "example", OPT, "--confirm"]
        _, result = self.launch(args)
        self.assertEqual(result["status"], "review")
        self.assertFalse(self.writes)

    def test_duplicate_rule_id_before_and_after_creation(self):
        other = dict(FORWARD, externalPort=51000)
        self.data[F]["rules"] = [other, dict(other, externalPort=51001)]
        self.assertIn("review", str(self.create()))
        self.assertFalse(self.writes)
        self.data[F]["rules"] = [other]
        self.after[F] = dict(self.data[F], rules=[other, GROUP])
        self.assertIn("write_outcome_uncertain", str(self.create()))
        self.assertEqual(len(self.writes), 1)

    def test_failed_rule_in_readback_is_not_success(self):
        self.after[F] = dict(self.data[F], rules=[dict(GROUP, success=False)])
        self.assertIn("write_outcome_uncertain", str(self.create()))
        self.assertEqual(len(self.writes), 1)

    def test_mcp_add_once(self):
        self.after[F] = dict(self.data[F], rules=[GROUP])
        result = json.loads(self.create()["content"][0]["text"])
        self.assertEqual(result["status"], "applied_readback_verified")
        self.assertEqual(result["after_proposed"]["port_count"], 11)
        self.assertEqual(self.writes, [("POST", F, BODY)])

    def test_cli_dry_run(self):
        args = ["apply", CREATE["kind"], *ROUTER, "--target", IP, "--external-port", "50000",
                "--internal-port", "50000", "--external-port-end", "50010", "--protocol", "UDP"]
        draft = self.launch(args)[1]
        self.assertEqual(draft["request_body_preview"]["localPort"], GROUP["localPort"])
        self.assertFalse(self.writes)

    def test_reject_conflicts_inside_and_at_end(self):
        for path, value in [(UPNP, [dict(externalPort=50005, protocol="UDP")]),
                            (F, dict(self.data[F], rules=[dict(FORWARD, externalPort=50010)])),
                            (PATH, dict(rules=[dict(ROW, forwarded=dict(ROW["forwarded"], startRange=50009))]))]:
            old, self.data[path] = self.data[path], value
            self.assertEqual(json.loads(self.create()["content"][0]["text"])["status"], "review")
            self.data[path] = old
        self.assertFalse(self.writes)

    def test_reject_invalid_and_duplicate(self):
        for overrides in (dict(internal_port=50001), dict(external_port_end=49999),
                          dict(external_port_end=True), dict(external_port_end=65536), dict(confirm=False)):
            self.assertTrue(self.create(**overrides)["isError"])
        self.data[F]["rules"] = [GROUP]
        self.assertIn("already_configured", str(self.create()))
        self.assertFalse(self.writes)

    def test_resize_cli(self):
        self.data[F]["rules"] = [GROUP]
        new = dict(start=50100, end=50120)
        updated = dict(GROUP, localPort=new, externalPort=new)
        self.after[F] = dict(self.data[F], rules=[updated])
        args = ["apply-rule", "resize_forward", *ROUTER, "--target", IP, "--protocol", "UDP",
                "--external-port", "50000", "--external-port-end", "50010",
                "--new-range-start", "50100", "--new-range-end", "50120"]
        plan = self.launch(args)[1]
        self.assertEqual(plan["after_proposed"]["port_count"], 21)
        self.assertFalse(self.writes)
        self.assertEqual(self.launch(args + [ENABLE, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("PUT", F + "/4", updated)])

    def test_retarget_range(self):
        self.data[F]["rules"] = [GROUP]
        self.data[R]["rules"].append(RESERVED)
        self.data[DEVICES] = [*self.data[DEVICES], DEVICE]
        updated = dict(GROUP, ipAddress=NEW)
        self.verify(dict(CHANGE, external_port_end=50010), "PUT", F + "/4", updated,
                    F, dict(self.data[F], rules=[updated]))

    def test_stale_collision(self):
        self.data[F]["rules"] = [GROUP]
        self.stale[UPNP] = [dict(externalPort=50119, protocol="UDP")]
        self.assertTrue(self.apply(RESIZE)["isError"])
        self.assertFalse(self.writes)

    def test_partial_readback_no_resend(self):
        self.data[F]["rules"] = [GROUP]
        self.after[F] = dict(self.data[F], rules=[dict(GROUP, localPort=dict(start=50100, end=50120))])
        _, result, retry = self.launch(MCP + [ENABLE], preview(RESIZE), approval(), approval())
        self.assertIn("write_outcome_uncertain", str(result))
        self.assertTrue(retry["isError"])
        self.assertEqual(len(self.writes), 1)

    def test_reduce_to_single(self):
        self.data[F]["rules"] = [GROUP]
        single = dict(start=50002, end=50002)
        updated = dict(GROUP, localPort=single, externalPort=single)
        self.verify(dict(RESIZE, new_range_start=50002, new_range_end=50002),
                    "PUT", F + "/4", updated, F, dict(self.data[F], rules=[updated]))

    def test_expand_single(self):
        self.data[F]["rules"] = [dict(FORWARD, localPort=FORWARD["externalPort"])]
        self.verify(dict(RESIZE, external_port_end=50000, new_range_start=50000, new_range_end=50010),
                    "PUT", F + "/4", GROUP, F, dict(self.data[F], rules=[GROUP]))

    def test_reject_translation_and_invalid_intervals(self):
        self.data[F]["rules"] = [FORWARD]
        first, _ = self.launch(MCP + [ENABLE], preview(dict(RESIZE, external_port_end=50000)), approval())
        self.assertTrue(first["isError"])
        self.data[F]["rules"] = [GROUP]
        for changes in (dict(new_range_end=50099), dict(new_range_start=True), dict(new_range_end=65536)):
            first, _ = self.launch(MCP + [ENABLE], preview(dict(RESIZE, **changes)), approval())
            self.assertTrue(first["isError"])
        self.assertFalse(self.writes)
