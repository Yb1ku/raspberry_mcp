# Client credentials and scopes

Every HTTP request still requires `Authorization: Bearer <token>`. A server can
accept independent credentials for multiple clients, so each client can have
its own scope and be revoked without rotating credentials for the others.

## Runtime configuration

`RASPBERRY_MCP_TOKEN` remains required. It is the backwards-compatible full-scope
credential, identified in audit logs as `legacy`, and is used by the existing
Docker readiness probe. Existing installations work without changes. Keep this
credential private to administration and readiness probes when migrating clients.

Optionally set `RASPBERRY_MCP_CLIENT_TOKENS` to a JSON array. Each entry must have
exactly `name`, `token` and `scope` fields:

```json
[
  {"name": "codex", "token": "<independent-random-reader-secret>", "scope": "read"},
  {"name": "muse", "token": "<independent-random-operator-secret>", "scope": "read+actions"}
]
```

The secrets above are placeholders. Generate a separate random secret for each
client using `python -c 'import secrets; print(secrets.token_urlsafe(32))'` in a
private terminal. Supply the resulting configuration through the private runtime
environment; keep credentials out of Git, chat, command arguments and logs.
Tokens use the same validation policy as the legacy token: at least 32 characters,
no whitespace, and no obviously repetitive values.

Names must be unique, 1–64 ASCII characters, start with a letter or digit, and
contain only letters, digits, `_`, `-` and `.`. `legacy` is reserved. Tokens must
also be unique across all clients and the legacy credential. Scopes are exactly
`read` or `read+actions`. Malformed JSON, blank values, wrong types, extra/missing
fields, duplicate names/tokens, and unknown scopes prevent startup with a generic
configuration error that does not include credentials. An omitted variable or
`[]` enables only the legacy credential.

For Docker, put the JSON array on **one line** in the existing private `dev.env`
or `prod.env` file (mode `0600`):

```text
RASPBERRY_MCP_TOKEN=<existing-private-legacy-token>
RASPBERRY_MCP_CLIENT_TOKENS=[{"name":"codex","token":"<random-reader-secret>","scope":"read"},{"name":"muse","token":"<random-operator-secret>","scope":"read+actions"}]
```

Do not surround the array with shell quotes in a Docker `--env-file`: those
quotes would become part of the value. A shell export does require normal shell
quoting. The deployer validates these credentials before contacting Docker.

## Scope behavior

| Scope | Diagnostic tools | `start_service`, `stop_service`, `restart_service` |
| --- | --- | --- |
| `read` | Allowed | Rejected before accessing Docker |
| `read+actions` | Allowed | Subject to the existing service and action allowlists |

Diagnostic tools are `health_check`, `get_server_version`, `get_system_metrics`,
`get_storage_usage`, `discover_services`, `get_service_status`, `get_service_logs`
and `get_service_resources`. A new tool requires an explicit policy update before
read-only clients can call it; tool annotations do not grant permission.

Missing and unknown credentials receive HTTP `401` without echoing the token.
An authenticated read-only client attempting an action receives an MCP tool
error: `Permission denied: this tool requires read+actions scope.` This issue
adds tool authorization; HTTP transport hardening is tracked separately in #16.

Authorization uses the authenticated identity of each HTTP request and the actual
MCP tool call, including when a client reuses an existing session. It does not
rely on client-supplied tool-name headers. Full-scope credentials cannot bypass
`RASPBERRY_MCP_ENABLED_ACTIONS` or `RASPBERRY_MCP_ALLOWED_SERVICES`.

## Migration, rotation and revocation

1. Keep the existing legacy token unchanged. Add one entry per client with a
   fresh token and the minimum scope it needs.
2. Restart the standalone server, or recreate the deployed container using its
   updated private environment file. Editing an env file does not change the
   environment of an existing process/container. Configuration is loaded at startup.
3. Configure each client to send its own token. The HTTP URL and bearer-token
   configuration mechanism stay the same. For Codex, its local
   `bearer_token_env_var` can still be `RASPBERRY_MCP_TOKEN`; set that variable in
   the **client process** to its dedicated secret, not the server's legacy secret.
4. To revoke a client, remove its entry and restart/recreate the server. Its old
   token then receives `401`, including on existing sessions. Other clients keep
   their tokens. To rotate one credential, replace only that entry's token.

Revocation does not cancel a tool call that has already been authorized and is
running. Clients still holding the legacy token retain full scope; replacing
that shared credential requires updating every holder and the readiness probe.

## Audit events

The CLI enables INFO logging. The `raspberry_mcp.audit` logger records the
validated client name, scope, tool name, and outcome (`started`, `completed`,
`failed` or `denied`) for each tool call. Denied calls are also logged. Unknown
tool names are recorded as `<unknown>` to avoid logging arbitrary request data.
Logs omit bearer tokens, tool arguments, results and exception details. These
are operational logs, not a persistent or tamper-proof audit store. If embedding
`create_app`, configure this logger at INFO in the embedding application's
logging setup.
