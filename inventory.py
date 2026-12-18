"""Explicit allowlist of read-only administration panels."""
import json
import re
from collections import Counter
from pathlib import Path

CATALOG=json.loads(Path(__file__).with_name("read_catalog.json").read_text(encoding="utf-8"))
CATEGORIES=tuple(dict.fromkeys(e["category"] for e in CATALOG.values()))
PRIVATE=re.compile(r"password|passwd|passphrase|secret|token|credential|macaddress|username|pre.?shared|\bpin\b|wifikey|privatekey|publickey|psk|ssid(?:name)?$|host(?:name)?$|url|linklocal|e.?mail|serial|phone",re.I)
SAFE_KEY=re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,45}$")
SAFE_ENUMS=frozenset("udp tcp both enabled disabled yes no connected disconnected auto manual always never high medium low bridge router up down on off ipv4 ipv6 allow block 2.4g 5g 6g".split())

def list_reads(category=None):
    if category is not None and category not in CATEGORIES:
        raise ValueError("カテゴリが見つかりません。")
    return {"categories":dict(Counter(x["category"] for x in CATALOG.values())),
            "operations":[{"name":n,"category":x["category"]} for n,x in CATALOG.items()
                          if category is None or x["category"]==category]}

def summarize_value(v,depth=0):
    if depth>5: return {"truncated":True}
    if type(v) is bool or v is None:return v
    if type(v) in (int,float):return {"type":"number"}
    if isinstance(v,str):return v if v.lower() in SAFE_ENUMS else {"type":"text"}
    if isinstance(v,list):
        return {"count":len(v),"sample_shape":summarize_value(v[0],depth+1) if v else None}
    if isinstance(v,dict):
        return {k:summarize_value(x,depth+1) for k,x in list(v.items())[:80]
                if isinstance(k,str) and SAFE_KEY.fullmatch(k) and not PRIVATE.search(k)}
    return {"type":"other"}

def read_panel(request, operation):
    if operation not in CATALOG:
        raise ValueError("許可された読み取り操作名だけ指定できます。")
    data=request(CATALOG[operation]["path"],auth=True,allow_list=True)
    return {"operation":operation,"category":CATALOG[operation]["category"],
            "settings":summarize_value(data),"changes_applied":False,
            "note":"自由入力の文字列・数値は伏せ、真偽値・既知の状態・配列件数のみ表示。設定変更は行いません。"}
