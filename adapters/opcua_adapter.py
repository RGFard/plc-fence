"""OPC UA adapter: turns plain tag names into OPC UA reads and writes.

OPC UA is the protocol CODESYS, TwinCAT (Beckhoff) and Siemens S7-1500 speak.
Every variable sits in a tree of folders, like files on a disk.

In plc_settings.json each tag gives either:
  "path": "PLC_PRG/pump_speed"   the end of its place in the tree (recommended;
                                 found again after every connect, so it keeps
                                 working when the PLC renumbers its variables)
  "node": "ns=4;s=..."           the PLC's exact id for it (fixed)
tools/find_opcua_tags.py lists both for every variable on a PLC.
Connecting (login, encryption) lives in opcua_connect.py.
"""
from asyncua import ua

from adapters.opcua_connect import connect, disconnect, find_variables
from plc_settings import get_password


class OpcuaAdapter:
    def __init__(self, plc):
        self.plc = plc
        self.tags = plc["tags"]
        self.password = get_password(plc["name"]) if plc.get("username") else None
        self.client = None
        self.nodes = {}

    def _connect(self):
        if self.client is not None:
            return
        self.client = connect(self.plc["url"], self.plc.get("username"), self.password, self.plc.get("security"))
        try:
            self.nodes = self._find_nodes()
        except Exception:
            self.close()
            raise

    def _find_nodes(self):
        nodes = {name: self.client.get_node(tag["node"]) for name, tag in self.tags.items() if "node" in tag}
        by_path = {name: tag["path"] for name, tag in self.tags.items() if "node" not in tag}
        if not by_path:
            return nodes
        found = find_variables(self.client)  # [(["DeviceSet", ..., "PLC_PRG", "pump_speed"], node), ...]
        for name, path in by_path.items():
            want = [p for p in path.strip("/").split("/") if p]
            matches = {node.nodeid.to_string(): node for parts, node in found if parts[-len(want):] == want}
            if not matches:
                raise ValueError(f"Tag '{name}': the PLC has no variable at '{path}'. "
                                 "Run tools/find_opcua_tags.py to see what it offers.")
            if len(matches) > 1:
                raise ValueError(f"Tag '{name}': '{path}' matches {len(matches)} variables. "
                                 "Give more of the path in plc_settings.json.")
            nodes[name] = next(iter(matches.values()))
        return nodes

    def _node(self, name):
        if name not in self.tags:
            raise ValueError(f"Unknown tag '{name}'. Known tags: {', '.join(self.tags)}")
        self._connect()
        return self.nodes[name]

    def _retry(self, action):
        """Run one PLC call; if the connection dropped, reconnect once."""
        try:
            return action()
        except (ConnectionError, ValueError):
            raise
        except Exception:
            self.close()
            return action()

    def list_tags(self):
        return {name: {k: v for k, v in tag.items() if k not in ("node", "path")} for name, tag in self.tags.items()}

    def read(self, name):
        return self._retry(lambda: self._node(name).read_value())

    def write(self, name, value):
        def do():
            node = self._node(name)
            # The PLC decides the exact type (e.g. INT = Int16, BOOL = Boolean).
            vtype = node.read_data_type_as_variant_type()
            if vtype == ua.VariantType.Boolean:
                v = bool(value)
            elif vtype in (ua.VariantType.Float, ua.VariantType.Double):
                v = float(value)
            else:
                v = int(value)
            node.write_value(ua.DataValue(ua.Variant(v, vtype)))
        self._retry(do)

    def close(self):
        if self.client is not None:
            disconnect(self.client)
            self.client = None
            self.nodes = {}
