"""Only toggle an existing Anonymous form. Never synthesize credentials or shares."""
from state_snapshot import snapshot
from supplemental_reads import READS

FIELDS = {
    "ftp": {"port", "ftps", "networkFolder"},
    "samba": {"connectionName", "networkFolder"},
    "webdav": {"url", "port", "https", "networkFolder"},
    "torrent": {"url", "port", "usb"},
    "timemachine": {"limitsize", "networkFolder"},
}
ACTIONS = {f"{verb}_anonymous_{service}": (service, verb == "enable")
           for service in FIELDS for verb in ("enable", "disable")}
UPDATES = {service + "_update" for service in FIELDS}


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _valid(service, data):
    if (not isinstance(data, dict) or set(data) != FIELDS[service] | {"active", "account"}
            or type(data["active"]) is not bool
            or data["account"] != {"name": "Anonymous", "password": ""}):
        return False
    for key in FIELDS[service]:
        value = data[key]
        if key == "port" and (type(value) is not int or not 1 <= value <= 65535):
            return False
        if key in ("ftps", "https") and type(value) is not bool:
            return False
        if key in ("url", "connectionName") and not _text(value):
            return False
        if key == "limitsize" and (type(value) is not int or value < 0):
            return False
        if key == "networkFolder" and (not isinstance(value, list) or not value
                or not all(_text(row) or isinstance(row, dict) and row for row in value)):
            return False
        if key == "usb" and (not isinstance(value, dict) or set(value) != {"id", "name"}
                or type(value["id"]) is not int or value["id"] < 0 or not _text(value["name"])):
            return False
    return True


def preview(request, kind, capture):
    service, active = ACTIONS[kind]
    path = READS[service + "_get"][1]
    data = request(path, auth=True)
    if not _valid(service, data):
        raise ValueError("既存の匿名共有設定を確認できません。認証付きの共有には対応していません。")
    if data["active"] == active:
        raise ValueError("共有は既に指定された状態です。")
    target = dict(data, active=active)
    if capture is not None:
        capture.update(endpoint=path, read_path=path, method="PUT", original=snapshot(data),
                       expected=snapshot(target), share_payload=target)
    warning = ("認証なしでデータの閲覧や書き込みが可能になるおそれがあります。公開範囲を確認してください。"
               if active else "転送中のデータやバックアップを失うおそれがあります。利用を終了してください。")
    if service == "torrent" and active:
        warning += "外部との送受信やファイルの再配布が始まる可能性があります。"
    return dict(kind=kind, status="preview_only", can_apply=False, write_attempted=False,
                changes_applied=False, write_verified_on_device=False,
                before={"service": service, "active": data["active"], "anonymous": True},
                after_proposed={"active": active, "anonymous": True},
                warnings=[warning, "既存の共有先・接続設定を管理画面で照合してください。機種対応は未確認です。"])
