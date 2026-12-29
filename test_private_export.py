import io
import os
import json
from email.message import Message
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import private_export as export
from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, approval, call
from test_system_settings import FILTER, LOG

FLAG = "--enable-device-action"
GENERATE = "/security/parentalControl/generate"
SAVE = "/security/parentalControl/save"
SCOPE = {"report_type": "services", "period": "last_week"}


class Tests(MockRouterCase):
    def setUp(self):
        super().setUp()
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        home = patch.object(Path, "home", return_value=self.home)
        home.start()
        self.addCleanup(home.stop)
        self.data["/gateway/about"]["serialNo"] = "private-label"
        self.data[LOG] = dict(FILTER, log=[{"msg": "private-label"}])
        self.path = "/files/private-label.bin"
        self.reply = {"path": self.path}
        self.downloads = []
        self.content = b"private-label"
        self.mime = "application/octet-stream"
        self.status = 200
        self.length = len(self.content)
        self.report = {"report": [{"status": 1, "device": "private-label"}]}
        self.fail_stage = None

    def transport(self, req, timeout):
        if "/api/v1/" not in req.full_url:
            self.assertEqual(req.get_method(), "GET")
            self.assertEqual(req.full_url, "https://" + ROUTER[1] + self.path)
            self.assertEqual(req.get_header("Access-token"), None if self.writes[-1][1] == SAVE else "fake-token")
            self.downloads.append(req.full_url)
            if self.content is None:
                raise TimeoutError
            reply = io.BytesIO(self.content)
            reply.headers = Message()
            reply.headers["Content-Type"] = self.mime
            reply.headers["Content-Length"] = str(self.length)
            reply.status = self.status
            return reply
        for stage in (GENERATE, SAVE):
            if req.full_url.endswith(stage):
                self.assertEqual(req.get_header("Access-token"), "fake-token")
                self.writes.append((req.get_method(), stage, None if req.data is None else json.loads(req.data)))
                if stage == self.fail_stage:
                    raise TimeoutError
                return io.BytesIO(json.dumps(self.report if stage == GENERATE else self.reply).encode())
        response = super().transport(req, timeout)
        if "/service/log?logName=" in req.full_url:
            response.status = 200
        if (any(req.full_url.endswith(path) for path in export.PATHS.values())
                or "/service/log/save?logName=" in req.full_url):
            return io.BytesIO(json.dumps(self.reply).encode())
        return response

    def run_export(self, kind=export.BACKUP, **extra):
        return self.launch(MCP + [ENABLE, FLAG, kind], call("preview_router_setting", dict(kind=kind, **extra)),
                           approval(), approval())

    def test_private_backup_cli(self):
        args = ["apply-setting", export.BACKUP, *ROUTER, FLAG, export.BACKUP]
        self.assertEqual(self.launch(args)[1]["status"], "preview_only")
        self.assertFalse(self.writes or self.downloads)
        code, result = self.launch(args + [ENABLE, "--confirm"])
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "private_file_saved")
        self.assertFalse(result["contents_verified"])
        self.assertEqual(self.writes, [("POST", "/gateway/backup", {})])
        self.assertEqual(len(self.downloads), 1)
        path = self.home / result["filename"]
        self.assertEqual(path.read_bytes(), self.content)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_private_backup(self):
        first, reply, replay = self.run_export()
        self.assertEqual(json.loads(first["content"][0]["text"])["expires_in_seconds"], 30)
        result = json.loads(reply["content"][0]["text"])
        self.assertEqual(result["status"], "private_file_saved")
        self.assertFalse(result["contents_verified"])
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("POST", "/gateway/backup", {})])
        self.assertEqual(len(self.downloads), 1)
        path = self.home / result["filename"]
        self.assertEqual(path.read_bytes(), self.content)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertTrue(path.name.startswith("jcom-backup-"))

    @patch.dict(os.environ, JCOM_UI_LOG_NAME="Test_Only")
    def test_named_log(self):
        path = LOG + "?logName=Test_Only"
        self.data[path] = self.data[LOG]
        args = ["apply-setting", export.NAMED_LOG, *ROUTER]
        code, dry = self.launch(args)
        self.assertEqual((code, dry["status"]), (0, "preview_only"))
        self.assertEqual(dry["before"]["scope"], "local_log_name")
        self.assertFalse(self.writes or self.downloads)
        self.assertTrue(self.run_export(export.NAMED_LOG, logName="override")[0]["isError"])
        self.assertFalse(self.writes)
        first, reply, replay = self.run_export(export.NAMED_LOG)
        self.assertTrue(replay["isError"])
        self.assertEqual(json.loads(reply["content"][0]["text"])["status"], "private_file_saved")
        self.assertNotIn("Test_Only", str([dry, first, reply]))
        self.assertNotIn("private-label", str([dry, first, reply]))
        self.assertEqual(self.writes, [("POST", LOG + "/save?logName=Test_Only", {})])
        self.assertEqual(len(self.downloads), 1)
        self.assertNotIn(("GET", LOG), self.calls)

    @patch.dict(os.environ, JCOM_UI_LOG_NAME="Test")
    def test_named_log_filter_drift_and_bad_shape(self):
        path = LOG + "?logName=Test"
        self.data[path] = FILTER
        self.assertTrue(self.run_export(export.NAMED_LOG)[0]["isError"])
        self.calls.clear()
        self.data[path] = self.data[LOG]
        self.stale[path] = dict(self.data[path], period=1)
        self.assertTrue(self.run_export(export.NAMED_LOG)[1]["isError"])
        self.assertFalse(self.writes or self.downloads)

    @patch.dict(os.environ, JCOM_UI_LOG_NAME="First")
    def test_named_log_rechecks_scope(self):
        for name in ("First", "Second"):
            self.data[LOG + "?logName=" + name] = self.data[LOG]
        original = self.transport

        def switch(req, timeout):
            response = original(req, timeout)
            if req.full_url.endswith("?logName=First"):
                os.environ["JCOM_UI_LOG_NAME"] = "Second"
            return response

        with patch.object(self, "transport", switch):
            self.assertTrue(self.run_export(export.NAMED_LOG)[1]["isError"])
        self.assertIn(("GET", LOG + "?logName=Second"), self.calls)
        self.assertFalse(self.writes or self.downloads)

    @patch.dict(os.environ, JCOM_UI_LOG_NAME="Test")
    def test_named_log_cli_timeout(self):
        self.data[LOG + "?logName=Test"] = self.data[LOG]
        self.fail_write = True
        code, result = self.launch(["apply-setting", export.NAMED_LOG, *ROUTER, ENABLE,
                                    FLAG, export.NAMED_LOG, "--confirm"])
        self.assertNotEqual(code, 0)
        self.assertEqual(result["status"], "write_outcome_uncertain")
        self.assertEqual(self.writes, [("POST", LOG + "/save?logName=Test", {})])
        self.assertFalse(self.downloads)

    def test_named_log_never_falls_back(self):
        args = ["apply-setting", export.NAMED_LOG, *ROUTER, ENABLE, FLAG, export.NAMED_LOG, "--confirm"]
        for value in ("", "../", "a&other", "1"):
            with patch.dict(os.environ, JCOM_UI_LOG_NAME=value):
                self.assertNotEqual(self.launch(args)[0], 0)
        self.assertFalse(self.calls or self.writes or self.downloads)

    def test_mcp_log(self):
        self.mime = "text/plain"
        _, reply, replay = self.run_export(export.LOG)
        result = json.loads(reply["content"][0]["text"])
        self.assertEqual(result["status"], "private_file_saved")
        self.assertTrue(result["filename"].startswith("jcom-log-"))
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("POST", "/service/log/save", {})])
        self.assertEqual(len(self.downloads), 1)

    def test_cli_log(self):
        args = ["apply-setting", export.LOG, *ROUTER]
        for flags in ([], [ENABLE, FLAG, export.LOG], [FLAG, export.LOG, "--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        for flags in ([], [FLAG, export.BACKUP], [FLAG, export.LOG, "--http"]):
            self.assertNotEqual(self.launch(args + [ENABLE, "--confirm"] + flags)[0], 0)
        self.assertFalse(self.writes or self.downloads)
        self.assertFalse(list(self.home.iterdir()))
        self.mime = "text/plain"
        code, result = self.launch(args + [ENABLE, FLAG, export.LOG, "--confirm"])
        self.assertEqual(code, 0)
        self.assertTrue(result["filename"].startswith("jcom-log-"))
        self.assertEqual(self.writes, [("POST", "/service/log/save", {})])
        self.assertEqual(len(self.downloads), 1)

    def test_reject_arguments_and_changed_filter(self):
        self.assertTrue(self.run_export(path=self.path)[0]["isError"])
        self.stale[LOG] = dict(FILTER, period=1)
        self.assertTrue(self.run_export(export.LOG)[1]["isError"])
        self.assertFalse(self.writes or self.downloads)

    def test_unsafe_paths(self):
        for value in (None, "//other/file.bin", "https://other/file.bin", "/../file.bin", "/api/v1/file.bin",
                      "/%2e/file.bin", "/file.bin?x", "/login.html", "/file.bin\n", "/a\\b.bin"):
            self.reply = {"path": value}
            result = json.loads(self.run_export()[1]["content"][0]["text"])
            self.assertFalse(result["file_saved"])
        self.assertFalse(self.downloads)
        self.assertFalse(list(self.home.iterdir()))

    def test_no_retry_on_failure(self):
        for self.status, self.mime, self.content in ((302, "text/plain", b"private-label"),
                                                     (200, "text/html", b"private-label"),
                                                     (200, "text/plain", b"short"),
                                                     (200, "text/plain", None)):
            self.downloads.clear()
            self.writes.clear()
            result = json.loads(self.run_export()[1]["content"][0]["text"])
            self.assertEqual(result["status"], "write_outcome_uncertain")
            self.assertEqual(len(self.downloads), 1)
            self.assertEqual(len(self.writes), 1)
        self.assertFalse(list(self.home.iterdir()))

    def test_lost_post_response(self):
        self.fail_write = True
        result = json.loads(self.run_export()[1]["content"][0]["text"])
        self.assertFalse(result["file_saved"])
        self.assertEqual(len(self.writes), 1)
        self.assertFalse(self.downloads)

    def test_size_limit(self):
        with patch.object(export, "LIMIT", 4):
            result = json.loads(self.run_export()[1]["content"][0]["text"])
        self.assertFalse(result["file_saved"])
        self.assertFalse(list(self.home.iterdir()))

    def test_report_mcp(self):
        self.path = "/files/private-label.csv"
        self.mime = "text/csv"
        self.reply = {"path": self.path}
        first, second, replay = self.run_export(export.REPORT, **SCOPE)
        preview = json.loads(first["content"][0]["text"])
        self.assertEqual(preview["before"], SCOPE)
        self.assertEqual(preview["expires_in_seconds"], 30)
        result = json.loads(second["content"][0]["text"])
        self.assertTrue(replay["isError"])
        self.assertEqual(result["summary"]["blocked"]["services"], 1)
        self.assertEqual(self.writes, [("POST", GENERATE, {"type": 2, "period": 2}), ("POST", SAVE, None)])
        self.assertEqual(len(self.downloads), 1)
        self.assertTrue(result["filename"].startswith("jcom-report-"))
        path = self.home / result["filename"]
        self.assertEqual(path.read_bytes(), self.content)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_report_cli_stops_before_save_on_wrong_type(self):
        args = ["apply-setting", export.REPORT, *ROUTER, "--report-type", "sites", "--period", "today",
                ENABLE, FLAG, export.REPORT, "--confirm"]
        code, result = self.launch(args)
        self.assertEqual((code, result["status"]), (1, "report_scope_unconfirmed"))
        self.assertEqual(result["summary"]["outside_requested_type"], 1)
        self.assertFalse(result["save_requested"] or result["file_saved"])
        self.assertEqual(self.writes, [("POST", GENERATE, {"type": 1, "period": 0})])
        self.assertFalse(self.downloads or list(self.home.iterdir()))

    def test_report_mcp_scope_failure_consumes_approval(self):
        for row in ({"status": 0}, {"status": 2}, {"status": True}, {"status": 99},
                    {"status": 1, "errorCode": 1}, None):
            self.writes.clear()
            self.report = {"report": [{"status": 1}, row]}
            _, second, replay = self.run_export(export.REPORT, **SCOPE)
            result = json.loads(second["content"][0]["text"])
            self.assertTrue(replay["isError"])
            self.assertEqual(result["status"], "report_scope_unconfirmed")
            self.assertFalse(result["save_requested"] or result["file_saved"])
            self.assertEqual(len(self.writes), 1)
        self.assertFalse(self.downloads or list(self.home.iterdir()))

    def test_report_error_markers_never_download(self):
        self.report = {"report": [], "errorCode": 1}
        self.run_export(export.REPORT, **SCOPE)
        self.assertEqual(len(self.writes), 1)
        self.writes.clear()
        self.report = {"report": [{"status": i} for i in range(3)]}
        self.reply["failure"] = True
        self.run_export(export.REPORT, report_type="all", period="today")
        self.assertEqual(len(self.writes), 2)
        self.assertFalse(self.downloads or list(self.home.iterdir()))

    def test_report_cli(self):
        self.report = {"report": [{"status": 0}]}
        args = ["apply-setting", export.REPORT, *ROUTER, "--report-type", "sites", "--period", "today"]
        for flags in ([], [ENABLE, FLAG, export.REPORT], [FLAG, export.REPORT, "--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        for flags in ([], [FLAG, export.LOG], [FLAG, export.REPORT, "--http"]):
            self.assertNotEqual(self.launch(args + [ENABLE, "--confirm"] + flags)[0], 0)
        self.assertFalse(self.writes or self.downloads)
        code, result = self.launch(args + [ENABLE, FLAG, export.REPORT, "--confirm"])
        self.assertEqual(code, 0)
        self.assertTrue(result["file_saved"])
        self.assertEqual(self.writes, [("POST", GENERATE, {"type": 1, "period": 0}), ("POST", SAVE, None)])

    def test_report_scope_required(self):
        for args in ({}, {"period": "today"}, {"report_type": "sites"}, dict(SCOPE, period="invalid"),
                     dict(SCOPE, report_type=True), dict(SCOPE, path="/files/test.csv")):
            self.assertTrue(self.run_export(export.REPORT, **args)[0]["isError"])
        self.assertFalse(self.writes or self.downloads)

    def test_report_failure_never_reuses_old_file(self):
        for self.fail_stage, self.report, count in ((GENERATE, {}, 1), (SAVE, {"report": []}, 2),
                                                    (None, {"report": [], "error": "private-label"}, 1),
                                                    (None, {"report": None}, 1)):
            self.writes.clear()
            result = json.loads(self.run_export(export.REPORT, **SCOPE)[1]["content"][0]["text"])
            self.assertFalse(result["file_saved"])
            self.assertEqual(len(self.writes), count)
            self.assertEqual(result["save_requested"], count == 2)
        self.assertFalse(self.downloads or list(self.home.iterdir()))

    def vpn_setup(self):
        self.data["/security/vpn/server"] = {"active": True, "secret": "private-label"}
        self.path = "/files/private-label.ovpn"
        self.reply = {"path": self.path}
        self.content = b"client\r\nremote private-label 1194\r\n"
        self.length = len(self.content)
        self.mime = "application/x-openvpn-profile"

    def test_openvpn_export(self):
        from inventory import coverage
        from device_upload import select
        self.vpn_setup()
        first, reply, replay = self.run_export(export.OPENVPN)
        preview = json.loads(first["content"][0]["text"])
        self.assertEqual(preview["expires_in_seconds"], 30)
        self.assertTrue(preview["before"]["vpn_settings_read"])
        result = json.loads(reply["content"][0]["text"])
        self.assertEqual(result["status"], "private_file_saved")
        self.assertFalse(result["contents_verified"])
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("POST", "/security/openvpn/download", {})])
        self.assertEqual(len(self.downloads), 1)
        path = self.home / result["filename"]
        self.assertEqual(path.read_bytes(), self.content)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertTrue(path.name.startswith("jcom-openvpn-"))
        with self.assertRaises(ValueError):
            select(path)
        status = {item["name"]: item["status"] for item in coverage("security")["operations"]}
        self.assertEqual(status["openvpn_download"], "experimental_action")
        self.assertEqual(status["openvpn_upload"], "unverified")

    def test_openvpn_cli_zip(self):
        import zipfile
        self.vpn_setup()
        self.path = "/files/private-label.zip"
        self.reply = {"path": self.path}
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("private-label.ovpn", self.content)
        self.content = buf.getvalue()
        self.length = len(self.content)
        self.mime = "application/zip"
        args = ["apply-setting", export.OPENVPN, *ROUTER]
        for flags in ([], [ENABLE, FLAG, export.OPENVPN], [FLAG, export.OPENVPN, "--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        for flags in ([], [FLAG, export.LOG], [FLAG, export.OPENVPN, "--http"]):
            self.assertNotEqual(self.launch(args + [ENABLE, "--confirm"] + flags)[0], 0)
        self.assertFalse(self.writes or self.downloads or list(self.home.iterdir()))
        code, result = self.launch(args + [ENABLE, FLAG, export.OPENVPN, "--confirm"])
        self.assertEqual(code, 0)
        self.assertEqual((self.home / result["filename"]).read_bytes(), self.content)
        self.assertEqual(len(list(self.home.iterdir())), 1)

    def test_openvpn_ambiguous_server_never_exports(self):
        self.vpn_setup()
        for marker in (dict(failure=False), dict(errorCode=0), dict(errors=[])):
            self.data["/security/vpn/server"] = dict(active=True, **marker)
            self.assertTrue(self.run_export(export.OPENVPN)[0]["isError"])
        self.assertFalse(self.writes or self.downloads)

    def test_openvpn_stale_or_injected(self):
        self.vpn_setup()
        self.assertTrue(self.run_export(export.OPENVPN, path=self.path)[0]["isError"])
        self.calls.clear()
        self.stale["/security/vpn/server"] = {"active": True, "secret": "changed"}
        self.assertTrue(self.run_export(export.OPENVPN)[1]["isError"])
        self.assertFalse(self.writes or self.downloads)

    def test_openvpn_unsupported_or_failed(self):
        self.vpn_setup()
        for path, content, count in (("/api/v1/test.ovpn", b"", 0), ("//example.org/file.ovpn", b"", 0),
                                     ("/file.bin", b"", 0), ("/file.zip", b"PK\x03\x04", 1),
                                     ("/file.ovpn", b"private-label", 1), ("/a.conf", None, 1)):
            self.writes.clear()
            self.downloads.clear()
            self.reply = {"path": path}
            self.path = path
            self.content = content
            self.length = len(content or b"")
            result = json.loads(self.run_export(export.OPENVPN)[1]["content"][0]["text"])
            self.assertEqual(result["status"], "write_outcome_uncertain")
            self.assertEqual(len(self.downloads), count)
            self.assertEqual(len(self.writes), 1)
        self.assertFalse(list(self.home.iterdir()))
