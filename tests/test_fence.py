"""End-to-end test: an MCP client (standing in for Claude) talks to the fence,
which talks to a pretend PLC. Runs once over Modbus and once over OPC UA.

    python tests/test_fence.py

Starts and stops the pretend PLCs itself. The approval page is not tested here
(it needs a person); test_rules.py checks that 1300 asks.
"""
import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import yaml
from mcp import Client
from mcp.client.stdio import StdioServerParameters

ROOT = Path(__file__).parent.parent
os.environ["PLC_FENCE_NO_LOCAL"] = "1"  # use only the shared example files, never your private ones
RULES = ROOT / "fence_rules.yaml"

CASES = [  # (tool, args, should it be blocked?)
    ("write_tag", {"name": "pump_speed", "value": 1200}, False),
    ("read_tag", {"name": "pump_speed"}, False),
    ("write_tag", {"name": "pump_speed", "value": 9999}, True),
    ("write_tag", {"name": "safety_valve", "value": 1}, True),
    ("write_tag", {"name": "mystery", "value": 1}, True),
    ("delete_everything", {}, True),
]


async def run(plc_name):
    env = {**os.environ, "PLC_ACTIVE": plc_name}
    params = StdioServerParameters(command=sys.executable, args=[str(ROOT / "fence.py")], env=env, cwd=str(ROOT))
    original = RULES.read_text()
    async with Client(params) as claude:
        tools = [t.name for t in (await claude.list_tools()).tools]
        assert tools == ["list_tags", "read_tag", "write_tag"], tools
        for tool, args, blocked in CASES:
            r = await claude.call_tool(tool, args)
            text = r.content[0].text
            assert text.startswith("BLOCKED") == blocked, f"{tool} {args} -> {text}"
            print(f"  {'BLOCKED' if blocked else 'ok     '} {tool} {args}")
        r = await claude.call_tool("read_tag", {"name": "pump_speed"})
        assert r.content[0].text == "pump_speed = 1200", r.content[0].text  # 9999 never arrived
        try:
            RULES.write_text(original.replace("revoke_ai_access: false", "revoke_ai_access: true"))
            for tool, args in [("write_tag", {"name": "pump_speed", "value": 800}),
                               ("read_tag", {"name": "pump_speed"})]:
                r = await claude.call_tool(tool, args)
                assert r.content[0].text.startswith("BLOCKED"), r.content[0].text
            print("  BLOCKED read and write with AI access revoked")
        finally:
            RULES.write_text(original)


async def run_real_plc(plc_name):
    """Same pretend PLC, but not listed under test_setups: read-only."""
    original = RULES.read_text()
    try:
        rules = yaml.safe_load(original)
        rules["test_setups"].pop(plc_name)
        RULES.write_text(yaml.safe_dump(rules))
        env = {**os.environ, "PLC_ACTIVE": plc_name}
        params = StdioServerParameters(command=sys.executable, args=[str(ROOT / "fence.py")], env=env, cwd=str(ROOT))
        async with Client(params) as claude:
            r = await claude.call_tool("read_tag", {"name": "pump_speed"})
            assert r.content[0].text.startswith("pump_speed ="), r.content[0].text
            r = await claude.call_tool("write_tag", {"name": "pump_speed", "value": 100})
            assert r.content[0].text.startswith("BLOCKED"), r.content[0].text
            print("  real PLC: read ok, write BLOCKED")
    finally:
        RULES.write_text(original)


async def run_active_switch():
    """The PLC is locked at startup. Found by a maintainer: switching "active" while the
    fence runs made it check the new PLC while the tool still wrote to the old one."""
    settings_file, rules_original = ROOT / "plc_settings.json", RULES.read_text()
    settings_original = settings_file.read_text()
    data = json.loads(settings_original)
    data["active"] = "pretend_modbus"  # treated as a real PLC below
    env = {k: v for k, v in os.environ.items() if k != "PLC_ACTIVE"}
    params = StdioServerParameters(command=sys.executable, args=[str(ROOT / "fence.py")], env=env, cwd=str(ROOT))
    try:
        settings_file.write_text(json.dumps(data, indent=2))
        rules = yaml.safe_load(rules_original)
        rules["test_setups"].pop("pretend_modbus")
        RULES.write_text(yaml.safe_dump(rules))
        async with Client(params) as claude:
            await claude.call_tool("read_tag", {"name": "pump_speed"})  # fence is up, tool connected to Modbus
            data["active"] = "pretend_opcua"  # a test setup, but the tool is still on Modbus
            settings_file.write_text(json.dumps(data, indent=2))
            r = await claude.call_tool("write_tag", {"name": "pump_speed", "value": 100})
            assert r.content[0].text.startswith("BLOCKED"), r.content[0].text
            print("  switching 'active' while running: write still BLOCKED (PLC locked at startup)")
    finally:
        settings_file.write_text(settings_original)
        RULES.write_text(rules_original)


async def run_moved_address():
    """A test-setup name pointed at another address (say, a real PLC) is read-only again."""
    settings_file, settings_original = ROOT / "plc_settings.json", (ROOT / "plc_settings.json").read_text()
    data = json.loads(settings_original)
    data["plcs"]["pretend_modbus"]["host"] = "localhost"  # same PLC, but not the listed address
    env = {**os.environ, "PLC_ACTIVE": "pretend_modbus"}
    params = StdioServerParameters(command=sys.executable, args=[str(ROOT / "fence.py")], env=env, cwd=str(ROOT))
    try:
        settings_file.write_text(json.dumps(data, indent=2))
        async with Client(params) as claude:
            r = await claude.call_tool("write_tag", {"name": "pump_speed", "value": 100})
            assert r.content[0].text.startswith("BLOCKED"), r.content[0].text
            print("  test-setup name with a changed address: write BLOCKED")
    finally:
        settings_file.write_text(settings_original)


def main():
    for plc_name, script in [("pretend_modbus", "pretend_modbus_plc.py"), ("pretend_opcua", "pretend_opcua_plc.py")]:
        print(f"{plc_name}:")
        plc = subprocess.Popen([sys.executable, str(ROOT / "examples" / script)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            time.sleep(3)
            asyncio.run(run(plc_name))
            asyncio.run(run_real_plc(plc_name))
            if plc_name == "pretend_modbus":
                asyncio.run(run_active_switch())
                asyncio.run(run_moved_address())
        finally:
            plc.terminate()
            plc.wait()
    print("All fence tests passed.")


if __name__ == "__main__":
    main()
