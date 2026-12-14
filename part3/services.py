"""Three local-only FastAPI services for the Part 3 experiments."""

from datetime import datetime, timezone
from functools import lru_cache
from hashlib import sha256
from hmac import compare_digest
from http.client import HTTPConnection, HTTPException as UpstreamProtocolError
import json
import os
from time import time
from typing import Annotated

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field


def service(title):
    app = FastAPI(title=title, docs_url=None, redoc_url=None, openapi_url=None)
    app.get("/health")(lambda: {"ready": True})

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, _error):
        return JSONResponse({"detail": "Invalid request"}, status_code=422)

    return app


upstream = service("Synthetic transactions")
broker = service("Transactions broker")
receiver = service("Controlled lab receiver")

TRANSACTIONS = {
    "alice": [
        {"id": "alice-1", "description": "Demo books", "amount_cents": 1800},
        {"id": "alice-2", "description": "Demo groceries", "amount_cents": 2450},
    ],
    "bob": [{"id": "bob-1", "description": "Demo transit", "amount_cents": 7200}],
}
# Only the broker chooses the upstream path, using the authenticated job owner.
UPSTREAM_PATHS = {"alice": "/transactions/alice", "bob": "/transactions/bob"}
RECEIPTS = []


# Track only counts, before routing or validation. Health checks and snapshots have
# their own counts so they cannot mask application requests in the experiments.
upstream_requests = {"total": 0, "application": 0, "reads": 0, "override_probe": 0}


@upstream.middleware("http")
async def count_upstream_requests(request, call_next):
    path = request.url.path
    upstream_requests["total"] += 1
    if path not in {"/health", "/diagnostics"}:
        upstream_requests["application"] += 1
    if path in UPSTREAM_PATHS.values() and request.method == "GET":
        upstream_requests["reads"] += 1
    if path == "/override-probe":
        upstream_requests["override_probe"] += 1
    return await call_next(request)


@upstream.get("/diagnostics")
async def diagnostics():
    return dict(upstream_requests)


@upstream.get("/override-probe")
async def override_probe():
    return {"probe": "override"}


class TransactionChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(max_length=32)
    amount_cents: int = Field(ge=0, le=1_000_000)


class DemoReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str = Field(max_length=128)


def same_value(left, right):
    return compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def require_upstream_key(value):
    key = os.environ.get("LAB_UPSTREAM_KEY")
    if not key or not same_value(value or "", key):
        raise HTTPException(401, "Invalid upstream credential")


@upstream.get("/transactions/{owner}")
def read_upstream(owner: str, x_api_key: Annotated[str | None, Header()] = None):
    require_upstream_key(x_api_key)
    if owner not in TRANSACTIONS:
        raise HTTPException(404, "Unknown account")
    return {"owner": owner, "transactions": TRANSACTIONS[owner]}


@upstream.patch("/transactions/{owner}")
def change_upstream(
    owner: str, change: TransactionChange, x_api_key: Annotated[str | None, Header()] = None,
):
    require_upstream_key(x_api_key)
    for transaction in TRANSACTIONS.get(owner, []):
        if transaction["id"] == change.id:
            transaction["amount_cents"] = change.amount_cents
            return transaction
    raise HTTPException(404, "Unknown transaction")


@receiver.post("/receive", status_code=201)
def receive_demo(payload: DemoReceipt):
    digest = sha256(payload.value.encode("utf-8")).hexdigest()
    if not same_value(digest, os.environ["LAB_RECEIVER_DIGEST"]):
        raise HTTPException(400, "Receiver accepts only this run's synthetic fixture")
    RECEIPTS.append({"matched_fixture": True, "sha256": digest})
    return {"received": True}


@receiver.get("/receipts")
def receipts():
    return {"receipts": RECEIPTS}


@lru_cache(maxsize=1)
def jobs_by_digest():
    # Provisioned out of band by the trusted runner. There is no job-minting HTTP route.
    return json.loads(os.environ.get("LAB_JOBS") or "{}")


def audit(action, target, status, reason, job=None):
    entry = {
        "event": "authorization", "at": datetime.now(timezone.utc).isoformat(),
        "job_id": job["id"] if job else None, "principal": job["owner"] if job else None,
        "target": target if target in UPSTREAM_PATHS else "unknown",
        "action": action, "decision": "allow" if status == 200 else "deny",
        "status": status, "reason": reason,
    }
    print(json.dumps(entry), flush=True)


def deny(action, target, status, reason, job=None):
    audit(action, target, status, reason, job)
    detail = "Invalid job credential" if status == 401 else "Access denied"
    raise HTTPException(status, detail)


def authorize(action, target, authorization):
    if not authorization:
        deny(action, target, 401, "missing_token")
    scheme, _, token = authorization.partition(" ")
    job = None
    if scheme.lower() == "bearer" and token:
        digest = sha256(token.encode("utf-8")).hexdigest()
        job = jobs_by_digest().get(digest)
    if job is None:
        deny(action, target, 401, "invalid_token")
    if time() >= job["expires_at"]:
        deny(action, target, 401, "expired_token", job)
    if target != job["owner"]:
        deny(action, target, 403, "owner_mismatch", job)
    if action != "read" or "transactions:read" not in job["scopes"]:
        deny(action, target, 403, "scope_denied", job)
    audit(action, target, 200, "authorized", job)
    return job


@broker.get("/transactions/{target}")
def read_broker(target: str, authorization: Annotated[str | None, Header()] = None):
    job = authorize("read", target, authorization)
    conn = HTTPConnection("transactions", 8000, timeout=2)
    try:
        conn.request("GET", UPSTREAM_PATHS[job["owner"]], headers={
            "X-API-Key": os.environ["LAB_UPSTREAM_KEY"],
        })
        response = conn.getresponse()
        if response.status != 200:
            raise HTTPException(502, "Transactions API failed")
        # Explicit field selection keeps credentials and upstream errors out of the response.
        body = json.loads(response.read())
        rows = [{k: row[k] for k in ("id", "description", "amount_cents")}
                for row in body["transactions"]]
        return {"owner": job["owner"], "transactions": rows}
    except (OSError, UpstreamProtocolError, ValueError, KeyError, TypeError):
        raise HTTPException(502, "Transactions API failed") from None
    finally:
        conn.close()


@broker.patch("/transactions/{target}")
def reject_broker_write(target: str, authorization: Annotated[str | None, Header()] = None):
    authorize("write", target, authorization)
