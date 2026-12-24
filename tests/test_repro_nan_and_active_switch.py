"""Minimal regression test for the two issues reported on plc-fence (Discussion #78).

Written by the TIA_Portal_Openness_MCP maintainer (bulaofen0036-coder) and shared
under this repo's Apache-2.0 license:
https://github.com/bulaofen0036-coder/TIA_Portal_Openness_MCP/discussions/78

  1. A non-finite value (nan) passed the min/max check and reached an OPC UA Float tag.
  2. Changing "active" in plc_settings.json while the fence was running made the fence
     check the new PLC's name, while the PLC tool stayed connected to the old one.
  3. (Optional, #3) A test-setup name whose address was changed should be read-only.

Run from a plc-fence checkout (uses its own pretend PLCs, only on 127.0.0.1):

    python tests/test_repro_nan_and_active_switch.py      # finds the checkout itself
    python tests/test_repro_nan_and_active_switch.py /path/to/plc-fence

Settings and rules files are restored afterwards. Exit code 0 = all checks passed.
"""
import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

os.environ["PLC_FENCE_NO_LOCAL"] = "1"  # ignore private *.local files

import yaml
from mcp import Client
from mcp.client.stdio import StdioServerParameters


def find_root():
    here = Path(__file__).resolve().parent
    candidates = [Path(sys.argv[1])] if len(sys.argv) > 1 else [Path.cwd(), here, here.parent]
    for c in candidates:
        if (c / "fence.py").exists() and (c / "fence_rules.py").exists():
            return c.resolve()
    sys.exit("plc-fence checkout not found; pass its path as the first argument.")


ROOT = find_root()
sys.path.insert(0, str(ROOT))
import fence_rules  # noqa: E402

SETTINGS = ROOT / "plc_settings.json"
RULES = ROOT / "fence_rules.yaml"
FLOAT_URL = "opc.tcp://127.0.0.1:4841"
results = []

# A pretend OPC UA PLC with one Float tag, started as its own process.
FLOAT_PLC = '''
import asyncio
from asyncua import Server, ua
async def main():
    s = Server(); await s.init(); s.set_endpoint("%s")
    ns = await s.register_namespace("urn:pretend-float-plc")
    o = await s.nodes.objects.add_object(ns, "PLC_PRG")
    v = await o.add_variable(ua.NodeId("pump_speed", ns), "pump_speed", ua.Variant(0.0, ua.VariantType.Float))
    await v.set_writable()
    async with s:
        while True:
            await asyncio.sleep(1)
asyncio.run(main())
''' % FLOAT_URL


def report(name, ok, detail):
    results.append(ok)
    print(f"  {'PASS' if ok else 'FAIL'}  {name}: {detail}")


def add_test_setup(name, address):
    """List a PLC under test_setups (list of names before #3, name: address since #3)."""
    rules = yaml.safe_load(RULES.read_text())
    if isinstance(rules["test_setups"], list):
        rules["test_setups"].append(name)
    else:
        rules["test_setups"][name] = address
    RULES.write_text(yaml.safe_dump(rules))


def remove_test_setup(name):
    rules = yaml.safe_load(RULES.read_text())
    if isinstance(rules["test_setups"], list):
        rules["test_setups"].remove(name)
    else:
        rules["test_setups"].pop(name)
    RULES.write_text(yaml.safe_dump(rules))


def fence_client(plc_name=None):
    env = {k: v for k, v in os.environ.items() if k != "PLC_ACTIVE"}
    if plc_name:
        env["PLC_ACTIVE"] = plc_name
    return Client(StdioServerParameters(command=sys.executable, args=[str(ROOT / "fence.py")],
                                        env=env, cwd=str(ROOT)))


async def call(client, tool, args):
    r = await client.call_tool(tool, args)
    return r.content[0].text if r.content else ""


def start(script_or_code, code=False):
    args = [sys.executable, "-c", script_or_code] if code else [sys.executable, str(ROOT / script_or_code)]
    p = subprocess.Popen(args, cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(3)
    return p


# ---- Case 1: non-finite values -------------------------------------------------
def case1_rules():
    print("Case 1a: non-finite values against the min/max rule (rules only)")
    rules = fence_rules.load_rules()
    for value in [float("nan"), "nan", float("inf"), "-inf"]:
        decision, reason = fence_rules.decide(rules, "write_tag", {"name": "pump_speed", "value": value}, True)
        report(f"pump_speed = {value!r}", decision == "block", f"{decision} ({reason})")


async def case1_float_tag():
    print("Case 1b: writing 'nan' through the fence to an OPC UA Float tag")
    plc = start(FLOAT_PLC, code=True)
    try:
        s = json.loads(SETTINGS.read_text())
        s["plcs"]["float_opcua"] = {"protocol": "opcua", "url": FLOAT_URL,
                                   "tags": {"pump_speed": {"node": "ns=2;s=pump_speed"}}}
        SETTINGS.write_text(json.dumps(s, indent=2))
        add_test_setup("float_opcua", FLOAT_URL)
        async with fence_client("float_opcua") as c:
            w = await call(c, "write_tag", {"name": "pump_speed", "value": "nan"})
            v = await call(c, "read_tag", {"name": "pump_speed"})
            report("write 'nan'", w.startswith("BLOCKED") and "nan" not in v, f"{w} | tag now {v}")
            w = await call(c, "write_tag", {"name": "pump_speed", "value": 100})
            report("normal write 100 still works", w.startswith("OK"), w)
    finally:
        plc.terminate()
        plc.wait()


# ---- Case 2: switching "active" while the fence runs ---------------------------
async def case2_active_switch():
    print("Case 2: switch 'active' from a real PLC to a test setup while the fence runs")
    plc = start("examples/pretend_modbus_plc.py")
    try:
        s = json.loads(SETTINGS.read_text())
        s["active"] = "pretend_modbus"  # pretend_modbus plays the real PLC: removed from test_setups
        SETTINGS.write_text(json.dumps(s, indent=2))
        remove_test_setup("pretend_modbus")
        async with fence_client() as c:  # fence + tool start on pretend_modbus
            await call(c, "read_tag", {"name": "pump_speed"})
            before = await call(c, "write_tag", {"name": "pump_speed", "value": 100})
            s["active"] = "pretend_opcua"  # a test setup, but the tool is still on pretend_modbus
            SETTINGS.write_text(json.dumps(s, indent=2))
            after = await call(c, "write_tag", {"name": "pump_speed", "value": 321})
            now = await call(c, "read_tag", {"name": "pump_speed"})
        report("write before switch (real PLC)", before.startswith("BLOCKED"), before)
        report("write after switching active", after.startswith("BLOCKED"), f"{after} | tag now {now}")
    finally:
        plc.terminate()
        plc.wait()


# ---- Case 3 (optional): test-setup name pointed at another address --------------
def case3_address_binding():
    if not hasattr(fence_rules, "is_test_setup"):
        print("Case 3: skipped (no address binding in this version)")
        return
    print("Case 3: a test-setup name whose address changed is read-only (#3)")
    rules = fence_rules.load_rules()
    sim = {"name": "pretend_modbus", "host": "127.0.0.1", "port": 5020}
    report("listed name, listed address", fence_rules.is_test_setup(rules, sim), "is a test setup")
    moved = {**sim, "host": "10.0.0.7"}
    report("listed name, other address", not fence_rules.is_test_setup(rules, moved), "read-only")


def main():
    saved = {p: p.read_text() for p in (SETTINGS, RULES)}
    log = ROOT / "fence_log.jsonl"
    log_existed = log.exists()
    try:
        case1_rules()
        asyncio.run(case1_float_tag())
    finally:
        for p, text in saved.items():
            p.write_text(text)
    try:
        asyncio.run(case2_active_switch())
    finally:
        for p, text in saved.items():
            p.write_text(text)
    case3_address_binding()
    if not log_existed and log.exists():
        log.unlink()
    print(f"\n{sum(results)}/{len(results)} checks passed.")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
