"""Human approval, outside the AI chat.

The fence runs a tiny web page on your Mac: http://127.0.0.1:8765
When a request needs approval, it waits there (and a Mac notification pops up)
until you click Approve or Deny. Claude cannot click it for you.
If nobody answers in time, the request is denied.

Waiting requests are kept as small files in the `approvals` folder, so it works
even when Claude Desktop runs more than one copy of the fence: whichever copy
owns the page shows every copy's requests.
"""
import asyncio
import html
import json
import subprocess
import sys
import time
import uuid
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.responses import HTMLResponse, RedirectResponse
from starlette.routing import Route

PORT = 8765
FOLDER = Path(__file__).parent / "approvals"


def _notify(text):
    if sys.platform == "darwin":  # Mac notification; harmless if it fails
        subprocess.Popen(["osascript", "-e",
                          f'display notification "{text}" with title "PLC fence: approval needed"'],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _read(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


async def ask_person(text, timeout):
    """Wait for a person to approve or deny. Returns 'approved', 'denied' or 'timeout'."""
    FOLDER.mkdir(exist_ok=True)
    path = FOLDER / f"{uuid.uuid4().hex}.json"
    path.write_text(json.dumps({"text": text, "status": "pending", "time": time.time()}))
    _notify(f"{text}  Open http://127.0.0.1:{PORT}")
    deadline = time.monotonic() + timeout
    answer = "timeout"
    while time.monotonic() < deadline:
        await asyncio.sleep(0.5)
        item = _read(path)
        if item and item["status"] in ("approved", "denied"):
            answer = item["status"]
            break
    item = _read(path) or {"text": text}
    item["status"] = answer
    path.write_text(json.dumps(item))  # kept as history for the page
    return answer


async def page(request):
    FOLDER.mkdir(exist_ok=True)
    items = [(p.stem, _read(p)) for p in sorted(FOLDER.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)]
    items = [(rid, it) for rid, it in items if it]
    waiting = "".join(
        f"<div class='req'><b>{html.escape(it['text'])}</b><br>"
        f"<form method='post' action='/answer/{rid}/approved'><button class='ok'>Approve</button></form>"
        f"<form method='post' action='/answer/{rid}/denied'><button class='no'>Deny</button></form></div>"
        for rid, it in items if it["status"] == "pending") or "<p>Nothing waiting.</p>"
    done = "".join(f"<li>{html.escape(it['text'])}: <b>{it['status']}</b></li>"
                   for rid, it in items if it["status"] != "pending")
    return HTMLResponse(
        "<html><head><meta http-equiv='refresh' content='2'><title>PLC fence approvals</title>"
        "<style>body{font-family:-apple-system,sans-serif;margin:40px}.req{border:2px solid #2563eb;border-radius:8px;"
        "padding:16px;margin:12px 0}form{display:inline}button{font-size:16px;margin:8px 8px 0 0;padding:8px 20px;"
        "border-radius:6px;border:0;color:#fff}.ok{background:#16a34a}.no{background:#dc2626}</style></head>"
        f"<body><h2>Waiting for your approval</h2>{waiting}<h3>Recent decisions</h3><ul>{done}</ul></body></html>")


async def answer(request):
    rid, choice = request.path_params["rid"], request.path_params["choice"]
    path = FOLDER / f"{rid}.json"
    item = _read(path) if rid.isalnum() and choice in ("approved", "denied") else None
    if item and item["status"] == "pending":
        item["status"] = choice
        path.write_text(json.dumps(item))
    return RedirectResponse("/", status_code=303)


app = Starlette(routes=[Route("/", page),
                        Route("/answer/{rid}/{choice}", answer, methods=["POST"])])


async def run_page():
    # access_log off and no stdout use: stdout belongs to the MCP connection
    config = uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning", access_log=False, lifespan="off")
    try:
        await uvicorn.Server(config).serve()
    except (SystemExit, OSError):
        # Port taken, usually by another copy of the fence. That copy's page
        # shows our requests too, because they share the approvals folder.
        print(f"Approval page already running on port {PORT}; sharing it.", file=sys.stderr)
