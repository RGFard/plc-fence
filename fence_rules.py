"""The fence's brain: decides allow or block for one request. No network, no MCP.

Kept separate so the rules can be tested on their own and reused in front of
any PLC tool, whatever the brand.
"""
import math
from pathlib import Path

import yaml

from local_files import merge, use_local

RULES_FILE = Path(__file__).parent / "fence_rules.yaml"
LOCAL_RULES_FILE = Path(__file__).parent / "fence_rules.local.yaml"  # private: your own rules


def load_rules():
    rules = yaml.safe_load(RULES_FILE.read_text())
    if use_local() and LOCAL_RULES_FILE.exists():
        rules = merge(rules, yaml.safe_load(LOCAL_RULES_FILE.read_text()) or {})
    return rules


def plc_address(plc):
    """Where a PLC lives, as written in plc_settings.json: the OPC UA url, or host:port."""
    if plc.get("url"):
        return str(plc["url"]).strip()
    return f"{plc.get('host', '')}:{plc.get('port', '')}"


def is_test_setup(rules, plc):
    """True only if this PLC's name is under test_setups AND its address still matches.

    Pointing a test-setup name at another address (say, a production PLC) makes it a
    real PLC again: read-only. Anything missing or in an unknown format is read-only too.
    """
    setups = rules.get("test_setups")
    if not isinstance(setups, dict) or plc.get("name") not in setups:
        return False
    return str(setups[plc["name"]]).strip().lower() == plc_address(plc).lower()


def access_revoked(rules):
    """True when a person has revoked the AI's access (old name: stop_switch)."""
    return bool(rules.get("revoke_ai_access") or rules.get("stop_switch"))


def decide(rules, tool, args, test_setup=False):
    """Return (decision, reason). decision is 'allow', 'block' or 'ask' (a person decides).

    test_setup: True only when the active PLC is listed under test_setups in
    fence_rules.yaml with its current address (see is_test_setup). On any other PLC the AI may
    only read: online = read-only.
    """
    if access_revoked(rules):
        return "block", "AI access is revoked: the AI can't read or write anything."

    if tool in rules.get("read_tools", []):
        return "allow", "read only"

    write = rules.get("write_tools", {}).get(tool)
    if write is None:
        return "block", f"Tool '{tool}' is not on the fence's list of known tools."

    if not test_setup:
        return "block", ("This PLC is not listed as a test setup, so the AI may only read it. "
                         "Changes to real machines go through your normal process, outside the AI.")

    tag = args.get(write["tag_arg"])
    value = args.get(write["value_arg"])
    rule = rules.get("tags", {}).get(tag)
    if rule is None:
        return "block", f"Tag '{tag}' has no rule, so the fence blocks it."
    if not rule.get("allow", False):
        return "block", rule.get("reason", f"Writing to '{tag}' is not allowed.")

    try:
        number = float(value)
    except (TypeError, ValueError):
        return "block", f"Value '{value}' is not a number."
    if not math.isfinite(number):  # NaN slips past < and >, so reject it (and infinity) here
        return "block", f"Value '{value}' is not a finite number."
    if "min" in rule and number < rule["min"]:
        return "block", f"{tag} = {value} is below the minimum {rule['min']}."
    if "max" in rule and number > rule["max"]:
        return "block", f"{tag} = {value} is above the maximum {rule['max']}."
    if rule.get("approve_always"):
        return "ask", f"Every change to {tag} needs a person's approval."
    if "approve_above" in rule and number > rule["approve_above"]:
        return "ask", f"{tag} = {value} is above {rule['approve_above']}, so a person must approve."
    return "allow", "within the rules"
