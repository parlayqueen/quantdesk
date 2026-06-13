#!/usr/bin/env python3
"""Small read-only HTTP API for direct Quant Desk content pulls."""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .content_api import ContentPullError, DirectContentAPI
from .research_agent import DEFAULT_DATA_DIR


def first(query: dict[str, list[str]], key: str, default: str = "") -> str:
    values = query.get(key)
    return values[0] if values else default


def truthy(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "y"}


def make_handler(data_dir: Path):
    class QuantDeskContentHandler(BaseHTTPRequestHandler):
        api = DirectContentAPI(data_dir=data_dir)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            query = parse_qs(parsed.query)
            try:
                if parsed.path == "/health":
                    self._send_json(
                        {
                            "ok": True,
                            "service": "quant_desk_direct_content_api",
                            "live_trading_allowed": False,
                        }
                    )
                    return
                if parsed.path == "/pull/polymarket/markets":
                    result = self.api.pull_polymarket_markets(
                        limit=int(first(query, "limit", "25")),
                        closed=truthy(first(query, "include_closed", "false")),
                    )
                elif parsed.path == "/pull/polymarket/search":
                    result = self.api.pull_polymarket_search(
                        first(query, "q"),
                        limit_per_type=int(first(query, "limit", "10")),
                    )
                elif parsed.path == "/pull/polymarket/market":
                    result = self.api.pull_polymarket_market_slug(
                        first(query, "slug"),
                        include_order_book=truthy(first(query, "order_book", "false")),
                        max_books=int(first(query, "max_books", "2")),
                    )
                elif parsed.path == "/pull/url":
                    result = self.api.pull_url(
                        first(query, "url"),
                        source_name=first(query, "source_name") or None,
                        max_chars=int(first(query, "max_chars", "12000")),
                    )
                else:
                    self._send_json({"ok": False, "error": "route_not_found"}, status=404)
                    return
                self._send_json(result)
            except (ValueError, ContentPullError) as exc:
                self._send_json({"ok": False, "error": str(exc), "live_trading_allowed": False}, status=400)

        def do_POST(self) -> None:
            self._send_json(
                {"ok": False, "error": "read_only_api_get_only", "live_trading_allowed": False},
                status=405,
            )

        def _send_json(self, payload: dict, status: int = 200) -> None:
            body = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args) -> None:
            print(f"{self.address_string()} - {format % args}")

    return QuantDeskContentHandler


def serve(host: str = "127.0.0.1", port: int = 8793, data_dir: Path = DEFAULT_DATA_DIR) -> None:
    server = ThreadingHTTPServer((host, port), make_handler(data_dir))
    print(f"Quant Desk direct content API listening on http://{host}:{port}")
    print("Read-only routes: /health, /pull/polymarket/markets, /pull/polymarket/search, /pull/polymarket/market, /pull/url")
    server.serve_forever()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the read-only Quant Desk direct content API.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8793)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    args = parser.parse_args(argv)
    serve(args.host, args.port, args.data_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
