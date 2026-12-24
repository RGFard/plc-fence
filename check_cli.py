"""The /check API as a command, for PLC tools that prefer a process call to HTTP.

    python check_cli.py < request.json              ask; prints the answer JSON
    python check_cli.py --wait < request.json       if ask, wait until a person decides
    python check_cli.py --use <request_id> < files.json   spend an approval before the change

Exit code: 0 allow, 1 block (also any error, including a fence that isn't
running), 2 ask (only without --wait). See docs/check-api.md.
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request

import check_server
from approval import PORT

BASE = f"http://127.0.0.1:{PORT}"
CODES = {"allow": 0, "block": 1, "ask": 2}


def call(method, path, body=None, timeout=10, base=BASE):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method, headers={
        "Authorization": f"Bearer {check_server.check_token()}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:  # non-200 is a block, but show the fence's reason
        try:
            answer = json.loads(e.read())
        except ValueError:
            answer = {}
        return {"version": "1", "decision": "block", "status": "block",
                "reason": answer.get("reason", f"HTTP {e.code}")}


def run(argv, stdin=sys.stdin, base=BASE):
    p = argparse.ArgumentParser(description="Ask plc-fence before changing a PLC program.")
    p.add_argument("--wait", action="store_true", help="wait for a person when the answer is ask")
    p.add_argument("--use", metavar="REQUEST_ID", help="spend an approval; stdin = {version, files}")
    p.add_argument("--timeout", type=float, default=None, help="max seconds to wait (default: until it expires)")
    args = p.parse_args(argv)
    try:
        body = json.load(stdin)
        if args.use:
            answer = call("POST", f"/check/{args.use}/use", body, base=base)
        else:
            answer = call("POST", "/check", body, base=base)
            if args.wait and answer.get("decision") == "ask":
                rid = answer["request_id"]
                end = time.monotonic() + args.timeout if args.timeout else None
                while True:
                    status = call("GET", f"/check/{rid}?wait=25", timeout=40, base=base)
                    if status.get("status") != "pending":
                        decision = "allow" if status.get("status") == "allow" else "block"
                        answer = {**status, "decision": decision}
                        break
                    if end and time.monotonic() > end:
                        answer = {**status, "decision": "block", "reason": "Gave up waiting."}
                        break
        decision = answer.get("decision")
        if answer.get("version") != "1" or decision not in CODES:
            answer, decision = {"version": "1", "decision": "block", "reason": "Unexpected answer from the fence."}, "block"
    except Exception as e:  # fence not reachable, bad JSON, anything: block
        answer, decision = {"version": "1", "decision": "block", "reason": f"Fence not reachable or error: {e}"}, "block"
    print(json.dumps(answer))
    return CODES[decision]


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
