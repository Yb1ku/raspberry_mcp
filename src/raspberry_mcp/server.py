"""MCP server and HTTP application construction."""

import os

from mcp.server import MCPServer
from starlette.applications import Starlette

from raspberry_mcp.auth import BearerTokenMiddleware
from raspberry_mcp.authorization import authorize_tool_call
from raspberry_mcp.credentials import CLIENT_TOKENS_ENV_VAR, load_credentials
from raspberry_mcp.tools import register_tools


def create_server() -> MCPServer:
    """Create the MCP server and register its tools."""
    server = MCPServer("raspberry-mcp", version="0.1.0", middleware=[authorize_tool_call])
    register_tools(server)
    return server


def create_app(token: str, host: str, client_tokens: str | None = None) -> Starlette:
    """Build the authenticated Streamable HTTP application."""
    if client_tokens is None:
        client_tokens = os.environ.get(CLIENT_TOKENS_ENV_VAR)
    credentials = load_credentials(token, client_tokens)
    app = create_server().streamable_http_app(host=host)
    app.add_middleware(BearerTokenMiddleware, credentials=credentials)
    return app
