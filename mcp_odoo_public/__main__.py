"""Command line entry point."""
import argparse
import logging
import sys

from .config import LOOPBACK_HOSTS, config
from .server import create_server


def main(argv=None):
    parser = argparse.ArgumentParser(prog="mcp-odoo", description="Read-only Odoo accounting MCP server")
    parser.add_argument("--transport", choices=["stdio", "sse", "streamable-http"], default="stdio",
                        help="stdio (default, for local agents) or an HTTP transport")
    parser.add_argument("--host", help="HTTP bind address (default: HOST or 127.0.0.1)")
    parser.add_argument("--port", type=int, help="HTTP port (default: PORT or 8080)")
    args = parser.parse_args(argv)

    if args.host:
        config.server.host = args.host
    if args.port is not None:
        config.server.port = args.port

    missing = config.odoo.missing()
    if missing:
        sys.exit(f"Missing configuration: {', '.join(missing)} (environment variables or .env)")
    if args.transport != "stdio" and config.server.host not in LOOPBACK_HOSTS:
        if not config.server.allow_remote:
            sys.exit(f"Refusing to listen on {config.server.host}: the server has no authentication, so anyone "
                     "who reaches it can read your accounting. Set ODOO_MCP_ALLOW_REMOTE=true to do it anyway.")
        print("WARNING: listening on the network without authentication.", file=sys.stderr)

    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    create_server(config).run(transport=args.transport)


if __name__ == "__main__":
    main()
