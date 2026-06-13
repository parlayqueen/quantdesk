#!/usr/bin/env python3
"""Direct content pull API for Quant Desk research inputs."""

from __future__ import annotations

import argparse
import html
import ipaddress
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable

from .research_agent import DEFAULT_DATA_DIR, ReceiptLedger, sha256_payload, utc_now


GAMMA_BASE_URL = "https://gamma-api.polymarket.com"
CLOB_BASE_URL = "https://clob.polymarket.com"
USER_AGENT = "Mozilla/5.0 QuantDeskDirectContentAPI/1.0"
OFFICIAL_SOURCE_HOSTS = {
    "clob.polymarket.com",
    "data-api.polymarket.com",
    "docs.polymarket.com",
    "gamma-api.polymarket.com",
    "polymarket.com",
}
HttpGet = Callable[[str, int, int | None], tuple[int, str, bytes]]


class ContentPullError(RuntimeError):
    """Raised when a configured content pull fails."""


class HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._in_title = False
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript"}:
            self._skip_depth += 1
        if tag == "title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript"} and self._skip_depth:
            self._skip_depth -= 1
        if tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        clean = " ".join(html.unescape(data).split())
        if not clean:
            return
        if self._in_title:
            self.title_parts.append(clean)
        elif not self._skip_depth:
            self.text_parts.append(clean)

    def title(self) -> str:
        return " ".join(self.title_parts).strip()

    def text(self) -> str:
        return " ".join(self.text_parts).strip()


def default_http_get(url: str, timeout: int, max_bytes: int | None = None) -> tuple[int, str, bytes]:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json,text/html,text/plain,*/*",
            "User-Agent": USER_AGENT,
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            limit = (max_bytes + 1) if max_bytes else None
            body = response.read(limit)
            content_type = response.headers.get("Content-Type", "")
            return response.status, content_type, body
    except urllib.error.HTTPError as exc:
        body = exc.read(2048)
        raise ContentPullError(f"HTTP {exc.code} for {url}: {body[:240]!r}") from exc
    except urllib.error.URLError as exc:
        raise ContentPullError(f"failed to pull {url}: {exc}") from exc


def bool_param(value: bool) -> str:
    return "true" if value else "false"


def slugify(value: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9]+", "-", value).strip("-").lower()
    return clean[:80] or "content"


def build_url(base_url: str, path: str, params: dict[str, Any] | None = None) -> str:
    query_params = {}
    for key, value in (params or {}).items():
        if value is None:
            continue
        if isinstance(value, bool):
            query_params[key] = bool_param(value)
        else:
            query_params[key] = value
    url = base_url.rstrip("/") + "/" + path.lstrip("/")
    if query_params:
        url += "?" + urllib.parse.urlencode(query_params, doseq=True)
    return url


def validate_public_url(url: str) -> urllib.parse.ParseResult:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("url must be an http(s) URL")
    host = parsed.hostname or ""
    if host in {"localhost"} or host.endswith(".local"):
        raise ValueError("local URLs are not allowed")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return parsed
    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
        raise ValueError("private network URLs are not allowed")
    return parsed


def parse_clob_token_ids(value: Any) -> list[str]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return [value] if value.strip() else []
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


class DirectContentAPI:
    """Read-only data puller that writes auditable content artifacts."""

    def __init__(
        self,
        data_dir: Path | str = DEFAULT_DATA_DIR,
        http_get: HttpGet = default_http_get,
        timeout: int = 20,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.content_dir = self.data_dir / "content_pulls"
        self.http_get = http_get
        self.timeout = timeout

    def pull_polymarket_markets(
        self,
        limit: int = 25,
        active: bool = True,
        closed: bool = False,
        order: str = "volume_24hr",
        ascending: bool = False,
    ) -> dict[str, Any]:
        params = {
            "active": active,
            "closed": closed,
            "limit": max(1, min(limit, 500)),
            "order": order,
            "ascending": ascending,
        }
        url = build_url(GAMMA_BASE_URL, "/markets", params)
        payload = self._get_json(url)
        return self._write_pull(
            source_type="polymarket_markets",
            url=url,
            request={"params": params, "docs": "https://docs.polymarket.com/api-reference/markets/list-markets"},
            payload=payload,
            evidence_sources=[self._evidence_source("Polymarket Gamma markets API", url, "PRIMARY")],
        )

    def pull_polymarket_search(self, query: str, limit_per_type: int = 10, page: int = 1) -> dict[str, Any]:
        query = query.strip()
        if not query:
            raise ValueError("query is required")
        params = {
            "q": query,
            "limit_per_type": max(1, min(limit_per_type, 50)),
            "page": max(1, page),
            "cache": True,
            "keep_closed_markets": 0,
        }
        url = build_url(GAMMA_BASE_URL, "/public-search", params)
        payload = self._get_json(url)
        return self._write_pull(
            source_type="polymarket_search",
            url=url,
            request={"query": query, "params": params, "docs": "https://docs.polymarket.com/api-reference/search/search-markets-events-and-profiles"},
            payload=payload,
            evidence_sources=[self._evidence_source("Polymarket Gamma public search API", url, "PRIMARY")],
        )

    def pull_polymarket_market_slug(
        self,
        slug: str,
        include_order_book: bool = False,
        max_books: int = 2,
    ) -> dict[str, Any]:
        slug = slug.strip()
        if not slug:
            raise ValueError("slug is required")
        market_url = build_url(GAMMA_BASE_URL, f"/markets/slug/{urllib.parse.quote(slug)}")
        market = self._get_json(market_url)
        payload: dict[str, Any] = {"market": market, "order_books": [], "order_book_errors": []}
        if include_order_book:
            token_ids = parse_clob_token_ids(market.get("clobTokenIds"))
            for token_id in token_ids[: max(0, max_books)]:
                book_url = build_url(CLOB_BASE_URL, "/book", {"token_id": token_id})
                try:
                    payload["order_books"].append({"token_id": token_id, "book": self._get_json(book_url)})
                except ContentPullError as exc:
                    payload["order_book_errors"].append({"token_id": token_id, "error": str(exc)})
        return self._write_pull(
            source_type="polymarket_market_slug",
            url=market_url,
            request={
                "slug": slug,
                "include_order_book": include_order_book,
                "max_books": max_books,
                "docs": "https://docs.polymarket.com/api-reference/markets/get-market-by-slug",
            },
            payload=payload,
            evidence_sources=[self._evidence_source("Polymarket Gamma market-by-slug API", market_url, "PRIMARY")],
        )

    def pull_clob_order_book(self, token_id: str) -> dict[str, Any]:
        token_id = token_id.strip()
        if not token_id:
            raise ValueError("token_id is required")
        url = build_url(CLOB_BASE_URL, "/book", {"token_id": token_id})
        payload = self._get_json(url)
        return self._write_pull(
            source_type="polymarket_clob_order_book",
            url=url,
            request={"token_id": token_id, "docs": "https://docs.polymarket.com/api-reference/market-data/get-order-book"},
            payload=payload,
            evidence_sources=[self._evidence_source("Polymarket CLOB order book API", url, "PRIMARY")],
        )

    def pull_url(self, url: str, source_name: str | None = None, max_chars: int = 12000) -> dict[str, Any]:
        parsed = validate_public_url(url)
        max_chars = max(500, min(max_chars, 50000))
        status, content_type, body = self.http_get(url, self.timeout, max_chars * 4)
        if len(body) > max_chars * 4:
            body = body[: max_chars * 4]
        text = body.decode("utf-8", errors="replace")
        payload: dict[str, Any] = {
            "status": status,
            "content_type": content_type,
            "source_url": url,
            "raw_bytes": len(body),
        }
        if "json" in content_type.lower():
            try:
                payload["json"] = json.loads(text)
            except json.JSONDecodeError:
                payload["text_excerpt"] = text[:max_chars]
        elif "html" in content_type.lower():
            parser = HTMLTextExtractor()
            parser.feed(text)
            payload["title"] = parser.title()
            payload["text_excerpt"] = parser.text()[:max_chars]
        else:
            payload["text_excerpt"] = text[:max_chars]

        strength = "PRIMARY" if (parsed.hostname or "").lower() in OFFICIAL_SOURCE_HOSTS else "SECONDARY"
        return self._write_pull(
            source_type="url_content",
            url=url,
            request={"source_name": source_name, "max_chars": max_chars},
            payload=payload,
            evidence_sources=[self._evidence_source(source_name or parsed.netloc, url, strength)],
        )

    def _get_json(self, url: str) -> Any:
        status, content_type, body = self.http_get(url, self.timeout, None)
        if status < 200 or status >= 300:
            raise ContentPullError(f"HTTP {status} for {url}")
        try:
            return json.loads(body.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise ContentPullError(f"non-JSON response from {url} ({content_type})") from exc

    def _write_pull(
        self,
        source_type: str,
        url: str,
        request: dict[str, Any],
        payload: Any,
        evidence_sources: list[dict[str, Any]],
    ) -> dict[str, Any]:
        pulled_at = utc_now()
        content_hash = sha256_payload({"source_type": source_type, "url": url, "request": request, "payload": payload})
        artifact = {
            "pulled_at_utc": pulled_at,
            "source_type": source_type,
            "url": url,
            "request": request,
            "payload": payload,
            "content_hash": content_hash,
            "evidence_sources": evidence_sources,
            "live_trading_allowed": False,
        }
        self.content_dir.mkdir(parents=True, exist_ok=True)
        stamp = pulled_at.replace(":", "").replace("-", "")
        artifact_path = self.content_dir / f"{stamp}-{slugify(source_type)}-{content_hash[:12]}.json"
        artifact_path.write_text(json.dumps(artifact, indent=2, sort_keys=True), encoding="utf-8")

        item_count = self._item_count(payload)
        output_payload = {
            "artifact_path": str(artifact_path),
            "content_hash": content_hash,
            "source_type": source_type,
            "item_count": item_count,
            "live_trading_allowed": False,
        }
        receipt = ReceiptLedger(self.data_dir / "receipts.jsonl").write_receipt(
            action="content_pull",
            status="pulled",
            input_payload={"source_type": source_type, "url": url, "request": request},
            output_payload=output_payload,
        )
        index_path = self.content_dir / "content_pulls.jsonl"
        index_row = {
            **output_payload,
            "pulled_at_utc": pulled_at,
            "url": url,
            "evidence_sources": evidence_sources,
            "action_receipt_hash": receipt["receipt_hash"],
        }
        with index_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(index_row, sort_keys=True) + "\n")

        return {
            "ok": True,
            "pulled_at_utc": pulled_at,
            "source_type": source_type,
            "url": url,
            "artifact_path": str(artifact_path),
            "index_path": str(index_path),
            "content_hash": content_hash,
            "item_count": item_count,
            "evidence_sources": evidence_sources,
            "action_receipt_hash": receipt["receipt_hash"],
            "live_trading_allowed": False,
        }

    def _item_count(self, payload: Any) -> int:
        if isinstance(payload, list):
            return len(payload)
        if isinstance(payload, dict):
            for key in ("markets", "events", "order_books", "tags", "profiles"):
                if isinstance(payload.get(key), list):
                    return len(payload[key])
            return 1
        return 1

    def _evidence_source(self, source: str, url: str, strength: str) -> dict[str, Any]:
        return {
            "source": source,
            "strength": strength,
            "timestamp": utc_now(),
            "url": url,
            "notes": "direct_content_api_pull",
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pull read-only Quant Desk research content into audited artifacts.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    markets = subparsers.add_parser("markets", help="Pull active Polymarket market list.")
    markets.add_argument("--limit", type=int, default=25)
    markets.add_argument("--include-closed", action="store_true")

    search = subparsers.add_parser("search", help="Search Polymarket markets/events/profiles.")
    search.add_argument("query")
    search.add_argument("--limit", type=int, default=10)

    market = subparsers.add_parser("market-slug", help="Pull one market by slug.")
    market.add_argument("slug")
    market.add_argument("--order-book", action="store_true")
    market.add_argument("--max-books", type=int, default=2)

    order_book = subparsers.add_parser("order-book", help="Pull CLOB order book by token id.")
    order_book.add_argument("token_id")

    url_parser = subparsers.add_parser("url", help="Pull a public URL excerpt into a content artifact.")
    url_parser.add_argument("url")
    url_parser.add_argument("--source-name")
    url_parser.add_argument("--max-chars", type=int, default=12000)

    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    args = parser.parse_args(argv)
    api = DirectContentAPI(data_dir=args.data_dir)

    if args.command == "markets":
        result = api.pull_polymarket_markets(limit=args.limit, closed=args.include_closed)
    elif args.command == "search":
        result = api.pull_polymarket_search(args.query, limit_per_type=args.limit)
    elif args.command == "market-slug":
        result = api.pull_polymarket_market_slug(args.slug, include_order_book=args.order_book, max_books=args.max_books)
    elif args.command == "order-book":
        result = api.pull_clob_order_book(args.token_id)
    elif args.command == "url":
        result = api.pull_url(args.url, source_name=args.source_name, max_chars=args.max_chars)
    else:
        raise ValueError(f"unsupported command: {args.command}")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
