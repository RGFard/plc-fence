# Rule check API (`/check`), draft v1

**Status: v1, built and tested (`check_server.py`, `check_cli.py`, `check_rules.py`, `tests/test_check.py`).** Fields may still change after review.

**Run it:** the routes are on the approval page, so they run whenever the fence runs. Without the fence (say, only a TIA Portal server on this PC): `python check_server.py`. Then add your test PLC projects under `program_changes.test_targets` in `fence_rules.local.yaml`.

The fence proxy checks **live value writes**. Some tools change the **PLC
program** instead: they import, modify, delete, compile or download blocks. Their
arguments are files and blocks, not tag values, so the proxy can't judge them.

`/check` lets those tools ask the fence first. It is a small local HTTP API, so
any language can use it (C#, Python, anything). A CLI wrapper does the same over
stdin/stdout. Both use the **same rules file** (`fence_rules.yaml`) and the **same
audit log** (`fence_log.jsonl`) as the proxy.

The machine-readable schema is in [check-api.schema.json](check-api.schema.json).

```
 AI assistant ──> PLC tool (e.g. TIA Portal MCP)
                     │  before import / modify / delete / compile / download
                     ▼
              POST 127.0.0.1:8765/check ──> allow / block / ask
                     │  ask: wait on GET /check/{request_id}
                     ▼
              person approves on the approval page (separate login)
```

## 1. Ask: `POST /check`

Header: `Authorization: Bearer <check token>`

```json
{
  "version": "1",
  "caller": "tia-portal-openness-mcp",
  "tool_name": "import_block",
  "operation": "import",
  "target_plc": { "project": "Line3.ap21", "cpu": "PLC_1", "address": "192.168.0.10" },
  "blocks": ["FB_Pump", "DB_Pump"],
  "files": [
    { "path": "blocks/FB_Pump.scl", "sha256": "9f2c...e1" }
  ],
  "safety_blocks": false,
  "live_download": false,
  "summary": "Add speed ramp to FB_Pump"
}
```

| Field | Required | Meaning |
|---|---|---|
| `version` | yes | API version. Today `"1"`. |
| `caller` | yes | Name of the server asking, for the log. |
| `tool_name` | yes | The resolved tool, not an outer gateway like `CallTool`. |
| `operation` | yes | `import`, `modify`, `delete`, `compile` or `download`. |
| `target_plc` | yes | `project` and `cpu`. `address` if known. |
| `blocks` | yes | Affected block names. Can be empty for `compile`. |
| `files` | no | Each file with its SHA-256 (lowercase hex). Stored with the approval. `path` can be a virtual name (see below). |
| `safety_blocks` | yes | `true`, `false` or `"unknown"`. Unknown is never treated as no. |
| `live_download` | yes | `true`, `false` or `"unknown"`. Same rule. |
| `summary` | no | Short human text shown on the approval page. |

### Files that aren't files

`path` is just a name the fence compares, so it doesn't have to exist on disk:

- **Inline source** (a tool that takes JSON or generated code as arguments): use a
  virtual name and the SHA-256 of the serialized payload, for example
  `{"path": "inline:PlcBuildAndImport/FB_Pump", "sha256": "<hash of the JSON or source>"}`.
- **Download** (the compiled program already in the project, no external files):
  `files` can be left out. To guard against edits between approval and download,
  send a build fingerprint as a virtual entry, for example
  `{"path": "build:Line3_test/PLC_1", "sha256": "<compile or VCI snapshot hash>"}`.
  If the fingerprint at `/use` differs, the approval is not used.

Whatever you send at `/check` must be sent again, the same, at `/use`.

## 2. Answer

```json
{
  "version": "1",
  "decision": "ask",
  "reason": "Downloads to a test setup need a person's approval.",
  "rule": "program_changes.download",
  "request_id": "c1f0a7...",
  "approval_url": "http://127.0.0.1:8765/",
  "expires_at": "2026-12-24T18:30:00Z"
}
```

- `decision`: `allow`, `block` or `ask`.
- `reason`: plain text, safe to show to the AI and the user.
- `rule`: which rule decided, for the log and for debugging.
- `request_id`, `approval_url`, `expires_at`: only when `decision` is `ask`.

## 3. Wait: `GET /check/{request_id}`

Same token header. Returns:

```json
{ "version": "1", "request_id": "c1f0a7...", "status": "pending",
  "reason": "Waiting for a person.", "expires_at": "2026-12-24T18:30:00Z" }
```

`status` is `pending`, `allow`, `block` or `expired`. The caller polls about once a
second. Optional `?wait=30` holds the request up to 30 s (long poll).

## 4. Use an approval: `POST /check/{request_id}/use`

An `allow` is **single-use** and tied to the exact files. Right before the
change, the caller sends the same `files` again:

```json
{ "version": "1", "files": [ { "path": "blocks/FB_Pump.scl", "sha256": "9f2c...e1" } ] }
```

- Same hashes, not used yet, not expired: `{"decision": "allow"}`. The approval
  is now spent.
- Any hash different, file added or removed: `block`, reason "content changed
  after approval". The caller must send a new `/check`.
- Already used or expired: `block`.

## 5. Rules for the caller (must)

1. **Fence not reachable = block.** A timeout, connection error, non-200 answer,
   unknown `version` or unreadable JSON means block. Never go ahead.
2. **Unknown = not no.** If you can't tell whether safety blocks or a live
   download are involved, send `"unknown"`. The fence treats it as ask or block.
3. **Re-check after edits.** Changing a file after approval needs a new `/check`.
4. **One approval, one change.** Call `/use` once, then do the change.

## 6. Who can approve

- `/check`, `GET /check/{id}` and `/use` need the **check token**, made on first
  start in `.fence_secrets/check_token` (git-ignored). The PLC tool reads it.
- The approval page needs a **separate approver key** (`.fence_secrets/approver_key`),
  entered once per browser. Never give it to the AI or to PLC tools. A check token
  can't approve anything.
- Approve and Deny buttons use a per-page form token, so another local web page
  can't click them for you.
- Everything listens on `127.0.0.1` only.

## 7. Rules file

`/check` reads this section in `fence_rules.yaml` (put your own `test_targets` in `fence_rules.local.yaml`):

```yaml
program_changes:
  # "project/cpu": address (or "" to skip the address check). Not listed = real PLC = block.
  test_targets: {}
  import: ask
  modify: ask
  delete: ask            # removing a block is its own risk
  compile: allow         # builds the project; doesn't touch the PLC (logged)
  download: ask
  live_download: block   # download to a running PLC
  safety_blocks: block   # F-blocks: never through the AI
  unknown: ask           # what to do with "unknown" flags (ask or block)
  approval_minutes: 15   # an ask expires after this
```

`revoke_ai_access: true` blocks every `/check`, the same as for the proxy.

## 8. CLI

For servers that prefer a process call:

```
python check_cli.py < request.json          # prints the answer JSON
python check_cli.py --wait < request.json   # waits for ask to end, prints the final status
```

Exit code: `0` allow, `1` block (also any error), `2` ask (without `--wait`).

## 9. Log

Every `/check`, decision, approval and `/use` goes into `fence_log.jsonl` with
`"source": "check"`, the caller, operation, target PLC, blocks and file hashes.
