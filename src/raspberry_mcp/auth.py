"""HTTP authentication middleware for the MCP endpoint."""

from collections.abc import Callable

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from raspberry_mcp.credentials import Credential, authenticate
from raspberry_mcp.token_policy import (
    MIN_TOKEN_LENGTH,
    TOKEN_ENV_VAR,
    validate_token,
)


class BearerTokenMiddleware(BaseHTTPMiddleware):
    """Authenticate every HTTP request and attach its client identity."""

    def __init__(self, app: Callable, credentials: tuple[Credential, ...]) -> None:
        super().__init__(app)
        self._credentials = credentials

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        authorization = request.headers.get("authorization", "")
        scheme, separator, supplied_token = authorization.partition(" ")

        identity = None
        if separator and scheme.lower() == "bearer":
            identity = authenticate(self._credentials, supplied_token)
        if identity is None:
            return JSONResponse(
                {"error": "unauthorized"},
                status_code=401,
                headers={"WWW-Authenticate": 'Bearer realm="raspberry-mcp"'},
            )

        request.state.client_identity = identity
        return await call_next(request)
