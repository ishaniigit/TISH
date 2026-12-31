# TISH API:

A small, runnable example of the partner API described in this exercise. It covers request signing, balance reads, grants, timestamp failures and idempotency.


## 1. Get access

In a real partner setup, ask the TISH team to create a partner credential and give you:

- a `key_id` (sent as `X-Key-Id`); and
- the matching secret (used locally to calculate signatures).

The secret is not sent with requests. Store it in a secret manager or environment variable. Never commit it to source control.

For this local example, the mock server is preconfigured with:

```text
key id: demo-partner
secret: demo-secret-change-me
```

No account or real credential is needed.

## 2. Run the mock API 

You need Python 3.9 or newer. There are no third-party packages.

```bash
python server.py
```

The server listens on `http://127.0.0.1:8000`. Keep this terminal open.

In a second terminal, from this directory, run:

```bash
python client.py
```

The client sends a signed grant, deliberately tampers with a signed body, replays the original idempotent request, and then demonstrates a validly signed idempotency conflict. It also reads the balance.

## 3. What gets signed?

For every request, calculate an HMAC-SHA256 over these exact UTF-8 bytes:

```text
METHOD + "\n" + PATH + "\n" + TIMESTAMP + "\n" + BODY
```

For example, a grant uses:

```text
POST
/v1/grants
<Unix timestamp in seconds>
{"user_id":"user-123","amount":10,"reason":"welcome bonus"}
```

The actual signed message has newline separators and no extra newline at the end. `BODY` is the exact request body sent over HTTP. The example serializes JSON once, signs those bytes, and sends those same bytes.

`PATH` is the request target, including its query string when present. For example, a balance request signs `/v1/balance?user_id=user-123`, not just `/v1/balance`.

Python signing code:

```python
message = f"{method}\n{path}\n{timestamp}\n".encode() + body
signature = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
```

Send these headers:

```text
X-Key-Id: demo-partner
X-Timestamp: <Unix seconds>
X-Signature: <64-character lowercase hex HMAC>
```

Every write also needs an `Idempotency-Key`. Use a fresh, unpredictable value for each distinct operation, and reuse it only when retrying that same operation.

## 4. Make a grant

The client example sends:

```http
POST /v1/grants
Content-Type: application/json
X-Key-Id: demo-partner
X-Timestamp: 179...
X-Signature: ...
Idempotency-Key: grant-user-123-welcome-001

{"user_id":"user-123","amount":10,"reason":"welcome bonus"}
```

A successful response is JSON containing the grant ID, user ID, amount and resulting balance. The mock starts each user's balance at zero.

## 5. Read a balance

`GET /v1/balance?user_id=user-123` returns the current balance. GET requests are signed too, but do not need an `Idempotency-Key`.

The path used in the signature must include the query string exactly as sent. URL-encode query parameter values when they contain characters that need encoding.

## 6. If a request is refused

| Response | Meaning | What to check |
|---|---|---|
| `401 stale_timestamp` | The timestamp is more than 300 seconds old. | Generate a fresh Unix timestamp in seconds immediately before signing and sending. Check the machine clock. Then calculate a new signature because the timestamp is part of the signed message. |
| `401 bad_signature` | The server's HMAC does not match. | Check the key/secret pair, HTTP method, exact path (including query string), timestamp string, newline placement, and exact body bytes. Sign after the final body is ready. Do not parse and re-serialize JSON between signing and sending. |
| `409 idempotency_conflict` | This key was already used with a different request body. | If retrying the same operation, send the original body and the same key. If this is a new operation, generate a new idempotency key. Do not change the body while keeping the old key. |

A retry with the same idempotency key **and the same body** returns the original response; it does not create a second grant. The server checks the signature before idempotency, so a tampered request will normally fail with `bad_signature` first. To see `idempotency_conflict`, sign the changed body correctly and reuse the old key.

## 7. Before integrating

- Keep the secret out of browser code, logs, screenshots and Git.
- Use HTTPS in any real deployment.
- Generate timestamps at send time; avoid reusing old signed requests.
- Persist the idempotency key with the operation you are retrying.
- Treat non-2xx responses as failures and inspect the JSON `error` field.
- This mock keeps balances and idempotency records in memory. Restarting it clears both. A production service needs durable, atomic idempotency storage and authenticated partner-key management.

## Example output

Run `python server.py` in one terminal and `python client.py` in another.

A successful run produces output:

```text
1) Send the signed grant
accepted: HTTP 201 {"grant_id":"...","user_id":"user-123","amount":10,"balance":10,"status":"accepted"}

2) Change the body after signing (signature is now wrong)
tampered: HTTP 401 {"error":"bad_signature"}

3) Replay the original body with the same Idempotency-Key
replay: HTTP 201 {"grant_id":"...","user_id":"user-123","amount":10,"balance":10,"status":"accepted"}

4) Sign a different body but reuse that Idempotency-Key
conflict: HTTP 409 {"error":"idempotency_conflict"}

5) Read the balance
balance: HTTP 200 {"user_id":"user-123","balance":10}
```

The replay returns the original grant response, including the same grant ID. The balance remains 10, confirming that the grant was not processed twice.

## Files

- `server.py` — local HTTP mock with HMAC, timestamp and idempotency checks.
- `client.py` — working signed client and demonstration sequence.
- `README.md` — this guide.

No real TISH credentials, user records or personal data are included.

## 8. Five questions that come up in week one

These are the questions I would expect after a partner starts integrating. Each answer is paired with a concrete documentation change, rather than leaving the answer buried in a support thread.

### 1. Does the signature include the query string?

**Answer:** Yes. Sign the exact request path sent on the wire, including the query string. For a balance lookup, `/v1/balance?user_id=user-123` is different from `/v1/balance`. Keep the parameter order and encoding consistent between signing and sending.

**Docs change:** Add a short “canonical request” reference with examples for paths with query parameters, URL-encoding, and multiple query parameters.

### 2. Can I reuse an idempotency key after a timeout?

**Answer:** Yes, if you are retrying the exact same operation. Re-send the same key and the same body. If the first request reached the server, the original response is returned; if it did not, the server can process it. Do not create a new key just because the client did not receive the response.

**Docs change:** Add a retry decision table covering timeout, connection reset, 5xx response and client retry. Include a short example showing the key stored alongside the pending operation.

### 3. What if I need to correct the amount after sending a grant?

**Answer:** Do not reuse the original idempotency key with an edited body. That is a different request and returns `409 idempotency_conflict`. The API details in this exercise do not define a reversal or adjustment endpoint, so do not assume one exists. Ask the TISH API team which supported correction flow to use.

**Docs change:** Add a “correcting a grant” section that documents the supported reversal/adjustment flow once that API exists, and explicitly states whether grants can be reversed.

### 4. Is the 300-second timestamp window measured from when I start building the request?

**Answer:** It is a freshness check against the timestamp in the request. Generate the timestamp as close as possible to sending, then sign and send without queueing the signed request for later. If the machine clock is wrong, a legitimate request can be rejected as stale.

**Docs change:** Add a clock-synchronisation note and examples in the languages the API officially supports. Clarify the server's policy for timestamps that are far in the future; the exercise only specifies rejection of timestamps more than 300 seconds old.

### 5. Can I safely retry a grant if I get `401 bad_signature`?

**Answer:** Fix the signing problem first. Check the secret, method, path, timestamp and exact body bytes. Then create a fresh timestamp and signature and retry using the same idempotency key and unchanged body. A changed body is not a safe retry.

**Docs change:** Add a signing troubleshooting checklist and a copy-paste diagnostic example that prints the canonical message in escaped form, but never prints the secret or full signature in production logs.

## Development and tool disclosure

ChatGPT was used to assist with the initial drafting and review of the README documentation. The content was reviewed and refined to ensure clarity, accuracy, and alignment with the project requirements.

