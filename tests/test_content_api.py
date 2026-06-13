import json
import tempfile
import unittest
from pathlib import Path

from quant_desk_module.content_api import DirectContentAPI
from quant_desk_module.receipts import verify_receipt_chain


class FakeHTTP:
    def __init__(self):
        self.urls = []

    def __call__(self, url, timeout, max_bytes=None):
        self.urls.append(url)
        if "public-search" in url:
            return (
                200,
                "application/json",
                json.dumps({"events": [{"title": "World Cup"}], "pagination": {"totalResults": 1}}).encode(),
            )
        if "markets/slug/test-market" in url:
            return (
                200,
                "application/json",
                json.dumps(
                    {
                        "id": "123",
                        "question": "Will test market resolve?",
                        "slug": "test-market",
                        "clobTokenIds": json.dumps(["yes-token", "no-token"]),
                    }
                ).encode(),
            )
        if "clob.polymarket.com/book" in url:
            return (
                200,
                "application/json",
                json.dumps({"asset_id": "yes-token", "bids": [{"price": "0.44", "size": "10"}], "asks": []}).encode(),
            )
        if "gamma-api.polymarket.com/markets?" in url:
            return (
                200,
                "application/json",
                json.dumps([{"question": "A", "slug": "a"}, {"question": "B", "slug": "b"}]).encode(),
            )
        if "example.com/research" in url:
            return (
                200,
                "text/html",
                b"<html><head><title>Research Note</title></head><body><h1>Finding</h1><p>Useful signal.</p></body></html>",
            )
        raise AssertionError(f"unexpected URL: {url}")


class DirectContentAPITests(unittest.TestCase):
    def test_market_slug_pull_can_include_order_book_and_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeHTTP()
            api = DirectContentAPI(data_dir=Path(tmp), http_get=fake)
            result = api.pull_polymarket_market_slug("test-market", include_order_book=True, max_books=1)

            self.assertTrue(result["ok"])
            self.assertFalse(result["live_trading_allowed"])
            self.assertEqual(result["item_count"], 1)
            self.assertTrue(Path(result["artifact_path"]).exists())
            artifact = json.loads(Path(result["artifact_path"]).read_text(encoding="utf-8"))
            self.assertEqual(artifact["payload"]["market"]["slug"], "test-market")
            self.assertEqual(artifact["payload"]["order_books"][0]["token_id"], "yes-token")
            self.assertIn("token_id=yes-token", fake.urls[-1])
            self.assertTrue(verify_receipt_chain(Path(tmp) / "receipts.jsonl")["ok"])

    def test_search_pull_uses_public_search_and_primary_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeHTTP()
            api = DirectContentAPI(data_dir=Path(tmp), http_get=fake)
            result = api.pull_polymarket_search("World Cup", limit_per_type=2)

            self.assertIn("public-search", result["url"])
            self.assertIn("q=World+Cup", result["url"])
            self.assertEqual(result["evidence_sources"][0]["strength"], "PRIMARY")
            index = (Path(tmp) / "content_pulls" / "content_pulls.jsonl").read_text(encoding="utf-8")
            self.assertIn("polymarket_search", index)

    def test_market_list_pull_writes_item_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            api = DirectContentAPI(data_dir=Path(tmp), http_get=FakeHTTP())
            result = api.pull_polymarket_markets(limit=2)

            self.assertEqual(result["item_count"], 2)
            self.assertTrue(Path(result["artifact_path"]).exists())

    def test_url_pull_extracts_text_and_blocks_localhost(self):
        with tempfile.TemporaryDirectory() as tmp:
            api = DirectContentAPI(data_dir=Path(tmp), http_get=FakeHTTP())
            result = api.pull_url("https://example.com/research", source_name="Example Research", max_chars=1000)
            artifact = json.loads(Path(result["artifact_path"]).read_text(encoding="utf-8"))

            self.assertEqual(artifact["payload"]["title"], "Research Note")
            self.assertIn("Useful signal", artifact["payload"]["text_excerpt"])
            self.assertEqual(result["evidence_sources"][0]["strength"], "SECONDARY")
            with self.assertRaises(ValueError):
                api.pull_url("http://127.0.0.1/private")


if __name__ == "__main__":
    unittest.main()
