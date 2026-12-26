"""Decision table: every answer vet402 can give, routed by guard-core."""

from __future__ import annotations

import os
import unittest

from tests.mock_vet402 import SELLER, MockServer, decision, resource
from vet402_crewai._guard import client, policy
from vet402_crewai._guard.client import USER_AGENT


def found(rec, reasons):
    return lambda path, _q: resource("GET") if path.startswith("/api/v1/resolve") else decision(rec, reasons)


def status(code, body=None):
    return lambda _p, _q: {"kind": "json", "status": code, "body": body or {"error": "x"}}


CASES = [
    ("allow", found("ALLOW", ["l0_pass"]), "allow", ".*"),
    ("block", found("BLOCK", ["l1_paid_not_delivered"]), "block", "BLOCK"),
    ("warn not bought", found("WARN", ["l1_not_attempted"]), "allow", ".*"),
    ("warn not bought, all neutral reasons", found("WARN", ["l1_not_attempted", "l1_delivered", "l2_undeclared", "l2_conform", "l0_pass"]), "allow", ".*"),
    ("warn not bought plus another reason", found("WARN", ["l1_not_attempted", "l0_unverified_single_fail"]), "ask", ".*"),
    ("warn stale", found("WARN", ["l1_stale"]), "ask", ".*"),
    ("unknown value", found("block", ["l0_fail"]), "ask", "not ALLOW"),
    ("no record", lambda _p, _q: {"resource": None, "endpoints": []}, "ask", "no record"),
    ("402", status(402, {"error": "keyless_daily_limit"}), "ask", "signup"),
    ("429", status(429), "ask", "429"),
    ("500", status(500), "ask", "500"),
    ("400", status(400), "ask", "400"),
    ("not json", lambda _p, _q: {"kind": "raw", "status": 200, "body": "nope"}, "ask", "JSON"),
    ("redirect", lambda _p, _q: {"kind": "redirect", "status": 302, "location": "http://evil.example/x"}, "ask", "(?i)redirect"),
    ("timeout", lambda _p, _q: {"kind": "sleep", "seconds": 1, "body": {}}, "ask", "did not answer before the timeout"),
]


class TableTest(unittest.TestCase):
    def setUp(self) -> None:
        client.clear_cache()
        os.environ["VET402_CREWAI_TIMEOUT_MS"] = "400"
        self.addCleanup(os.environ.pop, "VET402_CREWAI_TIMEOUT_MS", None)
        self.addCleanup(os.environ.pop, "VET402_CREWAI_API", None)

    def serve(self, factory) -> MockServer:
        server = MockServer(factory)
        self.addCleanup(server.close)
        os.environ["VET402_CREWAI_API"] = server.base_url
        return server

    def test_table(self) -> None:
        for name, factory, outcome, text in CASES:
            with self.subTest(name):
                server = self.serve(factory)
                [item] = policy.judge([{"url": SELLER, "method": "GET"}])
                self.assertEqual(item["outcome"], outcome)
                self.assertRegex(item["text"], text)
                self.assertGreaterEqual(len(server.seen), 1)

    def test_sends_bare_url_method_and_user_agent_only(self) -> None:
        server = self.serve(found("ALLOW", ["l0_pass"]))
        policy.judge([{"url": "https://user:pw@seller.example/api?token=s#f", "method": "get"}])
        self.assertEqual(server.seen[0]["query"], {"q": SELLER, "method": "GET"})
        for request in server.seen:
            self.assertEqual(request["headers"].get("User-Agent"), USER_AGENT)
            self.assertNotIn("Authorization", request["headers"])
        self.assertNotRegex(str(server.seen), "token|user:pw")

    def test_answers_are_remembered_and_failures_are_not(self) -> None:
        server = self.serve(found("ALLOW", ["l0_pass"]))
        client.check_sync(SELLER)
        client.check_sync(SELLER + "?again=1")
        self.assertEqual(len(server.seen), 2)
        failing = self.serve(status(429))
        client.check_sync(SELLER)
        client.check_sync(SELLER)
        self.assertEqual(len(failing.seen), 2)

    def test_other_products_settings_are_ignored(self) -> None:
        os.environ["VET402_API"] = "http://127.0.0.1:9"
        os.environ["VET402_API_KEY"] = "other"
        self.addCleanup(os.environ.pop, "VET402_API")
        self.addCleanup(os.environ.pop, "VET402_API_KEY")
        self.assertEqual(client.runtime_config()["api"], "https://vet402.com")
        self.assertNotIn("apiKey", client.runtime_config())


if __name__ == "__main__":
    unittest.main()
