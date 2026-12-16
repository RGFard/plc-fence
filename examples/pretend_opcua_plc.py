"""A pretend PLC that speaks OPC UA, like CODESYS, TwinCAT or Siemens S7-1500.

Same three values as pretend_modbus_plc.py, but named instead of numbered.
The names copy CODESYS style: |var|<device>.Application.PLC_PRG.<variable>.
Runs at opc.tcp://127.0.0.1:4840 (4840 is OPC UA's standard port).
Run:  python examples/pretend_opcua_plc.py   (Ctrl+C to stop)
Then set "active": "pretend_opcua" in plc_settings.json.
"""
import asyncio

from asyncua import Server, ua

PREFIX = "|var|Pretend.Application.PLC_PRG."


async def main():
    server = Server()
    await server.init()
    server.set_endpoint("opc.tcp://127.0.0.1:4840")
    server.set_server_name("Pretend OPC UA PLC")
    ns = await server.register_namespace("urn:pretend-plc")  # becomes ns=2

    plc_prg = await server.nodes.objects.add_object(ns, "PLC_PRG")
    for name, start, vtype in [
        ("pump_speed", 0, ua.VariantType.Int16),      # INT in the PLC program
        ("pump_running", False, ua.VariantType.Boolean),
        ("safety_valve", False, ua.VariantType.Boolean),
    ]:
        var = await plc_prg.add_variable(ua.NodeId(PREFIX + name, ns), name, ua.Variant(start, vtype))
        await var.set_writable()

    async with server:
        print("Pretend OPC UA PLC running at opc.tcp://127.0.0.1:4840 (Ctrl+C to stop)")
        while True:
            await asyncio.sleep(1)


if __name__ == "__main__":
    asyncio.run(main())
