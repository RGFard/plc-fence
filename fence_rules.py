"""The fence's brain: decides allow or block for one request. No network, no MCP.

Kept separate so the rules can be tested on their own and reused in front of
any PLC tool, whatever the brand.
"""
from pathlib import Path

import yaml

RULES_FILE = Path(__file__).parent / "fence_rules.yaml"


def load_rules():
    return yaml.safe_load(RULES_FILE.read_text())


def decide(rules, tool, args):
    """Return (decision, reason). decision is 'allow', 'block' or 'ask' (a person decides)."""
    if tool in rules.get("read_tools", []):
        return "allow", "read only"

    write = rules.get("write_tools", {}).get(tool)
    if write is None:
        return "block", f"Tool '{tool}' is not on the fence's list of known tools."

    if rules.get("stop_switch"):
        return "block", "Stop switch is ON: all writes are blocked."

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
    if "min" in rule and number < rule["min"]:
        return "block", f"{tag} = {value} is below the minimum {rule['min']}."
    if "max" in rule and number > rule["max"]:
        return "block", f"{tag} = {value} is above the maximum {rule['max']}."
    if rule.get("approve_always"):
        return "ask", f"Every change to {tag} needs a person's approval."
    if "approve_above" in rule and number > rule["approve_above"]:
        return "ask", f"{tag} = {value} is above {rule['approve_above']}, so a person must approve."
    return "allow", "within the rules"
