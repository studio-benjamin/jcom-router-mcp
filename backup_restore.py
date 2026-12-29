"""Owner-selected settings file for the gateway restore form."""
import hashlib
import os
from pathlib import Path
import secrets
import stat

from private_export import LIMIT

KIND = "restore_router_backup"
PATH = "/gateway/restore"


def read_file(source):
    if not source:
        raise ValueError("起動時に --restore-file で設定バックアップを指定してください。")
    path = Path(source)
    suffix = path.suffix.lower()
    if suffix not in (".bin", ".conf") or path.name.startswith(("jcom-log-", "jcom-report-")):
        raise ValueError("設定バックアップのbinまたはconfファイルを指定してください。")
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_mode & 0o022 or not 0 < info.st_size <= LIMIT):
                raise ValueError
            data = stream.read(LIMIT + 1)
            if len(data) != info.st_size:
                raise ValueError
    except (OSError, ValueError):
        raise ValueError("所有者・権限・サイズを確認できる通常ファイルが必要です（上限16 MiB）。") from None
    return suffix, data


def select(source):
    suffix, data = read_file(source)
    return (source, suffix, hashlib.sha256(data).hexdigest())


def preview(selection, device, capture):
    if not selection:
        raise ValueError("起動時に --restore-file で設定バックアップを指定してください。")
    source, suffix, digest = selection
    _, data = read_file(source)
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("起動時からファイルが変わったため復元できません。")
    if capture is not None:
        capture.update(endpoint=PATH, original=device, expected={"suffix": suffix, "sha256": digest},
                       restore_upload=(suffix, data))
    return dict(kind=KIND, status="preview_only", before={"device_identified": True},
                after_proposed={"replace_settings": True, "extension": suffix, "byte_count": len(data)},
                can_apply=False, write_attempted=False, changes_applied=False, write_verified_on_device=False,
                warnings=["設定や認証情報が上書きされ、再起動・通信断が起こる可能性があります。"
                          "ファイルの内容・互換性は未確認です。同一機器のバックアップと現地復旧手段を確認してください。"])


def multipart(upload):
    suffix, data = upload
    if suffix not in (".bin", ".conf") or not isinstance(data, bytes) or not 0 < len(data) <= LIMIT:
        raise ValueError("復元ファイルの形式が不明です。")
    boundary = secrets.token_hex(24)
    if boundary.encode() in data:
        raise ValueError("復元ファイルを送信形式に変換できません。")
    head = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="backup{suffix}"\r\n'
            'Content-Type: application/octet-stream\r\n\r\n')
    return head.encode() + data + f"\r\n--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


def execute(request, plan, result, upload, identity):
    result.update(status="device_action_uncertain", write_attempted=True, changes_applied=None,
                  write_response_received=False, same_device_reachable=None, restore_verified=False)
    accepted = False
    try:
        reply = request(PATH, auth=True, method="POST", restore_upload=upload)
        result["write_response_received"] = True
        accepted = "error" not in reply and not reply.get("errors") and reply.get("success", True) is True
    except RuntimeError:
        pass
    try:
        result["same_device_reachable"] = identity(request(plan.read_path, auth=True)) == plan.original
    except (RuntimeError, ValueError):
        pass
    if accepted and result["same_device_reachable"]:
        result["status"] = "restore_response_received"
    result["warnings"].append("復元完了や通信復旧は未確認です。再送や追加の再起動はせず、現地で確認してください。")
    return result
