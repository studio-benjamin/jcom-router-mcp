"""HGJ310V4 family-specific firewall forms, one control per approval."""
from copy import deepcopy

LEVELS = {"ipv4": ("high", "medium", "low", "advanced"), "ipv6": ("default", "advanced")}
BLOCKS = ("HTTP", "ICMP", "P2P", "IDENT")
READS = {"set_firewall_" + family: "firewall_" + family + "_get" for family in LEVELS}


def describe(data, family):
    if (not isinstance(data, dict) or set(data) - {"active", "level", "blocks", "rules"}
            or type(data.get("active")) is not bool or data.get("level") not in LEVELS[family]):
        raise ValueError("ファイアウォールの形式または保護レベルを確認できません。")
    blocks = data.get("blocks", {})
    known = {*BLOCKS, "Multicast"}
    if family == "ipv4":
        known.update(("ipSpoofing", "ipFlood"))
    if (not isinstance(blocks, dict) or set(blocks) - known
            or any(type(value) is not bool for value in blocks.values())):
        raise ValueError("遮断項目を確認できません。")
    if "rules" in data:
        rules = data["rules"]
        if family == "ipv4":
            if not isinstance(rules, dict) or set(rules) - set(LEVELS[family]):
                raise ValueError("IPv4のルール形式が不明です。")
            groups = rules.values()
        else:
            groups = [rules]
        if any(not isinstance(group, list) or any(not isinstance(r, dict) for r in group) for group in groups):
            raise ValueError("ルール一覧を確認できません。")
    return {"active": data["active"], "level": data["level"],
            "blocks": {k: blocks[k] for k in BLOCKS if k in blocks}}


def preview(request, catalog, change, capture):
    kind = change["kind"]
    family = kind.rsplit("_", 1)[1]
    fields = set(change) - {"kind"}
    if not ((fields == {"active"} and type(change["active"]) is bool)
            or (fields == {"level"} and change["level"] in LEVELS[family])
            or (fields == {"block", "blocked"} and change["block"] in BLOCKS
                and type(change["blocked"]) is bool)):
        raise ValueError("対象のIPバージョンに対応する操作を1件指定してください。")
    path = catalog[READS[kind]]["path"]
    original = request(path, auth=True)
    before = describe(original, family)
    expected = deepcopy(original)
    warnings = ["保護レベルや遮断の変更で通信が切れたり、外部からの通信が許可されたりする場合があります。"]
    if "active" in change:
        expected["active"] = change["active"]
        if not change["active"]:
            warnings.append("このIPバージョンのファイアウォール保護を無効にします。")
    elif not before["active"]:
        raise ValueError("無効なファイアウォールの詳細は変更できません。")
    elif "level" in change:
        expected["level"] = change["level"]
    else:
        if before["level"] != "advanced" or change["block"] not in before["blocks"]:
            raise ValueError("有効なカスタム設定に存在する遮断項目だけ変更できます。")
        expected["blocks"][change["block"]] = change["blocked"]
    after = describe(expected, family)
    if after["active"] and after["level"] == "advanced" and not after["blocks"]:
        raise ValueError("カスタム設定の遮断項目を確認できません。")
    if capture is not None:
        # Both UI forms omit the rule tables on PUT. Compare them on readback.
        body = deepcopy(expected)
        body.pop("rules", None)
        capture.update(endpoint=path, method="PUT", body=body, original=original, expected=expected, identity=[])
    return {"kind": kind, "before": before, "after_proposed": after,
            "status": "already_configured" if before == after else "preview_only",
            "changes_applied": False, "write_attempted": False, "can_apply": False,
            "write_verified_on_device": False, "warnings": warnings}
