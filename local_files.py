"""Your own private settings, kept out of git.

The shared files (plc_settings.json, fence_rules.yaml) hold examples and stay as
they are on GitHub. Put your own values in the private files next to them:

    plc_settings.local.json   your PLC addresses, users, which one is active
    fence_rules.local.yaml    your test setups, your own limits

Whatever is in a private file replaces the same entry in the shared file; the
rest of the shared file still applies. Both private files are in .gitignore, so
`git pull` never touches them. Copy the *.local.example.* files to start.
Tests set PLC_FENCE_NO_LOCAL=1 so they only use the shared files.
"""
import os


def use_local():
    return not os.environ.get("PLC_FENCE_NO_LOCAL")


def merge(base, extra):
    """Merge extra on top of base: dicts are merged key by key, anything else is replaced."""
    if not isinstance(base, dict) or not isinstance(extra, dict):
        return extra
    out = dict(base)
    for key, value in extra.items():
        out[key] = merge(base.get(key), value) if key in base else value
    return out
