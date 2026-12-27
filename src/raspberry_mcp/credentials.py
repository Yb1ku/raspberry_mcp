"""Validated runtime credentials and client identities (no HTTP dependencies)."""

import hmac
import json
import re
from dataclasses import dataclass, field

from raspberry_mcp.token_policy import validate_token

CLIENT_TOKENS_ENV_VAR = "RASPBERRY_MCP_CLIENT_TOKENS"
CLIENT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")
SCOPES = {"read", "read+actions"}


@dataclass(frozen=True)
class ClientIdentity:
    name: str
    scope: str


@dataclass(frozen=True)
class Credential:
    identity: ClientIdentity
    token: str = field(repr=False)


def load_credentials(
    token: str, client_tokens: str | None = None
) -> tuple[Credential, ...]:
    """Keep the legacy token and optionally add a JSON list of named clients.

    Reject the whole configuration on errors; never include configuration values
    or parser exception details in an error, since they may contain credentials.
    """
    credentials = [
        Credential(ClientIdentity("legacy", "read+actions"), validate_token(token))
    ]
    if client_tokens is None:
        return tuple(credentials)
    error = f"{CLIENT_TOKENS_ENV_VAR} must be a JSON list of unique clients with name, token and scope (read or read+actions)."
    try:
        entries = json.loads(client_tokens)
        if not isinstance(entries, list):
            raise ValueError
        names = {"legacy"}
        tokens = {token}
        for entry in entries:
            if not isinstance(entry, dict) or set(entry) != {"name", "token", "scope"}:
                raise ValueError
            name, secret, scope = entry["name"], entry["token"], entry["scope"]
            if not all(isinstance(value, str) for value in (name, secret, scope)):
                raise ValueError
            if not CLIENT_NAME.fullmatch(name) or name in names or scope not in SCOPES:
                raise ValueError
            validate_token(secret)
            if secret in tokens:
                raise ValueError
            names.add(name)
            tokens.add(secret)
            credentials.append(Credential(ClientIdentity(name, scope), secret))
    except (ValueError, TypeError):
        raise ValueError(error) from None
    return tuple(credentials)


def authenticate(
    credentials: tuple[Credential, ...], supplied_token: str
) -> ClientIdentity | None:
    """Match every configured credential with constant-time secret comparison."""
    identity = None
    for credential in credentials:
        if hmac.compare_digest(
            supplied_token.encode("utf-8"), credential.token.encode("utf-8")
        ):
            identity = credential.identity
    return identity
