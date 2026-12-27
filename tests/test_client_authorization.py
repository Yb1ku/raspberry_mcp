"""Exercise scope enforcement through the real HTTP/MCP dispatch path."""

import json
import os
import unittest
from unittest.mock import patch

from starlette.testclient import TestClient

from raspberry_mcp.authorization import READ_ONLY_TOOLS
from raspberry_mcp.server import create_app, create_server
from test_client_credentials import CLIENTS, LEGACY, OPERATOR, READER


class ClientAuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(
            os.environ,
            {
                "RASPBERRY_MCP_ENABLED_ACTIONS": "start,stop,restart",
                "RASPBERRY_MCP_ALLOWED_SERVICES": "canary",
            },
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        self.client = self.enterContext(
            TestClient(
                create_app(LEGACY, "127.0.0.1", json.dumps(CLIENTS)),
                base_url="http://127.0.0.1:8000",
            )
        )

    def rpc(self, token, method, params, session=None):
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
        }
        if session:
            headers["Mcp-Session-Id"] = session
        response = self.client.post(
            "/mcp",
            headers=headers,
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
        )
        if response.status_code != 200:
            return response, None
        if response.headers.get("content-type", "").startswith("text/event-stream"):
            data = json.loads(
                next(
                    line[6:]
                    for line in response.text.splitlines()
                    if line.startswith("data: ")
                )
            )
        else:
            data = response.json()
        return response, data

    def initialize(self, token):
        response, data = self.rpc(
            token,
            "initialize",
            {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "scope-tests", "version": "1"},
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("result", data)
        session = response.headers.get("mcp-session-id")
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
        }
        if session:
            headers["Mcp-Session-Id"] = session
        self.client.post(
            "/mcp",
            headers=headers,
            json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        )
        return session

    def call(self, token, name, arguments=None, session=None):
        response, data = self.rpc(
            token, "tools/call", {"name": name, "arguments": arguments or {}}, session
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("result", data, data)
        return data["result"]

    def test_reader_can_list_tools_and_call_diagnostics(self):
        session = self.initialize(READER)
        _, data = self.rpc(READER, "tools/list", {}, session)
        tools = {tool["name"] for tool in data["result"]["tools"]}
        self.assertTrue(READ_ONLY_TOOLS <= tools)
        for name in ("health_check", "get_server_version"):
            self.assertFalse(
                self.call(READER, name, session=session).get("isError", False)
            )

    @patch("raspberry_mcp.tools.service_actions.inspect_service")
    @patch("raspberry_mcp.tools.service_actions.run_docker")
    def test_reader_cannot_execute_any_action(self, run, inspect):
        session = self.initialize(READER)
        with self.assertLogs("raspberry_mcp.audit", "INFO") as logs:
            for name in ("start_service", "stop_service", "restart_service"):
                result = self.call(READER, name, {"service_name": "canary"}, session)
                self.assertTrue(result["isError"])
                self.assertIn("read+actions", result["content"][0]["text"])
        inspect.assert_not_called()
        run.assert_not_called()
        self.assertTrue(
            all(
                "client=codex" in line and "outcome=denied" in line
                for line in logs.output
            )
        )

    @patch("raspberry_mcp.tools.service_actions.inspect_service")
    @patch("raspberry_mcp.tools.service_actions.run_docker")
    def test_operator_and_legacy_keep_actions_and_existing_allowlists(
        self, run, inspect
    ):
        for token in (OPERATOR, LEGACY):
            session = self.initialize(token)
            for name, previous, current in (
                ("start_service", "exited", "running"),
                ("stop_service", "running", "exited"),
                ("restart_service", "running", "running"),
            ):
                inspect.side_effect = [{"status": previous}, {"status": current}]
                result = self.call(token, name, {"service_name": "canary"}, session)
                self.assertFalse(result.get("isError", False), result)
                run.assert_called_with(
                    ["container", name.removesuffix("_service"), "canary"]
                )
            run.reset_mock()
            inspect.reset_mock()
            result = self.call(
                token, "start_service", {"service_name": "forbidden"}, session
            )
            self.assertTrue(result["isError"])
            run.assert_not_called()
            inspect.assert_not_called()
            with patch.dict(os.environ, {"RASPBERRY_MCP_ENABLED_ACTIONS": ""}):
                self.assertTrue(
                    self.call(
                        token, "start_service", {"service_name": "canary"}, session
                    )["isError"]
                )
            run.assert_not_called()

    def test_unknown_token_rejected_and_audit_does_not_log_credentials_or_arguments(
        self,
    ):
        session = self.initialize(READER)
        response, _ = self.rpc(
            "unknown-private-token", "tools/call", {"name": "health_check"}, session
        )
        self.assertEqual(response.status_code, 401)
        self.assertNotIn("unknown-private-token", response.text)
        with self.assertLogs("raspberry_mcp.audit", "INFO") as logs:
            self.call(READER, "health_check", session=session)
            self.call(
                READER, "stop_service", {"service_name": "private-argument"}, session
            )
        output = "\n".join(logs.output)
        self.assertIn("client=codex", output)
        self.assertIn("tool=health_check outcome=completed", output)
        for secret in (LEGACY, READER, OPERATOR, "private-argument"):
            self.assertNotIn(secret, output)

    @patch("raspberry_mcp.tools.service_actions.inspect_service")
    @patch("raspberry_mcp.tools.service_actions.run_docker")
    def test_reader_does_not_inherit_operator_scope_from_session(self, run, inspect):
        session = self.initialize(OPERATOR)
        result = self.call(READER, "start_service", {"service_name": "canary"}, session)
        self.assertTrue(result["isError"])
        inspect.assert_not_called()
        run.assert_not_called()

    def test_new_tool_is_not_implicitly_available_to_reader(self):
        # A tool annotation is not an authorization grant.
        server = create_server()

        @server.tool()
        def future_action() -> str:
            raise AssertionError("Read client must never execute a new tool")

        with patch("raspberry_mcp.server.create_server", return_value=server):
            with TestClient(
                create_app(LEGACY, "127.0.0.1", json.dumps(CLIENTS)),
                base_url="http://127.0.0.1:8000",
            ) as client:
                self.client = client
                session = self.initialize(READER)
                self.assertTrue(
                    self.call(READER, "future_action", session=session)["isError"]
                )
