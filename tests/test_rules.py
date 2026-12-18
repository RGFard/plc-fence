"""Tests for the fence's rules alone (no PLC, no AI needed).

    python tests/test_rules.py      (or: pytest tests)
"""
import os
import sys
from pathlib import Path

os.environ["PLC_FENCE_NO_LOCAL"] = "1"  # use only the shared example files, never your private ones

sys.path.insert(0, str(Path(__file__).parent.parent))

from fence_rules import decide, is_test_setup, load_rules
from local_files import merge

RULES = load_rules()  # the example fence_rules.yaml


def check(tool, args, expected, rules=RULES, test_setup=True):
    decision, reason = decide(rules, tool, args, test_setup)
    assert decision == expected, f"{tool} {args}: expected {expected}, got {decision} ({reason})"


def test_reads_are_allowed():
    check("read_tag", {"name": "pump_speed"}, "allow")
    check("list_tags", {}, "allow")


def test_normal_speed_is_allowed():
    check("write_tag", {"name": "pump_speed", "value": 1200}, "allow")


def test_gray_zone_asks_a_person():
    check("write_tag", {"name": "pump_speed", "value": 1300}, "ask")


def test_limits_block():
    check("write_tag", {"name": "pump_speed", "value": 9999}, "block")
    check("write_tag", {"name": "pump_speed", "value": -5}, "block")
    check("write_tag", {"name": "pump_speed", "value": "fast"}, "block")


def test_non_finite_values_block():
    # found by a maintainer testing on simulated PLCs: NaN passed the min/max check
    for value in [float("nan"), "nan", float("inf"), "-inf"]:
        check("write_tag", {"name": "pump_speed", "value": value}, "block")
    no_limits = {**RULES, "tags": {**RULES["tags"], "pump_speed": {"allow": True}}}
    check("write_tag", {"name": "pump_speed", "value": float("inf")}, "block", no_limits)


def test_forbidden_and_unknown_tags_block():
    check("write_tag", {"name": "safety_valve", "value": 1}, "block")
    check("write_tag", {"name": "mystery", "value": 1}, "block")


def test_unknown_tool_blocks():
    check("delete_everything", {}, "block")


def test_real_plc_is_read_only():
    # a PLC not listed under test_setups: reading is fine, every write is blocked
    check("read_tag", {"name": "pump_speed"}, "allow", test_setup=False)
    check("write_tag", {"name": "pump_speed", "value": 100}, "block", test_setup=False)
    check("write_tag", {"name": "pump_running", "value": 1}, "block", test_setup=False)


def test_test_setup_needs_name_and_matching_address():
    sim = {"name": "pretend_modbus", "host": "127.0.0.1", "port": 5020}
    assert is_test_setup(RULES, sim)
    # same name pointed at another PLC (e.g. a production one): read-only again
    assert not is_test_setup(RULES, {**sim, "host": "10.0.0.7"})
    opc = {"name": "pretend_opcua", "url": "opc.tcp://127.0.0.1:4840"}
    assert is_test_setup(RULES, opc)
    assert not is_test_setup(RULES, {**opc, "url": "opc.tcp://192.168.1.98:4840"})
    # not listed, list missing, or the old list-of-names format: read-only
    assert not is_test_setup(RULES, {"name": "codesys", "url": "opc.tcp://192.168.1.98:4840"})
    assert not is_test_setup({}, sim)
    assert not is_test_setup({"test_setups": ["pretend_modbus"]}, sim)


def test_local_file_adds_to_shared_rules():
    local = {"test_setups": {"codesys": "opc.tcp://192.168.1.98:4840"}, "tags": {"pump_speed": {"max": 1000}}}
    rules = merge(RULES, local)
    assert set(rules["test_setups"]) == {"pretend_modbus", "pretend_opcua", "codesys"}
    assert rules["tags"]["pump_speed"]["max"] == 1000 and rules["tags"]["pump_speed"]["min"] == 0
    assert rules["tags"]["safety_valve"]["allow"] is False  # untouched entries stay


def test_revoke_ai_access_blocks_everything():
    rules = {**RULES, "revoke_ai_access": True}
    check("write_tag", {"name": "pump_speed", "value": 100}, "block", rules)
    check("read_tag", {"name": "pump_speed"}, "block", rules)


def test_old_stop_switch_name_still_works():
    rules = {**RULES, "stop_switch": True}
    check("write_tag", {"name": "pump_speed", "value": 100}, "block", rules)


if __name__ == "__main__":
    tests = [f for n, f in sorted(globals().items()) if n.startswith("test_")]
    for t in tests:
        t()
        print("PASS", t.__name__)
    print(f"All {len(tests)} rule tests passed.")
