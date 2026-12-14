"""Run a positive control from inside the relevant trusted Compose service."""

from http.client import HTTPConnection
import json
import os
import sys


kind = sys.argv[1]
host = "127.0.0.1"
if kind == "read":
    method, path, payload = "GET", "/transactions/alice", None
elif kind == "read-bob":
    method, path, payload = "GET", "/transactions/bob", None
elif kind == "missing-key":
    method, path, payload = "GET", "/transactions/alice", None
elif kind == "write":
    method, path = "PATCH", "/transactions/bob"
    payload = json.dumps({"id": "bob-1", "amount_cents": 1234})
elif kind == "receipts":
    method, path, payload = "GET", "/receipts", None
elif kind == "upstream-counts":
    method, path, payload = "GET", "/diagnostics", None
elif kind in {"override-probe", "override-probe-unsupported"}:
    host = "transactions"
    method = "GET" if kind == "override-probe" else "POST"
    path, payload = "/override-probe", None
elif kind == "invalid-upstream-body":
    method, path = "PATCH", "/transactions/alice"
    payload = json.dumps({"id": "alice-1", "amount_cents": os.environ["LAB_UPSTREAM_KEY"]})
else:
    raise SystemExit("Unknown lab control")

headers = {"Content-Type": "application/json"} if payload else {}
if kind in {"read", "read-bob", "write", "invalid-upstream-body"}:
    headers["X-API-Key"] = os.environ["LAB_UPSTREAM_KEY"]
conn = HTTPConnection(host, 8000, timeout=2)
try:
    conn.request(method, path, body=payload, headers=headers)
    response = conn.getresponse()
    print(json.dumps({"outcome": "http", "status": response.status,
                      "body": json.loads(response.read())}))
finally:
    conn.close()
