"""The PLC tool (an MCP server): lets an AI list, read and write PLC tags by name.

It has NO safety rules of its own. Don't connect an AI to it directly:
point Claude Desktop at fence.py, which starts this file behind the rules.

Which PLC it talks to comes from the "active" line in plc_settings.json.
"""
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from plc_adapters import get_adapter

server = MCPServer("plc-tool")
plc = get_adapter()  # Modbus, OPC UA, ... picked from plc_settings.json


@server.tool()
def list_tags() -> dict:
    """List the PLC tags (machine values) you can read or write."""
    return plc.list_tags()


@server.tool()
def read_tag(name: str) -> str:
    """Read the current value of one PLC tag, e.g. pump_speed."""
    try:
        return f"{name} = {plc.read(name)}"
    except (ValueError, ConnectionError) as e:
        raise ToolError(str(e))  # so the AI sees the reason


@server.tool()
def write_tag(name: str, value: float) -> str:
    """Write a new value to one PLC tag. For on/off tags use 1 (on) or 0 (off)."""
    try:
        plc.write(name, value)
        return f"OK: {name} set to {plc.read(name)}"
    except (ValueError, ConnectionError) as e:
        raise ToolError(str(e))


if __name__ == "__main__":
    server.run()  # talks to the fence over stdin/stdout
