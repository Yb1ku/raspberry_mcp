"""Enforce client scopes on actual MCP tool calls and record safe audit events."""

import logging
from typing import Any

from mcp.server.context import CallNext, HandlerResult, ServerRequestContext
from mcp.types import CallToolResult, TextContent

from raspberry_mcp.credentials import ClientIdentity

logger = logging.getLogger("raspberry_mcp.audit")

# Explicit policy: new tools do not become readable just because they declare
# a readOnlyHint annotation. Review this list when adding diagnostic tools.
READ_ONLY_TOOLS = frozenset(
    {
        "health_check",
        "get_server_version",
        "get_system_metrics",
        "get_storage_usage",
        "discover_services",
        "get_service_status",
        "get_service_logs",
        "get_service_resources",
    }
)
ACTION_TOOLS = frozenset({"start_service", "stop_service", "restart_service"})


async def authorize_tool_call(
    ctx: ServerRequestContext[Any, Any], call_next: CallNext
) -> HandlerResult:
    """Use this message's authenticated HTTP identity, never session identity.

    Inspect the SDK-decoded tools/call params, so absent or spoofed advisory
    HTTP headers cannot bypass the scope policy. The existing service/action
    allowlists still execute inside the lifecycle tools after this check.
    """
    if ctx.method != "tools/call":
        return await call_next(ctx)

    identity = getattr(getattr(ctx.request, "state", None), "client_identity", None)
    name = (ctx.params or {}).get("name")
    tool = (
        name
        if isinstance(name, str) and name in READ_ONLY_TOOLS | ACTION_TOOLS
        else "<unknown>"
    )
    if not isinstance(identity, ClientIdentity):
        client, scope, allowed = "<unauthenticated>", "none", False
    else:
        client, scope = identity.name, identity.scope
        allowed = scope == "read+actions" or (
            scope == "read" and tool in READ_ONLY_TOOLS
        )

    if not allowed:
        logger.info("client=%s scope=%s tool=%s outcome=denied", client, scope, tool)
        return CallToolResult(
            is_error=True,
            content=[
                TextContent(
                    type="text",
                    text="Permission denied: this tool requires read+actions scope.",
                )
            ],
        )

    logger.info("client=%s scope=%s tool=%s outcome=started", client, scope, tool)
    try:
        result = await call_next(ctx)
    except BaseException:
        # Record failure/cancellation without exception messages or arguments.
        logger.info("client=%s scope=%s tool=%s outcome=failed", client, scope, tool)
        raise
    outcome = "failed" if getattr(result, "is_error", False) else "completed"
    logger.info("client=%s scope=%s tool=%s outcome=%s", client, scope, tool, outcome)
    return result
