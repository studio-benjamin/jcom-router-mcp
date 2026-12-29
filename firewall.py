"""HGJ310V4 family-specific firewall forms, one control per approval."""
from copy import deepcopy

from forward_presets import matching_preset
from state_snapshot import snapshot

DELETE = "delete_firewall_ipv4_rule"

LEVELS = {"ipv4": ("high", "medium", "low", "advanced"), "ipv6": ("default", "advanced")}
COMMON_BLOCKS = ("HTTP", "ICMP", "P2P", "IDENT", "Multicast")
BLOCKS = (*COMMON_BLOCKS, "ipSpoofing", "ipFlood")
FAMILY_BLOCKS = {"ipv4": BLOCKS, "ipv6": COMMON_BLOCKS}
EXPERIMENTAL = ("Multicast", "ipSpoofing", "ipFlood")
READS = {"set_firewall_" + family: "firewall_" + family + "_get" for family in LEVELS}


# Direction labels shown by changeWanAndLanStatus in the 2.1.5 UI.
# These describe the selected level, not observed packet handling.
LEVEL_POLICY = {
    "ipv4": {
        "high": ("allow_listed_services", "ids_block_unrelated"),
        "medium": ("ids_block_unrelated", "ids_block_listed_services"),
        "low": ("allow_all", "ids_block_listed_services"),
        "advanced": ("allow_all", "ids_optional_blocks"),
    },
    "ipv6": {
        "default": ("allow_all", "ids_block_unrelated"),
        "advanced": ("allow_all", "ids_optional_blocks"),
    },
}


def _public_rule(row, family):
    protocol = row.get("protocol")
    protocol = protocol.upper() if isinstance(protocol, str) and protocol.isascii() else None
    if protocol not in ("TCP", "UDP", "TCP/UDP", "ICMP", "ICMPV6", "BOTH"):
        protocol = None
    start, end = row.get("startPort"), row.get("endPort")
    ports = None
    if type(start) is int and type(end) is int:
        if 1 <= start <= end <= 65535:
            ports = [start, end]
        elif family == "ipv4" and start == end == 0:
            ports = []  # The IPv4 table renders 0/0 as a dash.
    result = {"protocol": protocol, "ports": ports}
    if family == "ipv4":
        preset = matching_preset(row.get("serviceType"), protocol, ports)
        if preset:
            result["service_preset"] = preset
    return result


def _valid_record(data):
    return (isinstance(data, dict) and data.get("success", True) is True
            and not {"error", "errors", "failure", "errorCode"}.intersection(data))


def _policy(family, level):
    outbound, inbound = LEVEL_POLICY[family][level]
    return {"lan_to_wan": outbound, "wan_to_lan": inbound}


def describe_panel(data, family):
    """Compare the UI level choices locally without staging a change."""
    summary = describe(data, family)
    comparison = {}
    for level in LEVELS[family]:
        entry = _policy(family, level)
        if family == "ipv4":
            rows = data.get("rules", {}).get(level)
            entry["rules"] = None if rows is None else [_public_rule(row, family) for row in rows]
        comparison[level] = entry
    summary["level_comparison"] = comparison
    return summary


def describe(data, family):
    if (not isinstance(data, dict) or set(data) - {"active", "level", "blocks", "rules"}
            or type(data.get("active")) is not bool or data.get("level") not in LEVELS[family]):
        raise ValueError("ファイアウォールの形式または保護レベルを確認できません。")
    blocks = data.get("blocks", {})
    known = set(FAMILY_BLOCKS[family])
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
        if any(not isinstance(group, list) or any(not _valid_record(r) for r in group)
               for group in groups):
            raise ValueError("ルール一覧を確認できません。")
    summary = {"active": data["active"], "level": data["level"],
               "blocks": {k: blocks[k] for k in BLOCKS if k in blocks}}
    if family == "ipv4" and "advanced" in data.get("rules", {}):
        rows = data["rules"]["advanced"]
        summary["advanced_rule_count"] = len(rows)
        ids = [row.get("id") for group in data["rules"].values() for row in group]
        if all(type(key) is int and key >= 0 for key in ids) and len(set(ids)) == len(ids):
            summary["advanced_rule_ids"] = [row["id"] for row in rows]
    summary["level_policy"] = _policy(family, data["level"])
    selected = data.get("rules")
    if family == "ipv4" and selected is not None:
        selected = selected.get(data["level"])
    summary["selected_rules"] = None
    if selected is not None:
        entries = [_public_rule(row, family) for row in selected]
        if data["level"] == "advanced" and "advanced_rule_ids" in summary:
            for entry, key in zip(entries, summary["advanced_rule_ids"]):
                entry["rule_id"] = key
        summary["selected_rules"] = entries
    return summary


def _filter_ports(rows, port, protocol):
    matches = []
    unknown = 0
    for row in rows:
        transport, ports = row["protocol"], row["ports"]
        if transport in ("ICMP", "ICMPV6") or (transport in ("TCP", "UDP") and transport != protocol):
            continue
        if ports and not ports[0] <= port <= ports[1]:
            continue
        if not ports or transport not in ("TCP", "UDP", "TCP/UDP"):
            unknown += 1
            continue
        matches.append(row)
    return dict(matches=matches, unknown_count=unknown)


def port_matches(data, family, port, protocol):
    """Compare saved rules locally. Only the selected table can carry deletion IDs."""
    summary = describe_panel(data, family)
    rows = summary["selected_rules"]
    result = dict(active=summary["active"], level=summary["level"])
    comparison = {}
    if family == "ipv4":
        for level, entry in summary["level_comparison"].items():
            rules = entry["rules"]
            comparison[level] = None if rules is None else _filter_ports(rules, port, protocol)
        result["level_comparison"] = comparison
    if rows is None:
        if all(value is None for value in comparison.values()):
            raise ValueError("ルール一覧を確認できません。")
        result.update(matches=None, unknown_count=None)
    else:
        result.update(_filter_ports(rows, port, protocol))
    return result


def preview(request, catalog, change, capture):
    kind = change["kind"]
    family = kind.rsplit("_", 1)[1]
    fields = set(change) - {"kind"}
    if not ((fields == {"active"} and type(change["active"]) is bool)
            or (fields == {"level"} and change["level"] in LEVELS[family])
            or (fields == {"block", "blocked"} and change["block"] in FAMILY_BLOCKS[family]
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
        if change["block"] in EXPERIMENTAL:
            warnings.append("管理画面の共通コードで確認した項目です。実機画面での表示と効果は未確認です。")
            if change["block"] == "Multicast":
                warnings.append("マルチキャストの遮断で機器検出や映像配信が利用できなくなる可能性があります。")
            elif not change["blocked"]:
                warnings.append("IPv4の攻撃対策を解除すると保護が弱まる可能性があります。")
        expected["blocks"][change["block"]] = change["blocked"]
    after = describe(expected, family)
    if after["active"] and after["level"] == "advanced" and not after["blocks"]:
        raise ValueError("カスタム設定の遮断項目を確認できません。")
    if capture is not None:
        # Both UI forms omit the rule tables on PUT. Compare them on readback.
        body = deepcopy(expected)
        body.pop("rules", None)
        capture.update(endpoint=path, method="PUT", body=body,
                       original=snapshot(original), expected=snapshot(expected), identity=[])
    return {"kind": kind, "before": before, "after_proposed": after,
            "status": "already_configured" if before == after else "preview_only",
            "changes_applied": False, "write_attempted": False, "can_apply": False,
            "write_verified_on_device": False, "warnings": warnings}


def preview_delete(request, path, change, capture):
    key = change["rule_id"]
    if type(key) is not int or key < 0:
        raise ValueError("削除するIPv4ルールの番号を指定してください。")
    data = request(path, auth=True)
    before = describe(data, "ipv4")
    if not before["active"] or before["level"] != "advanced" or key not in before.get("advanced_rule_ids", []):
        raise ValueError("有効なIPv4詳細設定の一意なルール番号を確認できません。")
    expected = deepcopy(data)
    del expected["rules"]["advanced"][before["advanced_rule_ids"].index(key)]
    if capture is not None:
        capture.update(endpoint=f"{path}/rule/{key}", method="DELETE", read_path=path,
                       original=snapshot(data), expected=snapshot(expected))
    return dict(kind=DELETE, rule_id=key, status="preview_only", before=before,
                after_proposed=describe(expected, "ipv4"), write_attempted=False, changes_applied=False,
                can_apply=False, write_verified_on_device=False,
                warnings=["管理画面で番号と対象を照合してください。削除で通信が遮断されたり、"
                          "外部からの通信が許可されたりする可能性があります。"])


def execute_delete(request, plan, result):
    result.update(status="write_outcome_uncertain", write_attempted=True, changes_applied=None,
                  write_response_received=False, settings_match=None)
    accepted = False
    try:
        reply = request(plan.path, {}, auth=True, method="DELETE")
        result["write_response_received"] = True
        accepted = _valid_record(reply)
    except RuntimeError:
        pass
    try:
        current = request(plan.read_path, auth=True)
        result["settings_match"] = snapshot(current) == plan.expected
    except (RuntimeError, ValueError, RecursionError):
        pass
    if accepted and result["settings_match"]:
        result.update(status="applied_readback_verified", changes_applied=True)
    else:
        result["warnings"].append("削除結果は不明です。再送せず管理画面で他のルールも確認してください。")
    return result
