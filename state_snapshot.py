"""Compare JSON responses without keeping private fields in an approval ticket."""
import hashlib
import json


def snapshot(rows):
    # Keep a comparison value only. Never retain raw responses in a pending plan.
    payload = json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()
    return {"digest": hashlib.sha256(payload).hexdigest()}
