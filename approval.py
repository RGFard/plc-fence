"""Human approval, outside the AI chat.

The fence runs a tiny web page on your Mac: http://127.0.0.1:8765
When a request needs approval, it waits there (and a Mac notification pops up)
until you click Approve or Deny. Claude cannot click it for you.
If nobody answers in time, the request is denied.

The page asks for the approver key once per browser (.fence_secrets/approver_key,
made on first start). Keep that key from the AI: the check token that PLC tools
use can't approve anything, and other local web pages can't click the buttons.

Waiting requests are kept as small files in the `approvals` folder, so it works
even when Claude Desktop runs more than one copy of the fence: whichever copy
owns the page shows every copy's requests.
"""
import asyncio
import hashlib
import hmac
import html
import json
import subprocess
import sys
import time
import uuid
from pathlib import Path
from urllib.parse import parse_qs

import uvicorn
from starlette.applications import Starlette
from starlette.responses import HTMLResponse, RedirectResponse
from starlette.routing import Route

PORT = 8765
FOLDER = Path(__file__).parent / "approvals"


def notify(text):
    if sys.platform == "darwin":  # Mac notification; harmless if it fails
        subprocess.Popen(["osascript", "-e",
                          f'display notification "{text}" with title "PLC fence: approval needed"'],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def read(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


async def ask_person(text, timeout):
    """Wait for a person to approve or deny. Returns 'approved', 'denied' or 'timeout'."""
    FOLDER.mkdir(exist_ok=True)
    path = FOLDER / f"{uuid.uuid4().hex}.json"
    path.write_text(json.dumps({"text": text, "status": "pending", "time": time.time()}))
    notify(f"{text}  Open http://127.0.0.1:{PORT}")
    deadline = time.monotonic() + timeout
    answer = "timeout"
    while time.monotonic() < deadline:
        await asyncio.sleep(0.5)
        item = read(path)
        if item and item["status"] in ("approved", "denied"):
            answer = item["status"]
            break
    item = read(path) or {"text": text}
    item["status"] = answer
    path.write_text(json.dumps(item))  # kept as history for the page
    return answer


STYLE = ("<style>body{font-family:-apple-system,sans-serif;margin:40px}.req{border:2px solid #2563eb;border-radius:8px;"
         "padding:16px;margin:12px 0}form{display:inline}button{font-size:16px;margin:8px 8px 0 0;padding:8px 20px;"
         "border-radius:6px;border:0;color:#fff}.ok{background:#16a34a}.no{background:#dc2626}"
         "input{font-size:16px;padding:6px;width:28em}</style>")
COOKIE = "plc_fence_approver"


def _approver_key():
    import check_server  # the keys live next to the check token
    return check_server.get_key("approver_key")


def _derived(purpose):
    return hmac.new(_approver_key().encode(), purpose.encode(), hashlib.sha256).hexdigest()


def _logged_in(request):
    return hmac.compare_digest(request.cookies.get(COOKIE, ""), _derived("session"))


async def _form(request):
    body = (await request.body()).decode("utf-8", "replace")
    return {k: v[0] for k, v in parse_qs(body).items()}


def _expired(it):
    return it.get("kind") == "check" and time.time() > it.get("expires", 0)


def _login_page(error=""):
    msg = f"<p style='color:#dc2626'>{html.escape(error)}</p>" if error else ""
    return HTMLResponse(
        f"<html><head><title>PLC fence approvals</title>{STYLE}</head><body><h2>Approver key</h2>{msg}"
        "<p>Paste the key from <code>.fence_secrets/approver_key</code> in the plc-fence folder. "
        "Only people approve; never give this key to the AI.</p>"
        "<form method='post' action='/login'><input type='password' name='key' autofocus> "
        "<button class='ok'>Open</button></form></body></html>")


async def login(request):
    given = (await _form(request)).get("key", "").strip()
    if not given or not hmac.compare_digest(given, _approver_key()):
        return _login_page("That key doesn't match.")
    response = RedirectResponse("/", status_code=303)
    response.set_cookie(COOKIE, _derived("session"), httponly=True, samesite="strict")
    return response


async def page(request):
    if not _logged_in(request):
        return _login_page()
    FOLDER.mkdir(exist_ok=True)
    items = [(p.stem, read(p)) for p in sorted(FOLDER.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)]
    items = [(rid, it) for rid, it in items if it]
    csrf = _derived("csrf")
    waiting = "".join(
        f"<div class='req'><b>{html.escape(it['text'])}</b><br>"
        f"<form method='post' action='/answer/{rid}/approved'><input type='hidden' name='csrf' value='{csrf}'>"
        "<button class='ok'>Approve</button></form>"
        f"<form method='post' action='/answer/{rid}/denied'><input type='hidden' name='csrf' value='{csrf}'>"
        "<button class='no'>Deny</button></form></div>"
        for rid, it in items if it["status"] == "pending" and not _expired(it)) or "<p>Nothing waiting.</p>"
    done = "".join(f"<li>{html.escape(it['text'])}: <b>{'expired' if _expired(it) and it['status'] == 'pending' else it['status']}</b></li>"
                   for rid, it in items if it["status"] != "pending" or _expired(it))
    return HTMLResponse(
        f"<html><head><meta http-equiv='refresh' content='2'><title>PLC fence approvals</title>{STYLE}</head>"
        f"<body><h2>Waiting for your approval</h2>{waiting}<h3>Recent decisions</h3><ul>{done}</ul></body></html>")


async def answer(request):
    rid, choice = request.path_params["rid"], request.path_params["choice"]
    form = await _form(request)
    if not _logged_in(request) or not hmac.compare_digest(form.get("csrf", ""), _derived("csrf")):
        return HTMLResponse("Not allowed: open the approval page and log in with the approver key.", status_code=403)
    path = FOLDER / f"{rid}.json"
    item = read(path) if rid.isalnum() and choice in ("approved", "denied") else None
    if item and item["status"] == "pending" and not _expired(item):
        item["status"] = choice
        path.write_text(json.dumps(item))
    return RedirectResponse("/", status_code=303)


from check_server import routes as check_routes  # noqa: E402  (the /check API, same port)

app = Starlette(routes=[Route("/", page),
                        Route("/login", login, methods=["POST"]),
                        Route("/answer/{rid}/{choice}", answer, methods=["POST"]),
                        *check_routes])


async def run_page():
    import check_server
    check_server.check_token()  # make both keys at start, so PLC tools and people can read them right away
    _approver_key()
    # access_log off and no stdout use: stdout belongs to the MCP connection
    config = uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning", access_log=False, lifespan="off")
    try:
        await uvicorn.Server(config).serve()
    except (SystemExit, OSError):
        # Port taken, usually by another copy of the fence. That copy's page
        # shows our requests too, because they share the approvals folder.
        print(f"Approval page already running on port {PORT}; sharing it.", file=sys.stderr)
