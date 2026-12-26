"""vet402_check and vet402_find_sellers against a mock API."""

from __future__ import annotations

import json
import os
import unittest

from vet402_crewai.tools import Vet402CheckTool, Vet402FindSellersTool
from vet402_crewai._guard import client


# One row of GET /api/v1/find, as vet402.com answered on 2026-12-26.
FOUND = {
    "url": "https://weather.example/api",
    "seller_description": "Weather for a location.",
    "text_source": "seller",
    "price_usd": 0.016,
    "network": "eip155:8453",
    "delivered_30d": 2,
    "paid_attempts_30d": 2,
    "delivered_rate_pct": 100,
    "last_paid_test_at": "2026-12-26T08:25:08Z",
    "record_url": "https://vet402.com/observatory/e/c72a5698-4fc4-446b-ac35-3669b8928f23",
    "call_with": {"method": "POST", "url": "https://weather.example/api"},
}


class ToolsTest(unittest.TestCase):
    def setUp(self) -> None:
        client.clear_cache()

    def tearDown(self) -> None:
        client.clear_cache()

    def test_find_hit_and_miss(self) -> None:
        from tests.mock_vet402 import MockServer

        def factory(path, query):
            if path == "/api/v1/find":
                return {"alternatives": [FOUND] if query.get("q") == "weather" else []}
            return {"kind": "json", "status": 402, "body": {}}

        server = MockServer(factory)
        os.environ["VET402_CREWAI_API"] = server.base_url
        try:
            tool = Vet402FindSellersTool()
            hit = json.loads(tool._run("weather"))
            miss = json.loads(tool._run("nope-task-xyz"))
            self.assertFalse(hit.get("none"))
            self.assertFalse(hit["unavailable"])
            self.assertEqual(hit["sellers"][0]["url"], FOUND["url"])
            self.assertEqual(hit["sellers"][0]["method"], "POST")
            self.assertTrue(miss.get("none"))
        finally:
            server.close()

    def test_check_tool_lists(self) -> None:
        self.assertEqual(Vet402CheckTool().name, "vet402_check")
        self.assertEqual(Vet402FindSellersTool().name, "vet402_find_sellers")


if __name__ == "__main__":
    unittest.main()
