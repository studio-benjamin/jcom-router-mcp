import json

from anonymous_sharing import ACTIONS
from existing_change import ChangeSession
from inventory import coverage
from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, approval, call

FLAG = "--enable-device-action"
FOLDERS = ["private-label"]
FORMS = {
    "ftp": dict(port=21, ftps=True, networkFolder=FOLDERS),
    "samba": dict(connectionName="private-label", networkFolder=FOLDERS),
    "webdav": dict(url="private-label", port=443, https=True, networkFolder=FOLDERS),
    "torrent": dict(url="private-label", port=8080, usb=dict(id=1, name="private-label")),
    "timemachine": dict(limitsize=100, networkFolder=FOLDERS),
}
KIND = "enable_anonymous_ftp"
PATH = "/mediashare/ftp2"


def form(service, active):
    return dict(FORMS[service], active=active, account={"name": "Anonymous", "password": ""})


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        self.data["/gateway/about"]["serialNo"] = "private-label"
        self.data[PATH] = form("ftp", False)
        self.after[PATH] = form("ftp", True)

    def perform(self, kind=KIND, **extra):
        return self.launch(MCP + [ENABLE, FLAG, kind], call("preview_router_setting", dict(kind=kind, **extra)),
                           approval(), approval())

    def test_all_forms(self):
        self.assertEqual(len(ACTIONS), 10)
        for service in FORMS:
            for verb in ("enable", "disable"):
                kind = verb + "_anonymous_" + service
                path = "/mediashare/" + service + "2"
                with self.subTest(kind=kind):
                    self.calls.clear()
                    self.writes.clear()
                    self.data[path] = form(service, verb == "disable")
                    self.after[path] = form(service, verb == "enable")
                    first, second, replay = self.perform(kind)
                    preview = json.loads(first["content"][0]["text"])
                    self.assertEqual(preview["expires_in_seconds"], 30)
                    self.assertTrue(preview["before"]["anonymous"])
                    result = json.loads(second["content"][0]["text"])
                    self.assertEqual(result["status"], "applied_readback_verified")
                    self.assertFalse(result["write_verified_on_device"])
                    self.assertTrue(replay["isError"])
                    self.assertEqual(self.writes, [("PUT", path, self.after[path])])
                    self.assertEqual(self.calls.count(("GET", path)), 3)
                    self.check_cli(dict(kind=kind), device_action=True)

    def test_cli(self):
        args = ["apply-setting", KIND, *ROUTER]
        for flags in ([], [ENABLE, FLAG, KIND], [FLAG, KIND, "--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        for flags in ([], [FLAG, "disable_anonymous_ftp"], [FLAG, KIND, "--http"]):
            self.assertNotEqual(self.launch(args + [ENABLE, "--confirm"] + flags)[0], 0)
        self.assertFalse(self.writes)
        self.assertEqual(self.launch(args + [ENABLE, FLAG, KIND, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("PUT", PATH, self.after[PATH])])

    def test_reject_unsafe_forms(self):
        for fields in (dict(account=dict(name="private-label", password="")),
                       dict(account=dict(name="Anonymous", password="private-label")),
                       dict(account=dict(name="Anonymous")), dict(port=True), dict(ftps=0),
                       dict(networkFolder=[]), dict(active=True), dict(other="private-label")):
            self.data[PATH] = dict(form("ftp", False), **fields)
            self.assertTrue(self.perform()[0]["isError"])
        self.data[PATH] = form("ftp", False)
        self.assertTrue(self.perform(port=123)[0]["isError"])
        self.calls.clear()
        self.stale[PATH] = dict(self.data[PATH], networkFolder=["different"])
        self.assertTrue(self.perform()[1]["isError"])
        self.assertFalse(self.writes)

    def test_timeout_and_drift(self):
        for self.fail_write, after in ((True, form("ftp", True)), (False, None),
                                      (False, dict(form("ftp", True), port=22))):
            self.writes.clear()
            self.after[PATH] = after
            result = json.loads(self.perform()[1]["content"][0]["text"])
            self.assertEqual(result["status"], "write_outcome_uncertain")
            self.assertEqual(len(self.writes), 1)

    def test_private_ticket_and_catalog(self):
        session = ChangeSession(device_action=KIND)
        result = session.evaluate(lambda path, **kw: self.data[path], {"kind": KIND}, "2.1.5",
                                  about=self.data["/gateway/about"], username="private-label")
        self.assertNotIn("private-label", repr((session.pending, result)))
        ops = {row["name"]: row["status"] for row in coverage("mediashare")["operations"]}
        for service in FORMS:
            self.assertEqual(ops[service + "_update"], "experimental_change")
