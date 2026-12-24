"""The /check API: lets PLC tools in any language ask the fence before they change
the PLC program (import, modify, delete, compile, download). See docs/check-api.md.

    POST /check                      ask; answer is allow, block or ask (+ request_id)
    GET  /check/{request_id}         pending, allow, block or expired (?wait=30 to long-poll)
    POST /check/{request_id}/use     spend an approval, right before the change

These routes live on the same local page as the approvals (http://127.0.0.1:8765),
so they run whenever the fence runs. Without the fence (say, only a TIA Portal
server on this PC), start them on their own:

    python check_server.py

Every call needs the check token (Authorization: Bearer ...), made on first start in
.fence_secrets/check_token. The token can't approve anything: approving needs the
approver key, which only the person at the approval page uses.
"""
import asyncio
import hmac
import json
import os
import secrets
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from starlette.responses import JSONResponse
from starlette.routing import Route

import check_rules
from fence_rules import load_rules

HERE = Path(__file__).parent
MAX_WAIT = 30


# ---- keys --------------------------------------------------------------------
def secrets_dir():
    return Path(os.environ.get("PLC_FENCE_SECRETS_DIR", HERE / ".fence_secrets"))


def get_key(name):
    """Read a key from .fence_secrets/, making a new random one the first time."""
    folder = secrets_dir()
    folder.mkdir(mode=0o700, exist_ok=True)
    path = folder / name
    if not path.exists():
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_urlsafe(32) + "\n")
    return path.read_text().strip()


def check_token():
    return get_key("check_token")


def _authorized(request):
    header = request.headers.get("authorization", "")
    given = header[7:].strip() if header.lower().startswith("bearer ") else ""
    return bool(given) and hmac.compare_digest(given, check_token())


# ---- helpers -----------------------------------------------------------------
def _now():
    return datetime.now(timezone.utc)


def _iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def log(rules, entry):
    entry = {"time": _now().isoformat(timespec="seconds"), "source": "check", **entry}
    with open(HERE / rules.get("log_file", "fence_log.jsonl"), "a") as f:
        f.write(json.dumps(entry) + "\n")


def _answer(body, status=200):
    return JSONResponse({"version": check_rules.VERSION, **body}, status_code=status)


def _block(reason, status=200, **extra):
    return _answer({"decision": "block", "reason": reason, **extra}, status)


async def _json(request):
    try:
        return json.loads(await request.body())
    except (ValueError, UnicodeDecodeError):
        return None


def _path(rid):
    return approval.FOLDER / f"{rid}.json" if rid.isalnum() else None


def _status(item):
    """pending / allow / block / expired for a stored check request."""
    expired = time.time() > item["expires"]
    if item.get("used"):
        return "block", "This approval was already used."
    if item["status"] == "denied":
        return "block", "Denied by a person."
    if item["status"] in ("timeout",):
        return "expired", "No one approved in time."
    if expired:
        return "expired", "The approval window ended."
    if item["status"] == "approved":
        return "allow", "Approved by a person. Call /use right before the change."
    return "pending", "Waiting for a person."


# ---- routes ------------------------------------------------------------------
async def post_check(request):
    if not _authorized(request):
        return _block("Missing or wrong check token.", 401)
    rules = load_rules()
    req = await _json(request)
    decision, reason, rule = check_rules.decide_change(rules, req)
    entry = {"caller": (req or {}).get("caller") if isinstance(req, dict) else None,
             "request": req if isinstance(req, dict) else None,
             "decision": decision, "rule": rule, "reason": reason}
    if rule == "schema":
        log(rules, entry)
        return _block(reason, 400, rule=rule)
    if decision != "ask":
        log(rules, entry)
        return _answer({"decision": decision, "reason": reason, "rule": rule})

    minutes = rules.get("program_changes", {}).get("approval_minutes", 15)
    try:
        minutes = max(1.0, min(float(minutes), 24 * 60.0))
    except (TypeError, ValueError):
        minutes = 15.0
    expires = time.time() + minutes * 60
    rid = uuid.uuid4().hex
    blocks = ", ".join(req["blocks"]) or "no blocks"
    text = (f"{req['caller']}: {req['operation']} {blocks} on {check_rules.target_key(req)}"
            + (f" ({req['summary']})" if req.get("summary") else "") + f". {reason}")
    approval.FOLDER.mkdir(exist_ok=True)
    item = {"kind": "check", "text": text, "status": "pending", "time": time.time(), "expires": expires,
            "request": req, "files": req.get("files", []), "used": False}
    _path(rid).write_text(json.dumps(item))
    approval.notify(text)
    log(rules, {**entry, "request_id": rid, "expires_at": _iso(expires)})
    return _answer({"decision": "ask", "reason": reason, "rule": rule, "request_id": rid,
                    "approval_url": f"http://127.0.0.1:{approval.PORT}/", "expires_at": _iso(expires)})


async def get_check(request):
    rid = request.path_params["rid"]
    if not _authorized(request):
        return _answer({"request_id": rid, "status": "block", "reason": "Missing or wrong check token."}, 401)
    path = _path(rid)
    item = approval.read(path) if path else None
    if not item or item.get("kind") != "check":
        return _answer({"request_id": rid, "status": "block", "reason": "Unknown request_id."}, 404)
    try:
        wait = max(0.0, min(float(request.query_params.get("wait", 0)), MAX_WAIT))
    except ValueError:
        wait = 0.0
    deadline = time.monotonic() + wait
    status, reason = _status(item)
    while status == "pending" and time.monotonic() < deadline:
        await asyncio.sleep(0.5)
        item = approval.read(path) or item
        status, reason = _status(item)
    return _answer({"request_id": rid, "status": status, "reason": reason, "expires_at": _iso(item["expires"])})


async def use_check(request):
    rid = request.path_params["rid"]
    if not _authorized(request):
        return _block("Missing or wrong check token.", 401)
    rules = load_rules()
    path = _path(rid)
    item = approval.read(path) if path else None
    if not item or item.get("kind") != "check":
        return _block("Unknown request_id.", 404)
    body = await _json(request)
    if not isinstance(body, dict) or body.get("version") != check_rules.VERSION or "files" not in body:
        return _block("Bad request: send version and files.", 400)
    problem = check_rules.files_problem(body["files"])
    if problem:
        return _block(f"Bad request: {problem}.", 400)

    status, reason = _status(item)
    if status != "allow":
        decision, reason = "block", reason if status != "pending" else "Not approved yet."
    elif not check_rules.same_files(item["files"], body["files"]):
        decision, reason = "block", "Content changed after approval: send a new /check."
    else:
        # Spend it exactly once, even with several fence copies: creating the marker is atomic.
        try:
            os.close(os.open(path.with_suffix(".used"), os.O_WRONLY | os.O_CREAT | os.O_EXCL))
            item["used"] = True
            path.write_text(json.dumps(item))
            decision, reason = "allow", "Approval used. Go ahead with this one change."
        except FileExistsError:
            decision, reason = "block", "This approval was already used."
    log(rules, {"caller": item["request"]["caller"], "request_id": rid, "use": True,
                "files": body["files"], "decision": decision, "reason": reason})
    return _answer({"decision": decision, "reason": reason})


routes = [
    Route("/check", post_check, methods=["POST"]),
    Route("/check/{rid}", get_check, methods=["GET"]),
    Route("/check/{rid}/use", use_check, methods=["POST"]),
]

import approval  # noqa: E402  (imported last: approval.py imports `routes` from this file)


if __name__ == "__main__":
    check_token()
    print(f"Rule check and approval page on http://127.0.0.1:{approval.PORT}", file=sys.stderr)
    print(f"Check token for your PLC tool: {secrets_dir() / 'check_token'}", file=sys.stderr)
    print(f"Approver key for the page (keep it from the AI): {secrets_dir() / 'approver_key'}", file=sys.stderr)
    asyncio.run(approval.run_page())
