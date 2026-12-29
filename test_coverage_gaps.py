import json

from inventory import FRONTEND, UNVERIFIED, coverage
from test_existing_change import MockRouterCase, call


class Tests(MockRouterCase):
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
            self.assertEqual(data["counts"].get("unverified", 0), len(rows))
            self.assertFalse(data["changes_applied"])
        self.assertFalse(self.calls or self.writes)

    def test_invalid_combinations(self):
        for args in ({"unverified_only": 1}, {"unverified_only": "yes"}, {"unverified_only": None},
                     {"unverified_only": True, "screen": "all"}, {"unverified_only": True, "path": "/"}):
            reply, = self.launch(["mcp"], call("get_router_coverage", args))
            self.assertTrue(reply["isError"])
        self.assertNotEqual(self.launch(["coverage", "--screen", "all", "--unverified-only"])[0], 0)
        self.assertFalse(self.calls or self.writes)
