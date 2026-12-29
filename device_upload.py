"""Owner-selected gateway uploads. Bind each file to a single operation."""
import hashlib
import os
import re
from pathlib import Path
import secrets
import stat

from private_export import LIMIT

KIND = "restore_router_backup"
PATH = "/gateway/restore"


UPGRADE = "install_firmware_file"
PATHS = {KIND: PATH, UPGRADE: "/gateway/upgrade"}
FIRMWARE_LIMIT = 128 * 1024 * 1024


def read_file(source, kind):
    firmware = kind == UPGRADE
    limit = FIRMWARE_LIMIT if firmware else LIMIT
    if not source:
        raise ValueError("起動時に対象ファイルを指定してください。")
    path = Path(source)
    suffix = path.suffix.lower()
    if firmware:
        if suffix not in (".bin", ".img") or path.name.lower().startswith("jcom-"):
            raise ValueError("配布元のbinまたはimg更新ファイルを指定してください。")
    elif suffix not in (".bin", ".conf") or path.name.lower().startswith(("jcom-log-", "jcom-report-", "jcom-openvpn-")):
        raise ValueError("設定バックアップのbinまたはconfファイルを指定してください。")
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_mode & 0o022 or not 0 < info.st_size <= limit):
                raise ValueError
            data = stream.read(limit + 1)
            if len(data) != info.st_size:
                raise ValueError
    except (OSError, ValueError):
        raise ValueError("所有者・権限・サイズを確認できる通常ファイルが必要です。") from None
    return suffix, data


def select(source, kind=KIND, checksum=None):
    suffix, data = read_file(source, kind)
    digest = hashlib.sha256(data).hexdigest()
    if kind == UPGRADE and (not isinstance(checksum, str) or not re.fullmatch("[a-fA-F0-9]{64}", checksum)
                            or checksum.lower() != digest):
        raise ValueError("配布元のSHA-256を指定し、ファイルとの一致を確認してください。")
    return kind, source, suffix, digest


def preview(kind, selection, device, capture):
    if not selection or selection[0] != kind:
        raise ValueError("起動時に操作に対応するファイルを指定してください。")
    _, source, suffix, digest = selection
    _, data = read_file(source, kind)
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("起動時からファイルが変わったため送信できません。")
    if capture is not None:
        capture.update(endpoint=PATHS[kind], original=device, expected={"suffix": suffix, "sha256": digest},
                       device_upload_data=(kind, suffix, data))
    if kind == UPGRADE:
        proposed = {"install_firmware": True, "checksum_matches": True}
        warning = ("更新で再起動や通信断が起こり、機器が起動しなくなる危険があります。"
                   "署名・互換性は未確認です。配布元、対象機種、電源と現地復旧手段を確認してください。")
    else:
        proposed = {"replace_settings": True}
        warning = ("設定や認証情報が上書きされ、再起動・通信断が起こる可能性があります。"
                   "ファイルの内容・互換性は未確認です。同一機器のバックアップと現地復旧手段を確認してください。")
    return dict(kind=kind, status="preview_only", before={"device_identified": True},
                after_proposed=dict(proposed, extension=suffix, byte_count=len(data)),
                can_apply=False, write_attempted=False, changes_applied=False, write_verified_on_device=False,
                warnings=[warning])


def multipart(upload):
    kind, suffix, data = upload
    filename, extensions, limit = {
        KIND: ("backup", (".bin", ".conf"), LIMIT),
        UPGRADE: ("firmware", (".bin", ".img"), FIRMWARE_LIMIT),
    }[kind]
    if suffix not in extensions or not isinstance(data, bytes) or not 0 < len(data) <= limit:
        raise ValueError("ファイルの形式が不明です。")
    boundary = secrets.token_hex(24)
    if boundary.encode() in data:
        raise ValueError("ファイルを送信形式に変換できません。")
    head = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}{suffix}"\r\n'
            'Content-Type: application/octet-stream\r\n\r\n')
    return head.encode() + data + f"\r\n--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


def execute(request, plan, result, upload, identity):
    firmware = result["kind"] == UPGRADE
    result["upgrade_verified" if firmware else "restore_verified"] = False
    result.update(status="device_action_uncertain", write_attempted=True, changes_applied=None,
                  write_response_received=False, same_device_reachable=None)
    accepted = False
    try:
        reply = request(plan.path, auth=True, method="POST", device_upload_data=upload)
        result["write_response_received"] = True
        accepted = "error" not in reply and not reply.get("errors") and reply.get("success", True) is True
    except RuntimeError:
        pass
    try:
        result["same_device_reachable"] = identity(request(plan.read_path, auth=True)) == plan.original
    except (RuntimeError, ValueError):
        pass
    if accepted and result["same_device_reachable"]:
        result["status"] = "upgrade_response_received" if firmware else "restore_response_received"
    result["warnings"].append("処理完了や通信復旧は未確認です。再送や追加の再起動はせず、現地で確認してください。")
    return result
