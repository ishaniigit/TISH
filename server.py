#!/usr/bin/env python3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
import hashlib
import hmac
import json
import time
import uuid

HOST = "127.0.0.1"
PORT = 8000
MAX_AGE_SECONDS = 300


PARTNERS = {"demo-partner": "demo-secret-change-me"}

BALANCES = {}
IDEMPOTENCY = {}


def json_bytes(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


class TISHHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        
        print("%s - %s" % (self.address_string(), fmt % args))

    def respond(self, status, payload):
        data = json_bytes(payload)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)

    def authenticate(self, body):
        key_id = self.headers.get("X-Key-Id", "")
        timestamp_text = self.headers.get("X-Timestamp", "")
        supplied_signature = self.headers.get("X-Signature", "")

        secret = PARTNERS.get(key_id)
        if secret is None:
            self.respond(401, {"error": "bad_signature"})
            return None

        try:
            timestamp = int(timestamp_text)
        except (TypeError, ValueError):
            self.respond(401, {"error": "stale_timestamp"})
            return None

        
        if int(time.time()) - timestamp > MAX_AGE_SECONDS:
            self.respond(401, {"error": "stale_timestamp"})
            return None

        canonical = (
            self.command.encode("ascii") + b"\n" +
            self.path.encode("utf-8") + b"\n" +
            timestamp_text.encode("ascii") + b"\n" +
            body
        )
        expected = hmac.new(secret.encode("utf-8"), canonical, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, supplied_signature):
            self.respond(401, {"error": "bad_signature"})
            return None
        return key_id

    def do_POST(self):
        length_text = self.headers.get("Content-Length", "0")
        try:
            length = int(length_text)
            if length < 0 or length > 1_000_000:
                raise ValueError
        except ValueError:
            self.respond(400, {"error": "invalid_content_length"})
            return
        body = self.rfile.read(length)

        key_id = self.authenticate(body)
        if key_id is None:
            return

        if urlsplit(self.path).path != "/v1/grants":
            self.respond(404, {"error": "not_found"})
            return

        idempotency_key = self.headers.get("Idempotency-Key")
        if not idempotency_key:
            self.respond(400, {"error": "missing_idempotency_key"})
            return

        try:
            request = json.loads(body.decode("utf-8"))
            user_id = request["user_id"]
            amount = request["amount"]
            reason = request["reason"]
            if not isinstance(user_id, str) or not user_id:
                raise ValueError
            if isinstance(amount, bool) or not isinstance(amount, (int, float)) or amount <= 0:
                raise ValueError
            if not isinstance(reason, str) or not reason:
                raise ValueError
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError, ValueError):
            self.respond(400, {"error": "invalid_grant_body"})
            return

        idem_slot = (key_id, idempotency_key)
        prior = IDEMPOTENCY.get(idem_slot)
        if prior is not None:
            prior_body, prior_status, prior_response = prior
            if prior_body != body:
                self.respond(409, {"error": "idempotency_conflict"})
                return
            self.respond(prior_status, prior_response)
            return

        balance = BALANCES.get(user_id, 0) + amount
        BALANCES[user_id] = balance
        response = {
            "grant_id": str(uuid.uuid4()),
            "user_id": user_id,
            "amount": amount,
            "balance": balance,
            "status": "accepted",
        }
        IDEMPOTENCY[idem_slot] = (body, 201, response)
        self.respond(201, response)

    def do_GET(self):
        body = b""
        key_id = self.authenticate(body)
        if key_id is None:
            return

        parsed = urlsplit(self.path)
        if parsed.path != "/v1/balance":
            self.respond(404, {"error": "not_found"})
            return
        params = parse_qs(parsed.query, keep_blank_values=True)
        user_ids = params.get("user_id", [])
        if len(user_ids) != 1 or not user_ids[0]:
            self.respond(400, {"error": "missing_or_invalid_user_id"})
            return
        user_id = user_ids[0]
        self.respond(200, {"user_id": user_id, "balance": BALANCES.get(user_id, 0)})


if __name__ == "__main__":
    print(f"TISH mock API listening on http://{HOST}:{PORT}")
    print("Demo key: demo-partner (secret is configured in client.py)")
    ThreadingHTTPServer((HOST, PORT), TISHHandler).serve_forever()
