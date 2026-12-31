#!/usr/bin/env python3
"""Signed example client and end-to-end demonstration. Python standard library only."""
import hashlib
import hmac
import json
import time
import urllib.error
import urllib.request
from urllib.parse import quote

BASE_URL = "http://127.0.0.1:8000"
KEY_ID = "demo-partner"
SECRET = "demo-secret-change-me"  # Fake local-only secret; never commit real secrets.


def compact_json(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def signed_headers(method, path, body, idempotency_key=None):
    timestamp = str(int(time.time()))
    canonical = (
        method.encode("ascii") + b"\n" +
        path.encode("utf-8") + b"\n" +
        timestamp.encode("ascii") + b"\n" +
        body
    )
    signature = hmac.new(SECRET.encode("utf-8"), canonical, hashlib.sha256).hexdigest()
    headers = {
        "X-Key-Id": KEY_ID,
        "X-Timestamp": timestamp,
        "X-Signature": signature,
        "Content-Type": "application/json",
    }
    if idempotency_key is not None:
        headers["Idempotency-Key"] = idempotency_key
    return headers


def send(method, path, body=b"", idempotency_key=None):
    headers = signed_headers(method, path, body, idempotency_key)
    request = urllib.request.Request(
        BASE_URL + path,
        data=body if method in ("POST", "PUT", "PATCH") else None,
        headers=headers,
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=3) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read().decode("utf-8"))


def show(label, result):
    status, payload = result
    print(f"{label}: HTTP {status} {json.dumps(payload, separators=(',', ':'))}")


def main():
    path = "/v1/grants"
    idem = "demo-grant-user-123-001"
    original = compact_json({
        "user_id": "user-123",
        "amount": 10,
        "reason": "welcome bonus",
    })

    print("1) Send the signed grant")
    show("accepted", send("POST", path, original, idem))

    print("\n2) Change the body after signing (signature is now wrong)")
    # Build headers for the original body, then deliberately send different bytes.
    headers = signed_headers("POST", path, original, idem)
    tampered = compact_json({
        "user_id": "user-123",
        "amount": 100,
        "reason": "welcome bonus",
    })
    request = urllib.request.Request(
        BASE_URL + path, data=tampered, headers=headers, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=3) as response:
            result = (response.status, json.loads(response.read().decode("utf-8")))
    except urllib.error.HTTPError as error:
        result = (error.code, json.loads(error.read().decode("utf-8")))
    show("tampered", result)

    print("\n3) Replay the original body with the same Idempotency-Key")
    show("replay", send("POST", path, original, idem))

    print("\n4) Sign a different body but reuse that Idempotency-Key")
    conflict = compact_json({
        "user_id": "user-123",
        "amount": 5,
        "reason": "second grant",
    })
    show("conflict", send("POST", path, conflict, idem))

    print("\n5) Read the balance")
    balance_path = "/v1/balance?user_id=" + quote("user-123", safe="")
    show("balance", send("GET", balance_path))


if __name__ == "__main__":
    main()
