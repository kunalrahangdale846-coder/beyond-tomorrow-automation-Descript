import unittest
from urllib.parse import urlsplit, parse_qsl


def requested_scope_names(location: str) -> list[str]:
    values = dict(parse_qsl(urlsplit(location).query, keep_blank_values=True))
    return sorted(set(values.get("scope", "").split()))


class CanvaOAuthScopeDiagnosticsTests(unittest.TestCase):
    def test_extracts_scope_names_without_persisting_oauth_secrets(self):
        url = (
            "https://www.canva.com/api/oauth/authorize?"
            "client_id=public-id&scope=design%3Acontent%3Aread%20design%3Acontent%3Awrite"
            "%20asset%3Aread&state=secret-state&code_challenge=secret-challenge"
        )
        scopes = requested_scope_names(url)
        self.assertEqual(scopes, [
            "asset:read", "design:content:read", "design:content:write"
        ])
        self.assertNotIn("secret-state", scopes)
        self.assertNotIn("secret-challenge", scopes)

    def test_missing_scope_list_is_empty(self):
        self.assertEqual(requested_scope_names("https://canva.com/api/oauth/authorize?state=private"), [])


if __name__ == "__main__":
    unittest.main()
