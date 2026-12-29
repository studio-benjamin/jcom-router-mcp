import hashlib
import io
import json
from email.parser import BytesParser
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import device_upload as restore
from existing_change import ChangeSession
from inventory import coverage
from test_existing_change import MockRouterCase, MCP, ROUTER, ENABLE, approval, call

FLAG = "--enable-device-action"
DATA = b"private-label\x00\xff\r\nend"
KIND = restore.KIND


class UploadCase(MockRouterCase):
    endpoint = restore.PATH
    filename = "backup.conf"

    def setUp(self):
        super().setUp()
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.source = Path(directory.name) / "private-label.conf"
        self.source.write_bytes(DATA)
        self.source.chmod(0o600)
        self.data["/gateway/about"]["serialNo"] = "private-label"
        self.flags = ["--restore-file", str(self.source)]
        self.reply = {}
        self.replace_on_login = False

    def transport(self, req, timeout):
        if req.full_url.endswith("/api/v1" + self.endpoint):
            self.assertEqual(req.get_method(), "POST")
            self.assertEqual(req.get_header("Access-token"), "fake-token")
            self.assertTrue(req.full_url.startswith("https://"))
            header = req.get_header("Content-type")
            message = BytesParser().parsebytes(b"Content-Type: " + header.encode() + b"\r\n\r\n" + req.data)
            self.assertEqual(message.get_content_type(), "multipart/form-data")
            part, = message.get_payload()
            self.assertEqual(part.get_param("name", header="content-disposition"), "file")
            self.assertEqual(part.get_filename(), self.filename)
            self.assertEqual(part.get_payload(decode=True), DATA)
            self.writes.append(("POST", self.endpoint))
            if self.fail_write:
                raise TimeoutError
            return io.BytesIO(json.dumps(self.reply).encode())
        if self.replace_on_login and req.full_url.endswith("/gateway/users/login") and self.calls.count(("GET", "/gateway/about")):
            self.source.write_bytes(b"replacement")
        return super().transport(req, timeout)


class Tests(UploadCase):
    def perform(self, **extra):
        return self.launch(MCP + [ENABLE, FLAG, KIND] + self.flags,
                           call("preview_router_setting", dict(kind=KIND, **extra)), approval(), approval())

    def test_mcp_upload(self):
        first, reply, replay = self.perform()
        preview = json.loads(first["content"][0]["text"])
        self.assertEqual(preview["expires_in_seconds"], 30)
        self.assertEqual(preview["after_proposed"]["byte_count"], len(DATA))
        result = json.loads(reply["content"][0]["text"])
        self.assertEqual(result["status"], "restore_response_received")
        self.assertFalse(result["restore_verified"])
        self.assertIsNone(result["changes_applied"])
        self.assertTrue(replay["isError"])
        self.assertEqual(self.writes, [("POST", restore.PATH)])
        self.assertEqual(self.calls[-2], ("GET", "/gateway/about"))

    def test_cli(self):
        args = ["apply-setting", KIND, *ROUTER, *self.flags]
        for flags in ([], [ENABLE, FLAG, KIND], [FLAG, KIND, "--confirm"]):
            self.assertEqual(self.launch(args + flags)[1]["status"], "preview_only")
        for flags in ([], [FLAG, restore.KIND, "--http"], [FLAG, "factory_reset_router"]):
            self.assertNotEqual(self.launch(args + [ENABLE, "--confirm"] + flags)[0], 0)
        self.assertFalse(self.writes)
        self.assertEqual(self.launch(args + [ENABLE, FLAG, KIND, "--confirm"])[0], 0)
        self.assertEqual(len(self.writes), 1)

    def test_no_model_path_or_changed_file(self):
        self.assertTrue(self.perform(restore_file="private-label")[0]["isError"])
        self.calls.clear()
        self.replace_on_login = True
        preview, rejected, replay = self.perform()
        self.assertIn("preview_id", json.loads(preview["content"][0]["text"]))
        self.assertTrue(rejected["isError"])
        self.assertTrue(replay["isError"])
        self.assertFalse(self.writes)

    def test_mcp_preview_without_write_permission(self):
        preview, denied = self.launch(MCP + [FLAG, KIND] + self.flags,
                                      call("preview_router_setting", {"kind": KIND}), approval())
        result = json.loads(preview["content"][0]["text"])
        self.assertFalse(result["can_apply"])
        self.assertNotIn("preview_id", result)
        self.assertTrue(denied["isError"])
        self.assertFalse(self.writes)

    def test_file_restrictions(self):
        link = self.source.with_suffix(".bin")
        link.symlink_to(self.source)
        for path in (link, self.source.with_suffix(".txt"), None, self.source.parent / "missing.bin"):
            with self.assertRaises(ValueError):
                restore.select(path)
        self.source.chmod(0o666)
        with self.assertRaises(ValueError):
            restore.select(self.source)
        self.source.chmod(0o600)
        with patch.object(restore, "LIMIT", 1), self.assertRaises(ValueError):
            restore.select(self.source)
        self.source.write_bytes(b"")
        with self.assertRaises(ValueError):
            restore.select(self.source)

    def test_uncertain(self):
        for self.fail_write, self.reply, self.after in ((True, {}, {}), (False, {"error": "private-label"}, {}),
                                                       (False, {"success": True, "failure": True}, {}),
                                                       (False, {}, {"/gateway/about": None})):
            self.writes.clear()
            result = json.loads(self.perform()[1]["content"][0]["text"])
            self.assertEqual(result["status"], "device_action_uncertain")
            self.assertEqual(len(self.writes), 1)

    def test_ticket_and_coverage(self):
        session = ChangeSession(device_action=KIND)
        preview = session.evaluate(None, {"kind": KIND}, "2.1.5", about=self.data["/gateway/about"],
                                   username="private-label", selected_file=restore.select(self.source))
        self.assertNotIn("private-label", repr((session.pending, preview)))
        for group, status in (("gateway", "experimental_action"), ("wifi", "experimental_action")):
            ops = {r["name"]: r["status"] for r in coverage(group)["operations"]}
            self.assertEqual(ops["restore"], status)


class FirmwareTests(UploadCase):
    endpoint = "/gateway/upgrade"
    filename = "firmware.img"

    def setUp(self):
        super().setUp()
        image = self.source.with_suffix(".img")
        self.source.rename(image)
        self.source = image
        self.flags = ["--firmware-file", str(image), "--firmware-sha256", hashlib.sha256(DATA).hexdigest()]
        self.args = [FLAG, restore.UPGRADE, *self.flags]
        self.preview = call("preview_router_setting", {"kind": restore.UPGRADE})

    def test_mcp_one_upload_per_session(self):
        for fail, self.reply in ((True, {}), (False, {"success": True, "errorCode": 1}), (False, {})):
            self.fail_write = fail
            self.writes.clear()
            first, reply, repeat, denied = self.launch(MCP + [ENABLE] + self.args,
                                                        self.preview, approval(), self.preview, approval())
            proposed = json.loads(first["content"][0]["text"])["after_proposed"]
            self.assertTrue(proposed["checksum_matches"])
            self.assertNotIn(self.flags[-1], repr((first, reply)))
            result = json.loads(reply["content"][0]["text"])
            self.assertFalse(result["upgrade_verified"])
            self.assertIsNone(result["changes_applied"])
            self.assertEqual(result["status"], "device_action_uncertain" if fail or self.reply else "upgrade_response_received")
            self.assertTrue(repeat["isError"])
            self.assertTrue(denied["isError"])
            self.assertEqual(self.writes, [("POST", self.endpoint)])

    def test_mcp_path_or_file_replaced(self):
        for key in ("firmware_file", "firmware_sha256"):
            denied, = self.launch(MCP + [ENABLE] + self.args,
                                  call("preview_router_setting", {"kind": restore.UPGRADE, key: "private-label"}))
            self.assertTrue(denied["isError"])
        self.calls.clear()
        self.replace_on_login = True
        preview, denied = self.launch(MCP + [ENABLE] + self.args, self.preview, approval())
        self.assertIn("preview_id", json.loads(preview["content"][0]["text"]))
        self.assertTrue(denied["isError"])
        self.assertFalse(self.writes)

    def test_cli_approval_and_digest(self):
        cmd = ["apply-setting", restore.UPGRADE, *ROUTER]
        for args in (self.args[:-2], self.args[:-1] + ["0"*64], self.args + ["--http"],
                     self.args + ["--restore-file", str(self.source)], [FLAG, KIND, *self.flags]):
            self.assertNotEqual(self.launch(cmd + args + [ENABLE, "--confirm"])[0], 0)
        self.assertEqual(self.launch(cmd + self.args)[1]["status"], "preview_only")
        self.assertFalse(self.writes)
        self.assertEqual(self.launch(cmd + self.args + [ENABLE, "--confirm"])[0], 0)
        self.assertEqual(self.writes, [("POST", self.endpoint)])
        self.assertEqual(self.calls[-2], ("GET", "/gateway/about"))

    def test_reject_backup_and_oversize(self):
        for name in ("jcom-backup-test.bin", "file.conf"):
            path = self.source.with_name(name)
            path.write_bytes(DATA)
            with self.assertRaises(ValueError):
                restore.select(path, restore.UPGRADE, self.flags[-1])
        with patch.object(restore, "FIRMWARE_LIMIT", 1), self.assertRaises(ValueError):
            restore.select(self.source, restore.UPGRADE, self.flags[-1])
