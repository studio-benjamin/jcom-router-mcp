"""Read shared Wi-Fi channel counts. A new measurement needs one explicit approval."""
from collections import Counter
import time

from state_snapshot import snapshot
from wireless import interfaces

ACTION = "measure_wifi_channels"
MAX_DELAY = 10


def read(request, index, band):
    rows = request(f"/wifi/{index}/scanResult", auth=True, allow_list=True, require_ok=True)
    if not isinstance(rows, list):
        raise ValueError("測定結果が未取得です。")
    counts = Counter()
    for row in rows:
        channel = row.get("channel") if isinstance(row, dict) else None
        if type(channel) is not int or not 1 <= channel <= 233:
            raise ValueError("チャネル情報を確認できません。")
        counts[channel] += 1
    return {"interface_id": index, "band": band, "entry_count": len(rows),
            "channel_counts": [{"channel": k, "count": counts[k]} for k in sorted(counts)],
            "freshness_verified": False}


def preview(request, path, change, capture):
    index = change.get("interface_id")
    if set(change) != {"kind", "interface_id"} or type(index) is not int or index not in range(3):
        raise ValueError("測定する無線インターフェース番号だけを指定してください。")
    bands = interfaces(request(path, auth=True))
    if index >= len(bands):
        raise ValueError("対象の帯域がありません。")
    base = f"/wifi/{index}"
    radio = request(base + "/radio", auth=True)
    if not isinstance(radio, dict) or radio.get("active") is not True:
        raise ValueError("有効な無線インターフェースを確認できません。")
    if capture is not None:
        capture.update(endpoint=base + "/scan", original=snapshot([bands, radio]))
    return {"kind": ACTION, "interface_id": index, "band": bands[index], "status": "preview_only",
            "write_attempted": False, "changes_applied": False, "can_apply": False,
            "write_verified_on_device": False, "measurement_requested": False,
            "warnings": ["測定中は無線通信に影響する可能性があります。共有結果と今回の要求の対応は確認できません。"]}


def execute(request, plan, result):
    result.update(status="measurement_uncertain", write_attempted=True, measurement_requested=True,
                  write_response_received=False)
    result["warnings"].append("結果不明時は再送せず、共有結果の照会だけを行ってください。")
    try:
        reply = request(plan.path, {}, auth=True, method="POST")
        result["write_response_received"] = True
        if not isinstance(reply, dict) or "error" in reply:
            return result
        if reply.get("scanRejected") is True:
            result["status"] = "measurement_rejected"
            return result
        delay = reply.get("retryAfter")
        if (reply.get("scanRejected", False) is not False or type(delay) is not int
                or not 0 <= delay <= MAX_DELAY):
            return result
        time.sleep(delay)
        result["shared_result"] = read(request, result["interface_id"], result["band"])
        result["status"] = "shared_result_received"
    except (RuntimeError, ValueError):
        pass
    return result
