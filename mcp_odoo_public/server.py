"""Builds the MCP server."""
from mcp.server.fastmcp import FastMCP

from .config import Config
from .odoo.client import OdooClient
from .resources import accounting, partners


def create_server(config: Config) -> FastMCP:
    client = OdooClient(config.odoo.url, config.odoo.database, config.odoo.username, config.odoo.secret)
    mcp = FastMCP(
        "mcp-odoo",
        instructions=(
            "Read-only access to Odoo accounting: customer invoices, vendor bills, payments, "
            "reconciliation status and journal entries. Nothing can be created or changed."
        ),
        host=config.server.host,
        port=config.server.port,
    )
    accounting.register(mcp, client)
    partners.register(mcp, client)

    @mcp.tool()
    async def odoo_version() -> str:
        """Check the connection and get the Odoo server version."""
        return f"Connected to: {client.url}\nDatabase: {client.database}\nVersion: {await client.server_version()}"

    return mcp
