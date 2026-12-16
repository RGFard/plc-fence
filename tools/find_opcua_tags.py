"""List the variables an OPC UA PLC offers (CODESYS, TwinCAT, S7-1500...),
with the path to copy into plc_settings.json.

    python tools/find_opcua_tags.py opc.tcp://192.168.1.50:4840
    python tools/find_opcua_tags.py opc.tcp://192.168.1.50:4840 --user reza --secure

--user asks for the password; --secure turns on encryption;
--ids also prints each variable's exact node id.
"""
import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))  # so it finds the adapters folder

from adapters.opcua_connect import connect, disconnect, find_variables, pick_security

p = argparse.ArgumentParser()
p.add_argument("url", nargs="?", default="opc.tcp://127.0.0.1:4840")
p.add_argument("--user")
p.add_argument("--secure", action="store_true", help="encrypt (picks the strongest kind the PLC offers)")
p.add_argument("--ids", action="store_true", help="also print each variable's node id")
a = p.parse_args()

password = getpass.getpass(f"Password for {a.user}: ") if a.user else None
try:
    security = pick_security(a.url) if a.secure else None
    if security:
        print(f"Encryption: {security}")
    client = connect(a.url, a.user, password, security)
except ConnectionError as e:
    raise SystemExit(str(e))

found = find_variables(client)
disconnect(client)
for parts, node in found:
    print("/".join(parts) + (f"    {node.nodeid.to_string()}" if a.ids else ""))
print(f"\n{len(found)} variables found at {a.url}")
print('In plc_settings.json, the end of a path is enough, e.g. "path": "PLC_PRG/pump_speed".')
