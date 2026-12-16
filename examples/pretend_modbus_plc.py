"""A pretend PLC for practice: a Modbus TCP server with a tiny pump.

Holding register 0 = pump speed (rpm)
Coil 0             = pump running (on/off)
Coil 1             = safety valve open (the AI must never touch this)

Run:  python examples/pretend_modbus_plc.py   (Ctrl+C to stop)
Then set "active": "pretend_modbus" in plc_settings.json.
"""
import asyncio
import json
import logging
from pathlib import Path

from pymodbus.datastore import (
    ModbusDeviceContext,
    ModbusSequentialDataBlock,
    ModbusServerContext,
)
from pymodbus.server import StartAsyncTcpServer

# Port comes from plc_settings.json (502 is standard, but needs admin rights)
SETTINGS = json.loads((Path(__file__).parent.parent / "plc_settings.json").read_text())
PORT = SETTINGS["plcs"]["pretend_modbus"]["port"]


async def main() -> None:
    device = ModbusDeviceContext(
        co=ModbusSequentialDataBlock(1, [0] * 10),  # coils (pymodbus counts from 1 here)
        hr=ModbusSequentialDataBlock(1, [0] * 10),  # holding registers
    )
    context = ModbusServerContext(devices=device, single=True)
    logging.basicConfig(level=logging.INFO)
    print(f"Pretend PLC running on port {PORT}. Press Ctrl+C to stop.")
    await StartAsyncTcpServer(context=context, address=("127.0.0.1", PORT))


if __name__ == "__main__":
    asyncio.run(main())
