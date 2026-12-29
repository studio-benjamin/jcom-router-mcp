import json

from inventory import FRONTEND, UNVERIFIED, coverage
from test_existing_change import MockRouterCase, call


class Tests(MockRouterCase):
    def test_screen_read_directory_offline(self):
        from jcom_router import READABLE_SCREENS, SCREEN_TOOL
        code, result = self.launch(["coverage", "--reads"])
        reply, = self.launch(["mcp"], call("get_router_coverage", {"reads": True, "screen": "all"}))
        self.assertEqual(code, 0)
        self.assertEqual(result, json.loads(reply["content"][0]["text"]))
        self.assertFalse(result["router_contacted"] or result["changes_applied"])
        self.assertEqual(result["count"], len(READABLE_SCREENS))
        self.assertEqual([row["screen"] for row in result["entries"]], list(READABLE_SCREENS))
        for entry in result["entries"]:
            page = entry["screen"]
            self.assertNotIn("input_schema", entry)
            code, detail = self.launch(["coverage", "--reads", "--screen", page])
            reply, = self.launch(["mcp"], call("get_router_coverage", {"reads": True, "screen": page}))
            self.assertEqual(code, 0)
            self.assertEqual(detail, json.loads(reply["content"][0]["text"]))
            row, = detail["entries"]
            schema = row.pop("input_schema")
            self.assertEqual(row, entry)
            self.assertEqual(schema["properties"]["screen"], {"const": page})
            self.assertEqual(set(schema["properties"]), {"screen", *entry["cli_options"]})
            expected = [branch for branch in SCREEN_TOOL["inputSchema"]["oneOf"]
                        if page in branch["properties"]["screen"].get("enum", [branch["properties"]["screen"].get("const")])]
            self.assertEqual(len(schema["oneOf"]), len(expected))
            self.assertTrue(expected)
        self.assertFalse(self.calls or self.writes)

    def test_read_options_and_constraints(self):
        from jcom_router import router_coverage
        def detail(page):
            return router_coverage(reads=True, screen=page)["entries"][0]
        self.assertEqual(detail("DMZ")["cli_options"]["lan_ipv4"], "--target")
        self.assertEqual(set(detail("REPORTS")["cli_options"]), {"report_type", "period"})
        self.assertFalse(detail("CABLEMODEM")["cli_options"])
        guest = detail("GUESTWIRELESS")["input_schema"]
        ssid, = [b for b in guest["oneOf"] if "ssid_index" in b.get("required", [])]
        self.assertEqual(ssid["properties"]["ssid_index"]["minimum"], 1)
        self.assertEqual(ssid["properties"]["interface_id"]["enum"], [0, 1])
        self.assertNotIn("wps_readiness", guest["properties"])

    def test_invalid_read_filters(self):
        for extra in (dict(changes=True), dict(kind="reserve_ip"), dict(section="wifi"),
                      dict(unverified_only=True), dict(screen=[]), dict(reads=1)):
            reply, = self.launch(["mcp"], call("get_router_coverage", {"reads": True, **extra}))
            self.assertTrue(reply["isError"])
        self.assertEqual(self.launch(["coverage", "--reads", "--changes"])[0], 1)
        self.assertFalse(self.calls or self.writes)

    def test_all_ui_evidence_offline(self):
        code, data = self.launch(["coverage"])
        reply, = self.launch(["mcp"], call("get_router_coverage", {}))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(reply["content"][0]["text"]), data)
        counts = [row["mapped_ui_call_sites"] for row in data["operations"]]
        self.assertEqual((sum(bool(n) for n in counts), counts.count(0), counts.count(None)), (147, 5, 126))
        self.assertFalse(self.calls)

    def test_dispatch_summary_offline_and_unfiltered_only(self):
        _, cli = self.launch(["coverage"])
        reply, = self.launch(["mcp"], call("get_router_coverage", {}))
        self.assertEqual(cli, json.loads(reply["content"][0]["text"]))
        summary = cli["dispatch_summary"]
        self.assertEqual(summary["total_sites"], 26)
        self.assertEqual(summary["api_sites"], {"gateway": {"logout": 4}})
        self.assertEqual(sum(summary["state_commit_sites"].values()), 22)
        self.assertNotIn("dispatch_summary", coverage("gateway"))
        self.assertNotIn("dispatch_summary", coverage(unverified_only=True))
        self.assertFalse(self.calls)

    def test_pending_evidence_by_scope(self):
        expected = dict(call_site=2, mapped_only=2, store_only=58, wrapper_only=2)
        self.assertEqual(coverage(unverified_only=True)["evidence_counts"], expected)
        self.assertEqual(coverage(screen="all", unverified_only=True)["evidence_counts"], expected)
        self.assertEqual(coverage(screen="ADVANCED_SETTING", unverified_only=True)["evidence_counts"],
                         dict(call_site=0, mapped_only=1, store_only=0, wrapper_only=0))
        operations = coverage()["operations"]
        self.assertEqual([(r["section"], r["name"], r["direct_dispatch_sites"])
                          for r in operations if r["direct_dispatch_sites"]], [("gateway", "logout", 4)])

    def test_exact_reason_index(self):
        all_rows = coverage()["operations"]
        pending = [row for row in all_rows if row["status"] == "unverified"]
        self.assertEqual(coverage(unverified_only=True)["operations"], pending)
        self.assertEqual({(r["section"], r["name"]) for r in pending},
                         {(section, name) for section, entries in UNVERIFIED.items() for name in entries})
        for row in all_rows:
            self.assertEqual("reason" in row, row["status"] == "unverified")
            if "reason" in row:
                self.assertTrue(row["reason"].strip())
                self.assertIn(row["name"], FRONTEND[row["section"]][row["method"]])

    def test_evidence_filters_partition_pending_definitions_offline(self):
        seen = []
        for level, count in (("call_site", 2), ("mapped_only", 2), ("store_only", 58), ("wrapper_only", 2)):
            code, report = self.launch(["coverage", "--screen", "all", "--unverified-only", "--evidence", level])
            args = dict(screen="all", unverified_only=True, evidence=level)
            reply, = self.launch(["mcp"], call("get_router_coverage", args))
            self.assertEqual(code, 0)
            self.assertEqual(report, json.loads(reply["content"][0]["text"]))
            self.assertEqual(report["counts"], {"unverified": count})
            self.assertEqual(report["evidence_counts"][level], count)
            seen.extend(report["operations"])
        self.assertCountEqual(seen, coverage(screen="all", unverified_only=True)["operations"])
        self.assertFalse(self.calls)

    def test_account_forms_offline_cli_mcp(self):
        _, cli = self.launch(["coverage", "--screen", "CHANGE_PASSWORD", "--unverified-only"])
        reply, = self.launch(["mcp"], call("get_router_coverage",
                                           dict(screen="CHANGE_PASSWORD", unverified_only=True)))
        self.assertEqual(cli, json.loads(reply["content"][0]["text"]))
        forms = {row["name"]: row["frontend_form"] for row in cli["operations"]}
        self.assertEqual(forms["user_validate"]["fields"], ["type", "userName", "password"])
        self.assertEqual(forms["change_password"]["when_username_changes"], ["oldUserName"])
        self.assertEqual(cli["counts"], {"unverified": 2})
        self.assertEqual({row["name"] for row in coverage()["operations"] if "frontend_form" in row}, set(forms))
        self.assertFalse(self.calls)

    def test_evidence_section_empty_and_invalid_combinations(self):
        rows = coverage("gateway", unverified_only=True, evidence="call_site")["operations"]
        self.assertEqual({row["name"] for row in rows}, {"user_validate", "change_password"})
        empty = coverage(screen="GUESTWIRELESS", unverified_only=True, evidence="call_site")
        self.assertFalse(empty["operations"])
        self.assertTrue(empty["screens"]["GUESTWIRELESS"]["remaining"])
        for args in (dict(evidence="call_site"), dict(evidence="bad", unverified_only=True),
                     dict(evidence=[], unverified_only=True), dict(evidence="store_only", changes=True),
                     dict(evidence="call_site", reads=True)):
            reply, = self.launch(["mcp"], call("get_router_coverage", args))
            self.assertTrue(reply["isError"])
        self.assertFalse(self.calls)

    def test_offline_cli_mcp_parity(self):
        for section in (None, *FRONTEND):
            args = {"unverified_only": True}
            cli = ["coverage", "--unverified-only"]
            if section:
                cli.extend(["--section", section])
                args["section"] = section
            code, data = self.launch(cli)
            reply, = self.launch(["mcp"], call("get_router_coverage", args))
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(reply["content"][0]["text"]), data)
            rows = [row for row in coverage(section)["operations"] if row["status"] == "unverified"]
            self.assertEqual(data["operations"], rows)
            self.assertEqual(sum(data["evidence_counts"].values()), len(rows))
            self.assertEqual(data["counts"].get("unverified", 0), len(rows))
            self.assertFalse(data["changes_applied"])
        self.assertFalse(self.calls or self.writes)

    def test_invalid_combinations(self):
        for args in ({"unverified_only": 1}, {"unverified_only": "yes"}, {"unverified_only": None},
                     {"unverified_only": True, "screen": "all", "section": "wifi"}, {"unverified_only": True, "path": "/"}):
            reply, = self.launch(["mcp"], call("get_router_coverage", args))
            self.assertTrue(reply["isError"])
        self.assertNotEqual(self.launch(["coverage", "--screen", "all", "--unverified-only", "--changes"])[0], 0)

    def test_screen_gaps_cover_every_pending_api_once(self):
        from inventory import SCREENS
        report = coverage(screen="all", unverified_only=True)
        rows = report["operations"]
        pending = coverage(unverified_only=True)["operations"]
        self.assertEqual([{k: v for k, v in row.items() if k != "candidate_screens"} for row in rows], pending)
        self.assertEqual(report["counts"], {"unverified": len(pending)})
        self.assertEqual(set(report["screens"]), set(SCREENS))
        self.assertEqual(report["without_screen"], sum(not row["candidate_screens"] for row in rows))
        for page, details in SCREENS.items():
            self.assertCountEqual([row["name"] for row in rows if page in row["candidate_screens"]],
                                  details.get("candidate_apis", []))
        by_name = {row["name"]: row for row in rows}
        self.assertEqual(by_name["ssid_accesscontrol_patch"]["candidate_screens"],
                         ["PRIMARYWIRELESS", "GUESTWIRELESS"])
        self.assertIsNone(by_name["ssid_accesscontrol_patch"]["mapped_ui_call_sites"])
        self.assertEqual(by_name["change_password"]["mapped_ui_call_sites"], 1)
        self.assertFalse(by_name["printer_remove"]["candidate_screens"])

    def test_offline_navigation(self):
        code, cli = self.launch(["coverage", "--screen", "all"])
        reply, = self.launch(["mcp"], call("get_router_coverage", {"screen": "all"}))
        self.assertEqual(code, 0)
        self.assertEqual(cli, json.loads(reply["content"][0]["text"]))
        self.assertFalse(self.calls or self.writes)
        for menu, count in (("A", 43), ("B", 35)):
            row = cli["navigation"][menu]
            self.assertEqual(row["route_count"], count)
            self.assertEqual(row["menu_screens"] + len(row["parent_redirects"]) + len(row["outside_menu"]), count)
            self.assertEqual(row["outside_menu"], {"LOGIN": "login", "NOT_FOUND": "HOMEPAGE"})
            self.assertIsNone(row["parent_redirects"]["SECURITY"]["child_screen"])
            self.assertEqual(row["parent_redirects"]["LAN"]["child_screen"], "LANSETTING")
        self.assertNotIn("navigation", coverage(screen="LANSETTING"))

    def test_menu_conditions_by_role_and_mode(self):
        for gaps in (False, True):
            args = ["coverage", "--screen", "all"] + (["--unverified-only"] if gaps else [])
            code, report = self.launch(args)
            reply, = self.launch(["mcp"], call("get_router_coverage", dict(screen="all", unverified_only=gaps)))
            self.assertEqual(code, 0)
            self.assertEqual(report, json.loads(reply["content"][0]["text"]))
            pages = report["screens"]
            self.assertEqual(len(pages), 35)
            for page in pages.values():
                self.assertEqual(page["menus"], [key for key, entry in page["menu_conditions"].items()
                                                 if "ADMIN" in entry["roles"]])
            forward = pages["PORT_FORWARDING"]["menu_conditions"]
            self.assertEqual(forward["A"]["parent"]["name"], "SERVICE")
            self.assertEqual(forward["B"]["parent"]["name"], "ADVANCED")
            self.assertEqual(forward["B"]["wan_type"], "IPV4")
            self.assertNotIn("wan_type", forward["A"])
            self.assertNotIn("parent", pages["HOMEPAGE"]["menu_conditions"]["B"])
            self.assertEqual(pages["RESERVED_IP"]["menu_conditions"]["B"]["parent"]["wan_type"], "IPV4")
            guest = pages["GUESTWIRELESS"]["menu_conditions"]
            self.assertEqual(guest["A"]["modes"], ["ROUTER", "BRIDGE"])
            self.assertEqual(guest["B"]["modes"], ["ROUTER"])
            self.assertEqual(pages["HOMEPAGE"]["menu_conditions"]["A"]["modes"], [])
            self.assertEqual(pages["FIRMWARE_UPDATE"]["menu_conditions"]["B"]["roles"], ["DEVELOPER"])
        self.assertFalse(self.calls or self.writes)

    def test_screen_gaps_cli_mcp(self):
        for page in ("all", "PORT_FORWARDING", "CHANGE_PASSWORD", "MANAGED_SITES", "FIRMWARE_UPDATE"):
            code, report = self.launch(["coverage", "--screen", page, "--unverified-only"])
            reply, = self.launch(["mcp"], call("get_router_coverage", dict(screen=page, unverified_only=True)))
            self.assertEqual(code, 0)
            self.assertEqual(report, json.loads(reply["content"][0]["text"]))
            self.assertFalse(report["changes_applied"])
            if page != "all":
                self.assertEqual(list(report["screens"]), [page])
                self.assertTrue(report["screens"][page]["remaining"])
                self.assertTrue(all(row["candidate_screens"] == [page] for row in report["operations"]))
            if page == "PORT_FORWARDING":
                self.assertEqual([r["name"] for r in report["operations"]], ["portforwarding_active"])
            if page == "FIRMWARE_UPDATE":
                self.assertEqual(report["operations"], [])
                self.assertIn("サーバー", report["screens"][page]["remaining"])
        self.assertFalse(self.calls or self.writes)
        self.assertFalse(self.calls or self.writes)

    def test_change_directory_parity_and_completeness(self):
        from jcom_router import READS, METHODS, KINDS, WRITE, REMOVE, SCREENS, device_actions
        code, data = self.launch(["coverage", "--changes"])
        reply, = self.launch(["mcp"], call("get_router_coverage", {"changes": True}))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(reply["content"][0]["text"]), data)
        rows = [r for group in data["groups"] for r in group["entries"]]
        keys = [r.get("kind", r.get("mcp_apply")) for r in rows]
        self.assertCountEqual(keys, [*READS, *METHODS, *KINDS, WRITE["name"], REMOVE["name"]])
        self.assertEqual(data["count"], len(set(keys)))
        self.assertEqual(data["without_screen"], sum(not r["screens"] for r in rows))
        self.assertEqual({r["device_action"] for r in rows if "device_action" in r}, set(device_actions.ACTIONS))
        for page, details in SCREENS.items():
            expected = set()
            for key, value in details.items():
                if key.startswith("experimental_") and key != "experimental_reads":
                    expected.update([value] if isinstance(value, str) else value)
            self.assertEqual({k for k, r in zip(keys, rows) if page in r["screens"]}, expected)
        self.assertFalse(self.calls or self.writes or data["changes_applied"])

    def test_filtered_change_directory(self):
        for screen in ("UPNP", "RESERVED_IP", "CABLEMODEM"):
            code, data = self.launch(["coverage", "--changes", "--screen", screen])
            reply, = self.launch(["mcp"], call("get_router_coverage", {"changes": True, "screen": screen}))
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(reply["content"][0]["text"]), data)
            self.assertEqual(data["without_screen"], 0)
            if screen == "UPNP":
                group = data["groups"][-1]
                self.assertEqual((group["cli_preview"], group["cli_apply"]), ("preview-upnp", "apply-upnp"))
                self.assertEqual({r["cli_operation"] for r in group["entries"]}, {"add", "remove"})
                self.assertEqual(group["mcp_preview"], "preview_upnp_change")
                self.assertEqual(group["opt_in"], "--enable-temporary-forwarding")
                self.assertEqual({r["mcp_apply"] for r in group["entries"]},
                                 {"apply_temporary_port_forward", "remove_own_port_forward"})
            elif screen == "RESERVED_IP":
                self.assertEqual({g["cli_preview"] for g in data["groups"]}, {"preview-rule", "prepare"})
            else:
                self.assertEqual(data["count"], 0)
        self.assertFalse(self.calls or self.writes)

    def test_all_change_preview_inputs(self):
        from jcom_router import router_coverage
        for group in router_coverage(changes=True)["groups"]:
            for row in group["entries"]:
                self.assertNotIn("preview_input_schema", row)
                kind = row.get("kind", row.get("mcp_apply"))
                result = router_coverage(changes=True, kind=kind)
                self.assertEqual(result["count"], 1)
                schema = result["groups"][0]["entries"][0]["preview_input_schema"]
                key = "operation" if "cli_operation" in row else "kind"
                self.assertEqual(schema["properties"][key], {"const": row.get("cli_operation", kind)})
                self.assertTrue(schema["oneOf"], kind)
                for branch in schema["oneOf"]:
                    fields = set(schema["required"]) | set(branch.get("required", []))
                    fields.update(branch.get("propertyNames", {}).get("enum", []))
                    self.assertLessEqual(fields, set(schema["properties"]), kind)

    def test_change_inputs_offline(self):
        for kind in ("set_dhcpv6_pool", "add_static_forward", "remove_own_port_forward"):
            code, data = self.launch(["coverage", "--changes", "--kind", kind])
            reply, = self.launch(["mcp"], call("get_router_coverage", {"changes": True, "kind": kind}))
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(reply["content"][0]["text"]), data)
            schema = data["groups"][0]["entries"][0]["preview_input_schema"]
            if kind == "set_dhcpv6_pool":
                self.assertEqual(set(schema["properties"]), {"kind", "start_byte", "end_byte"})
                self.assertEqual(schema["oneOf"][0]["minProperties"], 2)
            elif kind == "add_static_forward":
                self.assertEqual(len(schema["oneOf"]), 2)
                self.assertNotIn("reserved_ipv4", schema["properties"])
                self.assertIn("external_port_end", schema["properties"])
            else:
                self.assertEqual(set(schema["properties"]), {"operation", "port", "protocol"})
        self.assertFalse(self.calls or self.writes)

    def test_change_directory_rejects_invalid_filters(self):
        for args in ({"kind": "reserve_ip"}, {"changes": True, "kind": "unknown"},
                     {"changes": True, "kind": []}, {"changes": True, "kind": ""},
                     {"changes": True, "kind": "add_static_forward", "screen": "RESERVED_IP"}):
            reply, = self.launch(["mcp"], call("get_router_coverage", args))
            self.assertTrue(reply["isError"])
        self.assertEqual(self.launch(["coverage", "--kind", "reserve_ip"])[0], 1)
        for args in ({"changes": 1}, {"changes": "true"}, {"changes": True, "screen": []},
                     {"changes": True, "section": "wifi"}, {"changes": True, "unverified_only": True}):
            reply, = self.launch(["mcp"], call("get_router_coverage", args))
            self.assertTrue(reply["isError"])
        self.assertEqual(self.launch(["coverage", "--changes", "--unverified-only"])[0], 1)
        self.assertFalse(self.calls or self.writes)
