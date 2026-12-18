"""The safety fence. Claude talks to this instead of plc_tool.py.

    Claude Desktop -> fence.py -> plc_tool.py -> adapter -> PLC

On a real PLC the AI may only read. Writes are possible only on a PLC listed
under test_setups in fence_rules.yaml with its address (a simulator or test bench).

For every request it: loads fence_rules.yaml, decides allow, block or ask,
asks a person on the approval page when needed (http://127.0.0.1:8765),
writes one line to the log, and only forwards allowed requests.
Claude Desktop starts this file itself; you don't run it by hand.
"""
import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import mcp_types as types
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from mcp.server.lowlevel.server import Server
from mcp.server.stdio import stdio_server

import approval
from fence_rules import decide, is_test_setup, load_rules
from plc_settings import get_plc

HERE = Path(__file__).parent


def log(rules, entry):
    entry = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"), **entry}
    with open(HERE / rules.get("log_file", "fence_log.jsonl"), "a") as f:
        f.write(json.dumps(entry) + "\n")


async def main():
    rules = load_rules()
    # Lock the PLC at startup: the PLC tool connects once, so the fence must keep
    # checking that same PLC, even if "active" in plc_settings.json changes later.
    plc = get_plc()
    plc_name = plc["name"]
    downstream = StdioServerParameters(
        command=rules["downstream"].get("command", sys.executable),
        args=[str(HERE / a) for a in rules["downstream"]["args"]],
        cwd=str(HERE),
        env={**os.environ, "PLC_ACTIVE": plc_name},  # the PLC tool connects to the locked PLC
    )
    async with Client(downstream) as plc_tool:

        async def on_list_tools(ctx, params):
            return await plc_tool.list_tools()  # Claude sees the same tools as before

        async def on_call_tool(ctx, params):
            rules = load_rules()  # re-read every time, so edits apply instantly
            args = params.arguments or {}
            test_setup = is_test_setup(rules, plc)  # not listed, or address changed = real PLC = read-only
            decision, reason = decide(rules, params.name, args, test_setup)
            decided_by = "rules"
            if decision == "ask":
                answer = await approval.ask_person(
                    f"{params.name} {args}: {reason}", rules.get("approval_timeout_seconds", 60))
                decided_by = "person" if answer != "timeout" else "nobody answered"
                decision = "allow" if answer == "approved" else "block"
                reason = {"approved": "approved by a person", "denied": "denied by a person",
                          "timeout": "no one approved in time"}[answer] + f" ({reason})"
            log(rules, {"plc": plc_name, "tool": params.name, "args": args, "decision": decision,
                        "decided_by": decided_by, "reason": reason})
            if decision == "block":
                return types.CallToolResult(
                    content=[types.TextContent(type="text", text=f"BLOCKED by safety fence: {reason}")],
                    is_error=True,
                )
            return await plc_tool.call_tool(params.name, args)

        server = Server("plc-fence", on_list_tools=on_list_tools, on_call_tool=on_call_tool)
        page = asyncio.create_task(approval.run_page())  # the approval page runs beside the fence
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options())
        page.cancel()


if __name__ == "__main__":
    asyncio.run(main())
