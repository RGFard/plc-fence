"""Rule check for PLC program changes (import, modify, delete, compile, download).

The fence proxy judges live value writes (fence_rules.decide). Tools that change
the PLC *program* send their request here instead, through check_server.py.
Same rules file, same "real PLC = hands off" idea. No network in this file.
See docs/check-api.md.
"""
import re

from fence_rules import access_revoked

VERSION = "1"
OPERATIONS = ("import", "modify", "delete", "compile", "download")
ACTIONS = ("allow", "ask", "block")
STRICTNESS = {"allow": 0, "ask": 1, "block": 2}
SHA256 = re.compile(r"^[0-9a-f]{64}$")
REQUIRED = ("version", "caller", "tool_name", "operation", "target_plc", "blocks",
            "safety_blocks", "live_download")
ALLOWED = set(REQUIRED) | {"files", "summary"}


def _text(value):
    return isinstance(value, str) and value.strip() != ""


def _tristate(value):
    return value is True or value is False or value == "unknown"


def files_problem(files):
    """None if `files` is a valid list of {path, sha256}, else what is wrong."""
    if not isinstance(files, list):
        return "files must be a list"
    for f in files:
        if not isinstance(f, dict) or set(f) != {"path", "sha256"}:
            return "each file needs exactly path and sha256"
        if not _text(f["path"]):
            return "file path is empty"
        if not isinstance(f["sha256"], str) or not SHA256.match(f["sha256"]):
            return f"sha256 of {f['path']} must be 64 lowercase hex characters"
    return None


def request_problem(req):
    """None if the request matches the v1 schema, else a short reason. Bad = block."""
    if not isinstance(req, dict):
        return "request must be a JSON object"
    if req.get("version") != VERSION:
        return f"unsupported version {req.get('version')!r} (this fence speaks {VERSION!r})"
    missing = [k for k in REQUIRED if k not in req]
    if missing:
        return "missing: " + ", ".join(missing)
    extra = sorted(set(req) - ALLOWED)
    if extra:
        return "unknown fields: " + ", ".join(extra)
    for k in ("caller", "tool_name"):
        if not _text(req[k]):
            return f"{k} must be a non-empty string"
    if req["operation"] not in OPERATIONS:
        return f"operation must be one of {', '.join(OPERATIONS)}"
    plc = req["target_plc"]
    if not isinstance(plc, dict) or not _text(plc.get("project")) or not _text(plc.get("cpu")):
        return "target_plc needs project and cpu"
    if set(plc) - {"project", "cpu", "address"} or ("address" in plc and not isinstance(plc["address"], str)):
        return "target_plc may only hold project, cpu and address (text)"
    if not isinstance(req["blocks"], list) or not all(_text(b) for b in req["blocks"]):
        return "blocks must be a list of names"
    for k in ("safety_blocks", "live_download"):
        if not _tristate(req[k]):
            return f"{k} must be true, false or \"unknown\""
    if "files" in req:
        problem = files_problem(req["files"])
        if problem:
            return problem
    if "summary" in req and (not isinstance(req["summary"], str) or len(req["summary"]) > 500):
        return "summary must be text, at most 500 characters"
    return None


def target_key(req):
    plc = req["target_plc"]
    return f"{plc['project']}/{plc['cpu']}"


def _action(value, default):
    """A rule value from the file; anything strange counts as block."""
    value = default if value is None else value
    return value if value in ACTIONS else "block"


def decide_change(rules, req):
    """Return (decision, reason, rule) for one program-change request.

    Order: revoked > bad request > not a test target > the strictest of
    (operation, safety blocks, live download). "unknown" is never treated as no:
    it becomes ask or block, never allow.
    """
    if access_revoked(rules):
        return "block", "AI access is revoked: no program changes.", "revoke_ai_access"
    problem = request_problem(req)
    if problem:
        return "block", f"Bad request: {problem}.", "schema"

    pc = rules.get("program_changes")
    if not isinstance(pc, dict):
        return "block", "No program_changes rules in fence_rules.yaml, so every change is blocked.", "program_changes"

    targets = pc.get("test_targets")
    key = target_key(req)
    if not isinstance(targets, dict) or key not in targets:
        return "block", (f"{key} is not listed under program_changes.test_targets, so it counts as a real PLC. "
                         "Program changes to real machines go through your normal process, outside the AI."), \
            "program_changes.test_targets"
    listed = targets[key]
    if listed:  # an address is listed: it must match exactly
        given = str(req["target_plc"].get("address", "")).strip().lower()
        if given != str(listed).strip().lower():
            return "block", (f"{key} is listed at {listed}, but the request is for "
                             f"{req['target_plc'].get('address') or 'an unknown address'}."), \
                "program_changes.test_targets"

    unknown = _action(pc.get("unknown"), "ask")
    if unknown == "allow":  # unknown must never mean no
        unknown = "ask"

    op = req["operation"]
    found = [(_action(pc.get(op), "ask"), f"program_changes.{op}", f"Rule for {op}.")]
    for flag, label in (("safety_blocks", "safety (F-) blocks"), ("live_download", "a download to a running PLC")):
        value = req[flag]
        if value is True:
            found.append((_action(pc.get(flag), "block"), f"program_changes.{flag}", f"The change involves {label}."))
        elif value == "unknown":
            found.append((unknown, "program_changes.unknown",
                          f"The server can't tell whether {label} are involved."))

    decision, rule, why = max(found, key=lambda f: STRICTNESS[f[0]])
    words = {"allow": "Allowed by the rules.", "ask": "A person must approve.", "block": "Blocked."}
    return decision, f"{why} {words[decision]}", rule


def same_files(approved, given):
    """True if both lists name the same paths with the same hashes (order doesn't matter)."""
    def as_map(files):
        return {f["path"]: f["sha256"] for f in files}
    return len(approved) == len(given) and as_map(approved) == as_map(given)
