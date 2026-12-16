"""Picks the adapter for the active PLC's protocol.

Every adapter offers the same three functions (list_tags, read, write), so the
PLC tool and the fence never change when the PLC brand changes.

To support a new protocol: add adapters/<protocol>_adapter.py and one line in
ADAPTERS below.
"""
import importlib

from plc_settings import get_plc

ADAPTERS = {
    "modbus": ("adapters.modbus_adapter", "ModbusAdapter"),  # OpenPLC, many small PLCs
    "opcua": ("adapters.opcua_adapter", "OpcuaAdapter"),     # CODESYS, TwinCAT, Siemens S7-1500
}


def get_adapter(plc=None):
    plc = plc or get_plc()
    protocol = plc.get("protocol")
    if protocol not in ADAPTERS:
        raise ValueError(f"PLC '{plc['name']}' has protocol '{protocol}'. Supported: {', '.join(ADAPTERS)}")
    module, cls = ADAPTERS[protocol]
    return getattr(importlib.import_module(module), cls)(plc)
