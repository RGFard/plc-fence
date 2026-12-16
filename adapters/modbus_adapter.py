"""Modbus adapter: turns plain tag names into Modbus reads and writes.

Modbus has no names, only numbered slots: holding registers (numbers) and
coils (on/off). plc_settings.json says which slot each tag lives in.
"""
from pymodbus.client import ModbusTcpClient


class ModbusAdapter:
    def __init__(self, plc):
        self.plc = plc
        self.tags = plc["tags"]
        self.client = ModbusTcpClient(plc["host"], port=plc["port"])

    def _connect(self):
        if not self.client.connected and not self.client.connect():
            raise ConnectionError(f"No PLC answering at {self.plc['host']}:{self.plc['port']}. Is it running?")

    def _tag(self, name):
        if name not in self.tags:
            raise ValueError(f"Unknown tag '{name}'. Known tags: {', '.join(self.tags)}")
        return self.tags[name]

    def list_tags(self):
        return {name: {k: v for k, v in tag.items() if k not in ("kind", "address")}
                for name, tag in self.tags.items()}

    def read(self, name):
        tag = self._tag(name)
        self._connect()
        if tag["kind"] == "holding_register":
            return self.client.read_holding_registers(tag["address"], count=1).registers[0]
        return self.client.read_coils(tag["address"], count=1).bits[0]

    def write(self, name, value):
        tag = self._tag(name)
        self._connect()
        if tag["kind"] == "holding_register":
            self.client.write_register(tag["address"], int(value))
        else:
            self.client.write_coil(tag["address"], bool(value))

    def close(self):
        self.client.close()
