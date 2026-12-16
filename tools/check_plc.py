"""Check the connection to the active PLC: print every tag's value.

    python tools/check_plc.py                      read only
    python tools/check_plc.py pump_speed 1200      also write one value

Writing here goes straight to the PLC, WITHOUT the fence. Use it only to test
your setup, never on a machine that is running for real.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))  # so it finds plc_adapters.py

from plc_adapters import get_adapter
from plc_settings import get_plc

try:
    plc_settings = get_plc()
    print(f"PLC: {plc_settings['name']} ({plc_settings['protocol']})")
    plc = get_adapter(plc_settings)
    if len(sys.argv) == 3:
        name, value = sys.argv[1], float(sys.argv[2])
        plc.write(name, value)
        print(f"Wrote {name} = {sys.argv[2]}")
    for name in plc.list_tags():
        print(f"  {name:15} {plc.read(name)}")
    plc.close()
except (ConnectionError, ValueError) as e:
    raise SystemExit(f"Problem: {e}")
