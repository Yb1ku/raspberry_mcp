"""Named credentials fail closed and can be revoked independently."""

import json
import unittest

from raspberry_mcp.credentials import authenticate, load_credentials

LEGACY = "correct-horse-battery-staple-raspberry-2026"
READER = "read-only-client-private-credential-2026"
OPERATOR = "operator-client-private-credential-2026"
CLIENTS = [
    {"name": "codex", "token": READER, "scope": "read"},
    {"name": "muse", "token": OPERATOR, "scope": "read+actions"},
]


class ClientCredentialsTests(unittest.TestCase):
    def test_scopes_and_legacy_identity(self):
        credentials = load_credentials(LEGACY, json.dumps(CLIENTS))
        for token, name, scope in ((LEGACY, "legacy", "read+actions"), (READER, "codex", "read"), (OPERATOR, "muse", "read+actions")):
            with self.subTest(name=name):
                identity = authenticate(credentials, token)
                self.assertEqual((identity.name, identity.scope), (name, scope))
        self.assertIsNone(authenticate(credentials, "unknown-token"))
        self.assertNotIn(READER, repr(credentials))

    def test_revoke_one_client_without_rotating_other_tokens(self):
        credentials = load_credentials(LEGACY, json.dumps(CLIENTS[1:]))
        self.assertIsNone(authenticate(credentials, READER))
        self.assertEqual(authenticate(credentials, OPERATOR).name, "muse")
        self.assertEqual(authenticate(credentials, LEGACY).name, "legacy")

    def test_invalid_configuration_never_exposes_values(self):
        invalid = ["", READER, "{", {}, None, [None], [dict(CLIENTS[0], scope="admin")], [dict(CLIENTS[0], token="weak")], [dict(CLIENTS[0], name="bad\nname")], [dict(CLIENTS[0], name="legacy")], [dict(CLIENTS[0], token=LEGACY)], CLIENTS + [CLIENTS[0]], [dict(CLIENTS[0], extra=READER)], [dict(CLIENTS[0], name=123)], [dict(CLIENTS[0], scope=["read"])]]
        for value in invalid:
            raw = value if isinstance(value, str) else json.dumps(value)
            with self.subTest(value=value), self.assertRaises(ValueError) as error:
                load_credentials(LEGACY, raw)
            self.assertNotIn(READER, str(error.exception))
            self.assertNotIn(LEGACY, str(error.exception))

