"""Explicit Wi-Fi default requests. Factory values cannot be inferred from a GET."""
from wifi_restart import radio_state, ssid_impact
from wireless import valid_record

ONE = "restore_radio_defaults"
ALL = "reset_wifi_defaults"
RESTORE = "request_wifi_restore"
ACTIONS = (ONE, ALL, RESTORE)


def preview(request, catalog, change, capture, device):
    single = change["kind"] == ONE
    index = change.get("interface_id")
    if single and (type(index) is not int or index not in range(3)):
        raise ValueError("対象帯域の番号を指定してください。")
    lists = []
    overview, original = radio_state(request, catalog, ssid_lists=lists)
    before = {"interfaces": ssid_impact(overview, lists, range(len(overview)))}
    if change["kind"] == RESTORE:
        if capture is not None:
            capture.update(endpoint="/wifi/restore", original=original, expected=device,
                           read_path=catalog["about"]["path"])
        return dict(kind=RESTORE, status="preview_only", before=before,
                    after_proposed={"restore_requested": True, "source_known": False, "scope_known": False},
                    write_attempted=False, changes_applied=False, can_apply=False,
                    write_verified_on_device=False, action_verified=False,
                    warnings=["共通コードのWi-Fi復元要求です。機種対応・復元元・対象範囲は未確認です。"
                              "全帯域のSSIDやパスワードが変わり、再起動や通信断が起こる可能性があります。"
                              "有線で現地復旧できる環境に限ります。"])
    if single and index >= len(overview):
        raise ValueError("指定された無線帯域がありません。")
    if capture is not None:
        capture.update(endpoint=f"/wifi/{index}/radio/restoreDefault" if single else "/wifi/resetDefault",
                       original=original, expected=device, read_path=catalog["about"]["path"])
    targets = [{"interface_id": row["interface_id"], "band": row["band"]}
               for row in overview if not single or row["interface_id"] == index]
    warning = ("指定帯域の無線設定を初期値に戻します。" if single else
               "全帯域のWi-Fi設定を初期化します。SSIDやパスワードが変わり、本体が再起動する可能性があります。")
    return dict(kind=change["kind"], status="preview_only", before=before,
                after_proposed={"restore_defaults_on": targets, "factory_values_known": False},
                write_attempted=False, changes_applied=False, can_apply=False,
                write_verified_on_device=False, action_verified=False,
                warnings=[warning + "無線接続が切れる可能性があります。有線で復旧できる環境に限ります。"])


def execute(request, catalog, plan, result, identity):
    result.update(write_attempted=True, changes_applied=None, write_response_received=False)
    accepted = False
    try:
        reply = request(plan.path, {}, auth=True, method="POST")
        result["write_response_received"] = True
        accepted = valid_record(reply)
    except RuntimeError:
        pass
    result["same_device"] = None
    try:
        result["same_device"] = identity(request(plan.read_path, auth=True)) == plan.expected
    except (RuntimeError, ValueError, RecursionError):
        pass
    if result["kind"] == RESTORE:
        result.update(status="wifi_restore_uncertain", observed_settings_changed=None)
        try:
            if result["same_device"]:
                _, current = radio_state(request, catalog)
                if current["context"] == plan.original["context"]:
                    result["observed_settings_changed"] = current["records"] != plan.original["records"]
                    if accepted and result["observed_settings_changed"]:
                        result["status"] = "wifi_restore_change_observed"
        except (RuntimeError, ValueError, RecursionError):
            pass
        result["warnings"].append("無線設定とSSID一覧の比較だけでは復元・通信復旧を確認できません。再送や追加の初期化はしないでください。")
        return result
    result.update(status="wifi_defaults_uncertain", other_settings_match=None, target_changed=None)
    if not result["same_device"]:
        result["warnings"].append("同一機器と確認できないため設定比較を中止しました。再送せず有線で機器を確認してください。")
        return result
    try:
        _, current = radio_state(request, catalog)
        original = plan.original
        if current["context"] == original["context"]:
            changed = {(i, key) for i, row in enumerate(current["records"])
                       for key in row if row[key] != original["records"][i][key]}
            keys = ("radio",) if result["kind"] == ONE else ("radio", "ssid")
            targets = {(row["interface_id"], key) for row in result["after_proposed"]["restore_defaults_on"]
                       for key in keys}
            result.update(other_settings_match=not (changed - targets), target_changed=bool(changed & targets))
            if accepted and result["other_settings_match"] and result["target_changed"]:
                result["status"] = "wifi_defaults_change_observed"
        else:
            result["other_settings_match"] = False
    except (RuntimeError, ValueError, RecursionError):
        pass
    result["warnings"].append("初期値への復元・通信復旧は未確認です。再送せず有線で設定を確認してください。")
    return result
