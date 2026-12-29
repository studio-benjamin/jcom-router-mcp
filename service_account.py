"""Create or delete one owner-selected service account without exposing names or IDs to MCP."""
import base64
import os
import re
import secrets

from state_snapshot import snapshot
from supplemental_reads import ACCOUNT_PATHS

CREATE = {"create_mediashare_user": "mediashare", "create_vpn_user": "vpn"}
ACTIONS = {**CREATE, "delete_mediashare_user": "mediashare", "delete_vpn_user": "vpn"}


def select(kind):
    if kind not in ACTIONS:
        return None
    scope = ACTIONS[kind]
    if kind in CREATE:
        name = os.environ.pop("JCOM_CREATE_" + scope.upper() + "_USER", "")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,31}", name):
            raise ValueError("新規利用者名を起動時にローカルで指定してください。")
        return {"kind": kind, "new_name": name, "nonce": secrets.token_hex(32)}
    name = os.environ.pop("JCOM_DELETE_" + scope.upper() + "_USER", "")
    if not name or name.strip() != name or not name.isprintable():
        raise ValueError("起動時に対象の利用者名をローカルで指定してください。")
    return {"kind": kind, "name": snapshot(name)}


def prepare_create(kind, selection, username, admin_password, lookup):
    if not selection or selection.get("kind") != kind:
        raise ValueError("追加対象が未指定または使用済みです。")
    name = selection["new_name"]
    if name.casefold() in ("anonymous", "admin", "root", username.casefold()):
        raise ValueError("管理者名・予約名は指定できません。")
    password = lookup(name, "jcom-router-new-" + CREATE[kind])
    if (not 12 <= len(password) <= 128 or not password.isprintable()
            or password.strip() != password or password in (admin_password, name)):
        raise ValueError("管理用とは異なる専用のパスワードを確認してください。")
    pin = snapshot([selection["nonce"], password])
    if selection.setdefault("pin", pin) != pin:
        raise ValueError("キーチェーンの内容が変わったため送信できません。")
    # The frontend encodes this form with UTF-8 and btoa. HTTPS is mandatory.
    encoded = base64.b64encode(("HS\x0e" + name + "\x0e" + password).encode()).decode("ascii")
    return {"kind": kind, "selection": selection, "payload": {"userName": name, "password": encoded}}


def _validate_rows(rows, scope):
    if not isinstance(rows, list):
        raise ValueError("利用者一覧の形式が不明です。")
    ids, names = set(), set()
    for row in rows:
        if not isinstance(row, dict) or set(row) - {"id", "userName", "type", "active"}:
            raise ValueError("利用者の項目が不明です。")
        key, name = row.get("id"), row.get("userName")
        if (type(key) is not int or key < 0 or key in ids or row.get("type", scope) != scope
                or type(row.get("active", False)) is not bool or not isinstance(name, str)
                or not name or not name.isprintable() or name.strip() != name or name.casefold() in names):
            raise ValueError("利用者を一意に確認できません。")
        ids.add(key)
        names.add(name.casefold())
    return names


def preview(request, kind, selection, username, device, capture):
    if not selection or selection.get("kind") != kind:
        raise ValueError("利用者操作の対象が未指定または使用済みです。")
    scope = ACTIONS[kind]
    path = ACCOUNT_PATHS[scope]
    rows = request(path, auth=True, allow_list=True)
    names = _validate_rows(rows, scope)
    if kind in CREATE:
        owner = selection["selection"]
        if owner["new_name"].casefold() in names:
            raise ValueError("同名の利用者が登録されています。")
        binding = snapshot([device, username, scope])
        if owner.setdefault("binding", binding) != binding:
            raise ValueError("初回の照合から機器または管理者が変わっています。")
        if capture is not None:
            capture.update(endpoint=path, method="POST", read_path=path, original=snapshot(rows),
                           account_selection=owner, account_payload=selection["payload"])
        return dict(kind=kind, before={"account_type": scope, "account_count": len(rows)},
                    after_proposed={"account_count": len(rows) + 1, "owner_selected_user_added": True},
                    status="preview_only", can_apply=False, changes_applied=False, write_attempted=False,
                    write_verified_on_device=False,
                    warnings=["共有データやVPNへのアクセスが可能になる場合があります。"
                              "権限と公開範囲を管理画面で確認してください。実機書込未検証です。"])
    target = None
    for row in rows:
        key, name = row["id"], row["userName"]
        if snapshot(name) == selection["name"]:
            if key == 0 or name.casefold() in ("anonymous", "admin", "root", username.casefold()):
                raise ValueError("管理者・予約済みアカウントは削除できません。")
            target = key
    if target is None:
        raise ValueError("指定された利用者を確認できません。")
    binding = snapshot([device, username, scope, target])
    if selection.setdefault("binding", binding) != binding:
        raise ValueError("初回の照合から機器または利用者が変わっています。")
    if capture is not None:
        capture.update(endpoint=path, method="DELETE", read_path=path, original=snapshot(rows),
                       expected=snapshot([row for row in rows if row["id"] != target]),
                       account_selection=selection, account_id=target)
    return dict(kind=kind, before={"account_type": scope, "account_count": len(rows)},
                after_proposed={"account_count": len(rows) - 1, "owner_selected_user_removed": True},
                status="preview_only", can_apply=False, changes_applied=False, write_attempted=False,
                write_verified_on_device=False,
                warnings=["起動時に指定した利用者を削除します。接続や転送が中断し、元に戻せない可能性があります。"
                          "対象と利用終了を管理画面で確認してください。実機書込未検証です。"])


def execute(request, plan, result, captured):
    captured["account_selection"].clear()
    result.update(status="write_outcome_uncertain", write_attempted=True, changes_applied=None,
                  write_response_received=False, settings_match=None)
    if result["kind"] in CREATE:
        result["password_verified"] = False
    accepted = False
    try:
        if result["kind"] in CREATE:
            reply = request(plan.path, captured["account_payload"], auth=True, method="POST")
        else:
            reply = request(plan.path + "/" + str(captured["account_id"]), {}, auth=True, method="DELETE")
        result["write_response_received"] = True
        accepted = "error" not in reply and not reply.get("errors") and reply.get("success", True) is True
    except RuntimeError:
        pass
    try:
        rows = request(plan.read_path, auth=True, allow_list=True)
        if result["kind"] in CREATE:
            _validate_rows(rows, CREATE[result["kind"]])
            name = captured["account_payload"]["userName"]
            added = [row for row in rows if row["userName"] == name]
            remaining = [row for row in rows if row["userName"] != name]
            result["settings_match"] = (len(added) == 1 and added[0]["id"] > 0
                                        and snapshot(remaining) == plan.original)
        else:
            result["settings_match"] = snapshot(rows) == plan.expected
    except (RuntimeError, ValueError, RecursionError):
        pass
    if accepted and result["settings_match"]:
        result.update(status="applied_readback_verified", changes_applied=True)
    else:
        result["warnings"].append("結果不明です。再送せず管理画面で確認してください。")
    return result
