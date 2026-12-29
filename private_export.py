"""Local-only file exports via the authenticated, no-redirect router connection."""
import http.client
import io
import zipfile
import os
from pathlib import Path
import re
import tempfile
import urllib.request

import scoped_reads
import system_settings
import screen_queries
from audit import response_ok
from state_snapshot import snapshot

BACKUP = "export_router_backup"
LOG = "export_router_log"
NAMED_LOG = "export_named_router_log"
REPORT = "export_parental_report"
OPENVPN = "export_openvpn_profile"
PATHS = {OPENVPN: "/security/openvpn/download", BACKUP: "/gateway/backup", LOG: "/service/log/save",
         NAMED_LOG: "/service/log/save?logName=", REPORT: "/security/parentalControl/save"}
LIMIT = 16 * 1024 * 1024


def preview(request, catalog, change, capture):
    kind = change["kind"]
    before = {"device_identified": True}
    if kind == REPORT:
        before = {k: change[k] for k in ("report_type", "period")}
        screen_queries.validate("REPORTS", before)
    endpoint = PATHS[kind]
    if kind in (LOG, NAMED_LOG):
        path = catalog["log_get"]["path"]
        if kind == NAMED_LOG:
            name = scoped_reads.selector("log_get_type", https=True)
            endpoint += name
            data = request(scoped_reads.READS["log_get_type"][0] + name, auth=True, require_ok=True)
        else:
            data = request(path, auth=True)
        before = system_settings.summary(system_settings.settings("log_get", data))
        if kind == NAMED_LOG:
            if not isinstance(data.get("log"), list):
                raise ValueError("指定したログを確認できません。")
            before["scope"] = "local_log_name"
    original = snapshot(before)
    if kind == OPENVPN:
        # Bind the full private settings without publishing them or storing them in the ticket.
        data = request(catalog["vpn_server_get"]["path"], auth=True)
        if (not isinstance(data, dict) or not data or "error" in data or data.get("errors")
                or data.get("success", True) is not True or not (data.keys() - {"success", "errors"})):
            raise ValueError("VPNサーバーの設定を確認できません。")
        original = snapshot(data)
        before["vpn_settings_read"] = True
    if capture is not None:
        capture.update(endpoint=endpoint, original=original)
    return dict(kind=kind, status="preview_only", before=before, can_apply=False,
                after_proposed={"save_private_file_in_home": True}, write_attempted=False,
                changes_applied=False, write_verified_on_device=False,
                warnings=["秘密鍵や認証情報、通信履歴を含む可能性があります。実行ユーザーのホームに保存します。"
                          "ファイルをチャットや公開リポジトリに共有しないでください。"])


def _save(kind, data):
    prefix = {OPENVPN: "jcom-openvpn-", BACKUP: "jcom-backup-", LOG: "jcom-log-", NAMED_LOG: "jcom-log-", REPORT: "jcom-report-"}[kind]
    fd, path = tempfile.mkstemp(prefix=prefix, suffix=".bin", dir=Path.home())
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
    except OSError:
        os.unlink(path)
        raise
    return Path(path).name


def download(router, kind, path):
    # Never use a URL, filename or directory supplied by the tool caller.
    extensions = ((".ovpn", ".conf", ".zip") if kind == OPENVPN else
                  (".bin", ".cfg", ".conf", ".dat", ".bak", ".zip", ".gz", ".tar", ".log", ".txt", ".csv"))
    if (kind not in PATHS or not router.base.startswith("https://") or not router.token
            or not isinstance(path, str) or len(path) > 512
            or not re.fullmatch(r"/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-][A-Za-z0-9_.-]*", path)
            or path.lower().startswith("/api/")
            or not path.lower().endswith(extensions)):
        raise ValueError("ファイルの取得先を確認できません。")
    # The REPORTS UI downloads the generated file without an access token.
    headers = {} if kind == REPORT else {"Access-Token": router.token}
    req = urllib.request.Request("https://" + router.gateway + path, headers=headers)
    with router.opener.open(req, timeout=8) as response:
        if response.status != 200:
            raise ValueError("ファイルを取得できません。")
        size = response.headers.get("Content-Length")
        if not response.headers.get("Content-Type"):
            raise ValueError("ファイル形式が不明です。")
        mime = response.headers.get_content_type()
        allowed = {"application/octet-stream", "application/binary", "text/plain", "application/zip"}
        if kind == OPENVPN:
            allowed.add("application/x-openvpn-profile")
        else:
            allowed.update(("text/csv", "application/gzip", "application/x-gzip", "application/x-tar"))
        if mime not in allowed:
            raise ValueError("ファイル形式を確認できません。")
        data = response.read(LIMIT + 1)
    if (not data or len(data) > LIMIT or (size is not None and int(size) != len(data))
            or (data.lstrip().startswith((b"<", b"{")) and mime != "text/plain")):
        raise ValueError("ファイルの内容を確認できません。")
    if data.lstrip().lower().startswith((b"<!doctype html", b"<html")):
        raise ValueError("ファイルを取得できません。")
    if kind == OPENVPN:
        if path.lower().endswith(".zip"):
            if not data.startswith(b"PK\x03\x04") or not zipfile.is_zipfile(io.BytesIO(data)):
                raise ValueError("ZIP形式を確認できません。")
        elif (b"\x00" in data or not re.search(rb"(?m)^[ \t]*(?:client|tls-client)[ \t]*\r?$", data)
              or not re.search(rb"(?m)^[ \t]*remote[ \t]+\S+", data)):
            raise ValueError("OpenVPNクライアント設定の形式を確認できません。")
    return _save(kind, data), len(data)


def execute(request, plan, result, fetch):
    if fetch is None:
        raise ValueError("ファイル取得が利用できません。")
    result.update(status="write_outcome_uncertain", write_attempted=True, write_response_received=False,
                  file_saved=False, contents_verified=False)
    try:
        body = {}
        if result["kind"] == REPORT:
            result["save_requested"] = False
            summary = screen_queries.generate_report(request, **result["before"])
            result["summary"] = summary
            if summary["outside_requested_type"] or summary["blocked"]["unknown"]:
                result["status"] = "report_scope_unconfirmed"
                result["warnings"].append("指定外または分類不明の行があるため保存を中止しました。再送しません。")
                return result
            # The save wrapper receives no data argument from the REPORTS screen.
            body = None
            result["save_requested"] = True
        reply = request(plan.path, body, auth=True, method="POST")
        result["write_response_received"] = True
        if not response_ok(reply):
            raise ValueError
        filename, length = fetch(result["kind"], reply.get("path"))
        result.update(status="private_file_saved", file_saved=True, filename=filename, byte_count=length)
    except (RuntimeError, ValueError, OSError, http.client.HTTPException, RecursionError):
        result["warnings"].append("保存を確認できません。生成要求や取得を再送しません。")
    return result
