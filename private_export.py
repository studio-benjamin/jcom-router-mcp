"""Local-only file exports via the authenticated, no-redirect router connection."""
import http.client
import os
from pathlib import Path
import re
import tempfile
import urllib.request

import system_settings
import screen_queries
from state_snapshot import snapshot

BACKUP = "export_router_backup"
LOG = "export_router_log"
REPORT = "export_parental_report"
PATHS = {BACKUP: "/gateway/backup", LOG: "/service/log/save", REPORT: "/security/parentalControl/save"}
LIMIT = 16 * 1024 * 1024


def preview(request, catalog, change, capture):
    kind = change["kind"]
    before = {"device_identified": True}
    if kind == REPORT:
        before = {k: change[k] for k in ("report_type", "period")}
        screen_queries.validate("REPORTS", before)
    if kind == LOG:
        data = request(catalog["log_get"]["path"], auth=True)
        before = system_settings.summary(system_settings.settings("log_get", data))
    if capture is not None:
        capture.update(endpoint=PATHS[kind], original=snapshot(before))
    return dict(kind=kind, status="preview_only", before=before, can_apply=False,
                after_proposed={"save_private_file_in_home": True}, write_attempted=False,
                changes_applied=False, write_verified_on_device=False,
                warnings=["認証情報や通信履歴を含む可能性があります。実行ユーザーのホームに保存します。"
                          "ファイルをチャットや公開リポジトリに共有しないでください。"])


def _save(kind, data):
    prefix = {BACKUP: "jcom-backup-", LOG: "jcom-log-", REPORT: "jcom-report-"}[kind]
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
    if (kind not in PATHS or not router.base.startswith("https://") or not router.token
            or not isinstance(path, str) or len(path) > 512
            or not re.fullmatch(r"/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-][A-Za-z0-9_.-]*", path)
            or path.lower().startswith("/api/")
            or not path.lower().endswith((".bin", ".cfg", ".conf", ".dat", ".bak", ".zip", ".gz", ".tar", ".log", ".txt", ".csv"))):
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
        if mime not in ("text/csv", "application/octet-stream", "application/binary", "text/plain", "application/zip",
                        "application/gzip", "application/x-gzip", "application/x-tar"):
            raise ValueError("ファイル形式を確認できません。")
        data = response.read(LIMIT + 1)
    if (not data or len(data) > LIMIT or (size is not None and int(size) != len(data))
            or (data.lstrip().startswith((b"<", b"{")) and mime != "text/plain")):
        raise ValueError("ファイルの内容を確認できません。")
    if data.lstrip().lower().startswith((b"<!doctype html", b"<html")):
        raise ValueError("ファイルを取得できません。")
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
            result["summary"] = screen_queries.generate_report(request, **result["before"])
            # The save wrapper receives no data argument from the REPORTS screen.
            body = None
            result["save_requested"] = True
        reply = request(plan.path, body, auth=True, method="POST")
        result["write_response_received"] = True
        if "error" in reply or reply.get("errors") or reply.get("success", True) is not True:
            raise ValueError
        filename, length = fetch(result["kind"], reply.get("path"))
        result.update(status="private_file_saved", file_saved=True, filename=filename, byte_count=length)
    except (RuntimeError, ValueError, OSError, http.client.HTTPException, RecursionError):
        result["warnings"].append("保存を確認できません。生成要求や取得を再送しません。")
    return result
