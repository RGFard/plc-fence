"""Tests for the /check API (program changes): the rules alone, then the real
HTTP server and the CLI on a free local port. No PLC needed.

    python tests/test_check.py      (or: pytest tests)
"""
import copy
import hashlib
import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

os.environ["PLC_FENCE_NO_LOCAL"] = "1"
TMP = Path(tempfile.mkdtemp(prefix="plc-fence-check-"))
os.environ["PLC_FENCE_SECRETS_DIR"] = str(TMP / "secrets")
sys.path.insert(0, str(Path(__file__).parent.parent))

import uvicorn  # noqa: E402

import approval  # noqa: E402
import check_cli  # noqa: E402
import check_server  # noqa: E402
from check_rules import decide_change  # noqa: E402
from fence_rules import load_rules  # noqa: E402

BASE_RULES = load_rules()
RULES = copy.deepcopy(BASE_RULES)
RULES["program_changes"]["test_targets"] = {"Line3_test/PLC_1": "192.168.0.10", "Bench/PLC_9": ""}
RULES["log_file"] = str(TMP / "log.jsonl")

H1 = hashlib.sha256(b"FUNCTION_BLOCK FB_Pump v1").hexdigest()
H2 = hashlib.sha256(b"FUNCTION_BLOCK FB_Pump v2").hexdigest()


def req(**changes):
    r = {"version": "1", "caller": "test-server", "tool_name": "import_block", "operation": "import",
         "target_plc": {"project": "Line3_test", "cpu": "PLC_1", "address": "192.168.0.10"},
         "blocks": ["FB_Pump"], "files": [{"path": "FB_Pump.scl", "sha256": H1}],
         "safety_blocks": False, "live_download": False}
    r.update(changes)
    return r


def decision(r, rules=RULES):
    return decide_change(rules, r)[0]


# ---- rules only --------------------------------------------------------------
def test_default_rules_block_every_target():
    # out of the box nothing is a test target: real PLC programs are hands off
    assert decision(req(), BASE_RULES) == "block"


def test_operations():
    assert decision(req(operation="import")) == "ask"
    assert decision(req(operation="modify")) == "ask"
    assert decision(req(operation="delete")) == "ask"
    assert decision(req(operation="download")) == "ask"
    assert decision(req(operation="compile", blocks=[])) == "allow"


def test_safety_blocks_and_live_download_block():
    assert decision(req(safety_blocks=True)) == "block"
    assert decision(req(operation="download", live_download=True)) == "block"
    # the strictest rule wins, even for an allowed operation
    assert decision(req(operation="compile", safety_blocks=True)) == "block"


def test_unknown_is_never_no():
    assert decision(req(operation="compile", safety_blocks="unknown")) == "ask"
    assert decision(req(operation="compile", live_download="unknown")) == "ask"
    strict = copy.deepcopy(RULES)
    strict["program_changes"]["unknown"] = "block"
    assert decision(req(safety_blocks="unknown"), strict) == "block"
    sloppy = copy.deepcopy(RULES)
    sloppy["program_changes"]["unknown"] = "allow"  # not allowed: treated as ask
    assert decision(req(operation="compile", safety_blocks="unknown"), sloppy) == "ask"


def test_target_and_address():
    assert decision(req(target_plc={"project": "Line3", "cpu": "PLC_1"})) == "block"  # not listed
    assert decision(req(target_plc={"project": "Line3_test", "cpu": "PLC_1", "address": "10.0.0.7"})) == "block"
    assert decision(req(target_plc={"project": "Line3_test", "cpu": "PLC_1"})) == "block"  # address missing
    assert decision(req(target_plc={"project": "Bench", "cpu": "PLC_9"})) == "ask"  # "" = no address check


def test_bad_requests_block():
    assert decision(req(version="2")) == "block"
    assert decision(req(operation="format_cpu")) == "block"
    assert decision(req(safety_blocks="maybe")) == "block"
    assert decision(req(files=[{"path": "x", "sha256": "abc"}])) == "block"
    assert decision(req(surprise=1)) == "block"
    bad = req()
    del bad["live_download"]
    assert decision(bad) == "block"
    assert decision("not json") == "block"


def test_revoke_blocks_program_changes():
    revoked = {**RULES, "revoke_ai_access": True}
    assert decision(req(operation="compile", blocks=[]), revoked) == "block"


def test_bad_rule_values_block():
    odd = copy.deepcopy(RULES)
    odd["program_changes"]["import"] = "sure"
    assert decision(req(), odd) == "block"
    assert decision(req(), {k: v for k, v in RULES.items() if k != "program_changes"}) == "block"


# ---- the real server ---------------------------------------------------------
class Fence:
    """The approval page + /check API on a free port, with test rules and folders."""

    def __enter__(self):
        approval.FOLDER = TMP / "approvals"
        check_server.load_rules = lambda: RULES
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.base = f"http://127.0.0.1:{self.port}"
        config = uvicorn.Config(approval.app, host="127.0.0.1", port=self.port, log_level="warning", lifespan="off")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        while not self.server.started:
            time.sleep(0.05)
        return self

    def __exit__(self, *exc):
        self.server.should_exit = True
        self.thread.join(5)

    def http(self, method, path, body=None, token=None, cookie=None, form=None):
        headers = {}
        token = check_server.check_token() if token is None else token
        if token:
            headers["Authorization"] = f"Bearer {token}"
        data = None
        if body is not None:
            data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
        if form is not None:
            data = "&".join(f"{k}={v}" for k, v in form.items()).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        if cookie:
            headers["Cookie"] = cookie
        request = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        opener = urllib.request.build_opener(NoRedirect)
        try:
            with opener.open(request, timeout=10) as r:
                return r.status, r.read().decode(), r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(), e.headers

    def json(self, *a, **kw):
        status, text, _ = self.http(*a, **kw)
        return status, json.loads(text)

    def approver_cookie(self):
        status, _, headers = self.http("POST", "/login", token="", form={"key": check_server.get_key("approver_key")})
        assert status == 303
        return headers["set-cookie"].split(";")[0]

    def press(self, rid, choice, cookie, csrf=None):
        csrf = approval._derived("csrf") if csrf is None else csrf
        return self.http("POST", f"/answer/{rid}/{choice}", token="", cookie=cookie, form={"csrf": csrf})[0]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


def test_server_flow():
    with Fence() as f:
        # no token / wrong token: block
        status, body = f.json("POST", "/check", req(), token="")
        assert status == 401 and body["decision"] == "block"
        status, body = f.json("POST", "/check", req(), token="wrong")
        assert status == 401 and body["decision"] == "block"
        # a bad request is a 400 block
        status, body = f.json("POST", "/check", req(version="9"))
        assert status == 400 and body["decision"] == "block"
        # allowed right away
        status, body = f.json("POST", "/check", req(operation="compile", blocks=[]))
        assert status == 200 and body["decision"] == "allow" and body["version"] == "1"

        # ask: get a request_id, still pending
        status, body = f.json("POST", "/check", req())
        assert body["decision"] == "ask" and body["request_id"] and body["expires_at"]
        rid = body["request_id"]
        assert f.json("GET", f"/check/{rid}")[1]["status"] == "pending"
        # /use before approval: block
        assert f.json("POST", f"/check/{rid}/use", {"version": "1", "files": req()["files"]})[1]["decision"] == "block"

        # the check token can't approve: the page wants the approver login
        assert f.press(rid, "approved", cookie=None) == 403
        status, text, _ = f.http("GET", "/", token="")
        assert "Approver key" in text
        cookie = f.approver_cookie()
        assert f.press(rid, "approved", cookie, csrf="forged") == 403  # another local page can't click
        assert f.json("GET", f"/check/{rid}")[1]["status"] == "pending"
        assert f.press(rid, "approved", cookie) == 303
        assert f.json("GET", f"/check/{rid}")[1]["status"] == "allow"

        # content changed after approval: block, approval not spent
        changed = {"version": "1", "files": [{"path": "FB_Pump.scl", "sha256": H2}]}
        assert f.json("POST", f"/check/{rid}/use", changed)[1]["decision"] == "block"
        # same content: allow, once
        same = {"version": "1", "files": req()["files"]}
        assert f.json("POST", f"/check/{rid}/use", same)[1]["decision"] == "allow"
        assert f.json("POST", f"/check/{rid}/use", same)[1]["decision"] == "block"
        assert f.json("GET", f"/check/{rid}")[1]["status"] == "block"

        # denied
        rid = f.json("POST", "/check", req(operation="delete"))[1]["request_id"]
        f.press(rid, "denied", cookie)
        assert f.json("GET", f"/check/{rid}")[1]["status"] == "block"

        # expired: no approving after the window, status says expired
        rid = f.json("POST", "/check", req())[1]["request_id"]
        path = approval.FOLDER / f"{rid}.json"
        item = json.loads(path.read_text())
        item["expires"] = time.time() - 1
        path.write_text(json.dumps(item))
        f.press(rid, "approved", cookie)
        assert f.json("GET", f"/check/{rid}")[1]["status"] == "expired"

        # unknown id
        assert f.json("GET", "/check/abc123")[1]["status"] == "block"

        # every decision is in the shared log, marked as coming from /check
        lines = [json.loads(line) for line in Path(RULES["log_file"]).read_text().splitlines()]
        assert lines and all(line["source"] == "check" for line in lines)
        assert any(line.get("use") and line["decision"] == "allow" for line in lines)


def test_cli():
    with Fence() as f:
        def cli(argv, body):
            out = io.StringIO()
            stdout, sys.stdout = sys.stdout, out
            try:
                code = check_cli.run(argv, stdin=io.StringIO(json.dumps(body)), base=f.base)
            finally:
                sys.stdout = stdout
            return code, json.loads(out.getvalue())

        assert cli([], req(operation="compile", blocks=[]))[0] == 0
        assert cli([], req(safety_blocks=True))[0] == 1
        code, answer = cli([], req())
        assert code == 2 and answer["request_id"]

        # --wait: a person approves while the CLI waits
        cookie = f.approver_cookie()

        def approve_soon():
            time.sleep(1.5)
            for p in approval.FOLDER.glob("*.json"):
                item = json.loads(p.read_text())
                if item["status"] == "pending" and item["request"]["operation"] == "modify":
                    f.press(p.stem, "approved", cookie)
        threading.Thread(target=approve_soon).start()
        code, answer = cli(["--wait"], req(operation="modify"))
        assert code == 0 and answer["status"] == "allow"
        code, _ = cli(["--use", answer["request_id"]], {"version": "1", "files": req()["files"]})
        assert code == 0

    # fence not running: block, exit 1
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        closed = s.getsockname()[1]
    out = io.StringIO()
    stdout, sys.stdout = sys.stdout, out
    try:
        code = check_cli.run([], stdin=io.StringIO(json.dumps(req())), base=f"http://127.0.0.1:{closed}")
    finally:
        sys.stdout = stdout
    assert code == 1 and json.loads(out.getvalue())["decision"] == "block"


if __name__ == "__main__":
    tests = [(n, t) for n, t in sorted(globals().items()) if n.startswith("test_") and callable(t)]
    for name, test in tests:
        test()
        print(f"  ok  {name}")
    print(f"{len(tests)} passed")
