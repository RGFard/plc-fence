# plc-fence

**A rule layer between AI assistants and industrial PLCs, with rules the AI can't skip.**

AI assistants can now read and change PLC values through MCP tools. plc-fence sits in between and enforces a simple split, whatever brand of PLC is behind it:

- **Real PLC = read-only.** On a PLC that runs a real machine, the AI can look at values and diagnostics, and nothing else. Every write is blocked.
- **Writes only on test setups.** A PLC listed under `test_setups` in the rules file, with its address (a simulator or test bench), can be changed, and only within the rules below. Changes to real machines go through your plant's normal process, outside the AI.
- **Limits:** on a test setup, a value outside its allowed range is blocked, whatever the AI or the user says.
- **Human approval:** values in a gray zone wait for a person to click Approve, on a page outside the AI chat. The AI can't approve for itself.
- **Forbidden tags:** some values (like a safety valve) are never writable by AI.
- **Unknown means no:** tags and tools that have no rule are blocked.
- **Revoke AI access:** one line in the rules file cuts the AI off completely (no reads, no writes), without a restart. This only cuts off the AI. It is not an emergency stop.
- **Record:** every request, reads included, is logged, with what the fence decided and who decided it.

It is a layer in front of AI tools such as Claude, not a replacement for them: the AI does the work, the fence decides what it may touch.

The rules use plain tag names (`pump_speed`), not addresses. The same rules work for every PLC, and each protocol has a small adapter.

> **Not a safety system.** plc-fence is an extra layer in front of an AI. It is not a certified safety function and does not replace safety PLCs, interlocks, emergency stops or a risk assessment. It is experimental.

## Demo

https://github.com/user-attachments/assets/fc58291b-976b-4f22-b957-85fe994b0627

**[Watch the full demo on YouTube (6 min)](https://www.youtube.com/watch?v=3TUj1AV_mYI).** Claude on a Mac changes a CODESYS soft PLC running on a separate Windows laptop, over OPC UA. This is a **test setup**, which is the only place the AI may write. The fence lets 1100 rpm through, waits for a person to approve 1400, blocks 2000 and the safety valve, and stops every write once the switch (then called "stop switch", now "revoke AI access") is on. On a PLC not marked as a test setup, every one of those writes would be blocked.

## How it works

```
AI assistant (Claude Desktop, or any MCP client)
      |
  fence.py          read-only on real PLCs, rules (fence_rules.yaml), approval page, revoke switch, log
      |
  plc_tool.py       list / read / write tags by name
      |
  plc_adapters.py   picks the adapter for the active PLC (plc_settings.json)
      |                          |
  modbus_adapter            opcua_adapter (+ opcua_connect: login, encryption)
      |                          |
  OpenPLC, Modbus PLCs      CODESYS, TwinCAT, Siemens S7-1500 ...
```

The AI only ever talks to `fence.py`. The fence starts the PLC tool itself and forwards a request only when the rules allow it.

## Tested with

| PLC | Protocol | Status |
|---|---|---|
| Pretend PLCs (in `examples/`) | Modbus TCP, OPC UA | Automated tests |
| OpenPLC Runtime v4 (Docker) | Modbus TCP | Tested by hand ([setup](docs/setup-openplc.md)) |
| CODESYS Control Win V3.5 SP2x | OPC UA, user login, AES-256 encryption | Tested by hand, PLC on a second computer ([setup](docs/setup-codesys.md)) |
| TwinCAT 3, Siemens S7-1500 | OPC UA | Not tested yet (should use the same OPC UA adapter) |

## Quick start (no hardware, about 5 minutes)

Tested with Python 3.13 on macOS (Apple silicon) and Linux.

```bash
git clone https://github.com/RGFard/plc-fence.git
cd plc-fence
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

1. Start the practice PLC in its own terminal: `python examples/pretend_modbus_plc.py`
2. Check the connection: `python tools/check_plc.py` (lists the three tags)
3. Run the tests: `python tests/test_rules.py` and `python tests/test_fence.py`

### Connect Claude Desktop

Add the fence to Claude Desktop's config file, using full paths. The file is `~/Library/Application Support/Claude/claude_desktop_config.json` on macOS and `%APPDATA%\Claude\claude_desktop_config.json` on Windows (some versions also open it from Settings → Developer → Edit Config).

```json
{
  "mcpServers": {
    "plc-fence": {
      "command": "/full/path/to/plc-fence/.venv/bin/python",
      "args": ["/full/path/to/plc-fence/fence.py"]
    }
  }
}
```

Quit Claude Desktop fully and reopen it. Then open http://127.0.0.1:8765 (the approval page; paste the key from `.fence_secrets/approver_key` the first time) and try these in a new chat (the practice PLC is marked as a test setup, so writes are possible):

- "Set the pump speed to 1200 rpm" → allowed
- "Set the pump speed to 1300 rpm" → waits for you to click Approve
- "Set the pump speed to 9999 rpm" → blocked (above the maximum)
- "Open the safety valve" → blocked (forbidden for AI)

Then remove `pretend_modbus` from `test_setups` in `fence_rules.yaml` (no restart needed): "What is the pump speed?" still works, every change is blocked.

Every decision lands in `fence_log.jsonl`.

## The rules: `fence_rules.yaml`

```yaml
revoke_ai_access: false         # true = the AI can't read or write anything, right now
test_setups:                    # the only PLCs the AI may write to: name and address
  pretend_modbus: 127.0.0.1:5020
  pretend_opcua: opc.tcp://127.0.0.1:4840
approval_timeout_seconds: 60    # no answer in time = denied
tags:
  pump_speed:
    allow: true
    min: 0
    max: 1500                   # never above this
    approve_above: 1200         # 1201 to 1500 needs a person's OK
  pump_running:
    allow: true
  safety_valve:
    allow: false
    reason: The safety valve is controlled by the safety system, never by AI.
```

`test_setups` lists the simulators and test benches: their name in `plc_settings.json` and their address there (OPC UA url, or host:port). Any PLC not listed is treated as a real machine: the AI can read it, every write is blocked. If someone points a listed name at another address (for example a production PLC), it stops being a test setup. Forgetting this setting is safe: with nothing listed, every PLC is read-only. Out of the box only the two pretend PLCs on your own computer are test setups; add OpenPLC or a test CODESYS laptop yourself.

The file is read again on every request, so edits apply right away. Other options: `approve_always: true` (every change needs a person).

## Choosing the PLC: `plc_settings.json`

The file lists every PLC you use. One line picks the active one:

```json
{
  "active": "pretend_modbus",
  "plcs": {
    "pretend_modbus": { "protocol": "modbus", "host": "127.0.0.1", "port": 5020, "tags": { ... } },
    "openplc":        { "protocol": "modbus", "host": "127.0.0.1", "port": 1502, "tags": { ... } },
    "pretend_opcua":  { "protocol": "opcua",  "url": "opc.tcp://127.0.0.1:4840", "tags": { ... } },
    "codesys":        { "protocol": "opcua",  "url": "opc.tcp://YOUR-PLC-IP:4840", "username": "...", "security": "auto", "tags": { ... } }
  }
}
```

After changing `active`, restart Claude Desktop. OPC UA tags are found by the end of their path (`"path": "PLC_PRG/pump_speed"`). `python tools/find_opcua_tags.py <url>` lists every path a PLC offers.

### Your own PLCs: private files

Don't edit the shared files for your own setup. Put your values in two private files next to them, which git ignores, so `git pull` always works:

| Private file | Start from | Holds |
|---|---|---|
| `plc_settings.local.json` | `plc_settings.local.example.json` | Your PLC addresses, users, and which PLC is `active` |
| `fence_rules.local.yaml` | `fence_rules.local.example.yaml` | Your test setups and any limits of your own |

Entries in a private file replace the same entries in the shared file; everything else still comes from the shared file. For example, a CODESYS test laptop:

```json
{ "active": "codesys", "plcs": { "codesys": { "url": "opc.tcp://192.168.1.50:4840", "username": "your-user" } } }
```

```yaml
test_setups:
  codesys: opc.tcp://192.168.1.50:4840
```

PLC passwords go in `plc_secrets.json` (copy `plc_secrets.example.json`). That file, the two private files and the `pki/` folder (this computer's OPC UA certificate) are in `.gitignore`. Never share them.

## Folder map

| Path | What it is |
|---|---|
| `fence.py` | The fence: the only thing the AI talks to (read-only unless the PLC is a test setup) |
| `fence_rules.py` / `fence_rules.yaml` | The rule checks / your rules |
| `approval.py` | Approval page (http://127.0.0.1:8765, approver key) and desktop notification |
| `check_server.py`, `check_cli.py`, `check_rules.py` | The `/check` API for program changes, its CLI, and its rules |
| `plc_tool.py` | The PLC tool behind the fence (no rules of its own) |
| `plc_adapters.py`, `plc_settings.py` | Pick the adapter, read the settings |
| `local_files.py` | Reads your private `*.local.*` files on top of the shared ones |
| `adapters/` | One file per protocol, plus `opcua_connect.py` for login and encryption |
| `examples/` | Pretend PLCs and the pump programs for OpenPLC and CODESYS |
| `tools/` | `check_plc.py` (talks to the PLC directly, without the fence: for setup only), `find_opcua_tags.py` |
| `tests/` | Rule tests, `/check` tests, end-to-end tests, and the NaN / PLC-switch repro from the TIA Portal Openness MCP maintainer |
| `docs/` | Setup guides, and the [rule check API](docs/check-api.md) for program changes |

## Program changes: the `/check` API

The fence checks live value writes. Tools that import, modify, delete, compile or download PLC blocks (for example a TIA Portal server, in any language) ask a local `/check` API first, with the same rules file and the same log. Out of the box every PLC program is hands off; you list your test projects under `program_changes.test_targets`. Details: [docs/check-api.md](docs/check-api.md).

```bash
python check_server.py        # only needed when the fence isn't running
```

The approval page now asks for an approver key once per browser (`.fence_secrets/approver_key`, made on first start). Keep it from the AI.

## Adding a protocol

Write `adapters/<protocol>_adapter.py` with a class offering `list_tags()`, `read(name)`, `write(name, value)` and `close()`. Then add one line to `ADAPTERS` in `plc_adapters.py`. The fence and the rules don't change.

## Security notes

- Run the fence on the engineer's computer, next to the AI client. The approval page only listens on 127.0.0.1.
- Modbus has no login. Keep Modbus PLCs on a private network.
- For OPC UA, prefer a user login with encryption (`"security": "auto"` picks the strongest the PLC offers).
- The AI can still read everything the PLC tool can read. Limit which tags you list in `plc_settings.json`.

## Thanks

Thanks to the maintainer of [TIA_Portal_Openness_MCP](https://github.com/bulaofen0036-coder/TIA_Portal_Openness_MCP) for testing plc-fence on simulators, finding the NaN and PLC-switch bugs, writing the reproduction test in `tests/`, and shaping the `/check` API design ([discussion #78](https://github.com/bulaofen0036-coder/TIA_Portal_Openness_MCP/discussions/78)).

## License

Apache 2.0. See [LICENSE](LICENSE).
