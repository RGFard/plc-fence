"""Reads plc_settings.json: every PLC you use, and which one is active.

To switch PLCs, change the "active" line in plc_settings.json, then restart
Claude Desktop. (For a quick test you can also set the PLC_ACTIVE
environment variable, which wins over the file.)
"""
import json
import os
from pathlib import Path

HERE = Path(__file__).parent
SETTINGS_FILE = HERE / "plc_settings.json"
SECRETS_FILE = HERE / "plc_secrets.json"  # private: never put it on GitHub


def load_settings():
    return json.loads(SETTINGS_FILE.read_text())


def get_plc(name=None):
    """Return the settings of one PLC (the active one if no name is given)."""
    settings = load_settings()
    name = name or os.environ.get("PLC_ACTIVE") or settings["active"]
    plcs = settings["plcs"]
    if name not in plcs:
        raise ValueError(f"No PLC called '{name}' in plc_settings.json. Choose one of: {', '.join(plcs)}")
    return {"name": name, **plcs[name]}


def get_password(plc_name):
    """The PLC's password from plc_secrets.json, or None."""
    if not SECRETS_FILE.exists():
        return None
    secrets = json.loads(SECRETS_FILE.read_text())
    entry = secrets.get(plc_name)
    if isinstance(entry, dict):
        return entry.get("password")
    return secrets.get("password")  # older one-PLC format: {"password": "..."}
