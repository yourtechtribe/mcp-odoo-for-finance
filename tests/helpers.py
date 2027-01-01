"""Drive the server the way an MCP client does: as a subprocess over stdio."""
import json
import os
import sys
import tempfile

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def run_session(env, action, args=None, timeout=20):
    """Start the server, run `await action(session)`, return (result, stderr)."""
    args = args or ["-m", "mcp_odoo_public", *os.environ.get("MCP_TEST_ARGS", "").split()]

    async def main():
        params = StdioServerParameters(command=sys.executable, args=list(args), env={**os.environ, **env})
        with tempfile.TemporaryFile("w+") as errlog:
            with anyio.fail_after(timeout):
                async with stdio_client(params, errlog=errlog) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        result = await action(session)
            errlog.seek(0)
            return result, errlog.read()

    return anyio.run(main)


def payload(result):
    """The tool's return value: FastMCP sends lists as one text block per item."""
    assert not result.isError, result.content[0].text
    structured = getattr(result, "structuredContent", None)
    if structured and "result" in structured:
        return structured["result"]
    items = [json.loads(block.text) for block in result.content]
    return items[0] if len(items) == 1 else items
