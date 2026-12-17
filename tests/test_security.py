"""Security and regression guards for Phase 2 (offline, no network).

- The application package must not import network, credential, or cloud
  SDK facilities, and must never read the provider key from the env.
- The Phase 1 probe-runner redirect refusal must remain intact.
- No test in this repository may open a real external connection; the
  import scan below fails the suite if a banned facility appears.
"""
import ast
import os
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(REPO, "crossover")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

BANNED_IMPORTS = {
    "urllib.request", "urllib3", "http.client", "http.server",
    "socket", "ssl", "requests", "httpx", "boto3", "botocore",
}

BANNED_NAMES = {"RAILRADAR_API_KEY"}


def module_imports(path):
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), path)
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                found.add(node.module.split(".")[0])
    return found


class TransportHygieneTests(unittest.TestCase):
    def test_no_banned_imports_in_application(self):
        offenders = []
        for name in sorted(os.listdir(APP)):
            if not name.endswith(".py"):
                continue
            imports = module_imports(os.path.join(APP, name))
            banned_roots = {imp for imp in imports
                            if imp in {b.split(".")[0] for b in BANNED_IMPORTS}}
            full = set()
            with open(os.path.join(APP, name), encoding="utf-8") as handle:
                text = handle.read()
            for marker in BANNED_IMPORTS:
                if marker in text:
                    full.add(marker)
            if banned_roots or full:
                offenders.append((name, sorted(banned_roots | full)))
        self.assertEqual(offenders, [])

    def test_no_credential_access_in_application(self):
        offenders = []
        for name in sorted(os.listdir(APP)):
            if not name.endswith(".py"):
                continue
            with open(os.path.join(APP, name), encoding="utf-8") as handle:
                text = handle.read()
            for banned in BANNED_NAMES:
                if banned in text:
                    offenders.append((name, banned))
        self.assertEqual(offenders, [])

    def test_no_raw_body_fields_in_domain(self):
        with open(os.path.join(APP, "domain.py"), encoding="utf-8") as handle:
            text = handle.read().lower()
        for marker in ("raw_payload", "raw_body", "raw_response"):
            self.assertNotIn(marker, text)

    def test_redirect_refusal_intact(self):
        from tools import railradar_probe as probe

        handler = probe._RefuseRedirect()
        req = probe.urllib.request.Request("https://api.railradar.in/v1/probe")
        self.assertIsNone(handler.redirect_request(req, None, 302, "m", {},
                                                   "https://evil.example.com/"))
        self.assertTrue(hasattr(probe, "_transport"))

    def test_probe_suite_untouched(self):
        path = os.path.join(REPO, "tests", "test_probe_runner.py")
        self.assertTrue(os.path.exists(path))
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("mocked network only", text)


if __name__ == "__main__":
    unittest.main()
