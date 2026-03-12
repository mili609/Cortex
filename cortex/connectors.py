from __future__ import annotations

import html
import json
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Protocol

from .models import DiscussionItem


HTTP_TIMEOUT_SECONDS = 12
DEFAULT_USER_AGENT = "Cortex/1.0 (+https://local.cortex)"


class ConnectorError(RuntimeError):
    pass


class TrendConnector(Protocol):
    name: str

    def fetch(self, max_items: int = 50) -> list[DiscussionItem]:
        ...


@dataclass(slots=True)
class RSSConnector:
    name: str
    feed_urls: list[str]
    query: str | None = None

    def fetch(self, max_items: int = 50) -> list[DiscussionItem]:
        query_terms = self._query_terms(self.query)
        items: list[DiscussionItem] = []
        for url in self.feed_urls:
            feed_text = _http_get_text(url)
            entries = parse_feed_entries(feed_text)
            for entry in entries:
                merged_text = _normalize_discussion_text(
                    " ".join(part for part in [entry.title, entry.summary] if part).strip()
                )
                if not merged_text:
                    continue
                if query_terms and not any(term in merged_text.lower() for term in query_terms):
                    continue
                items.append(
                    DiscussionItem(
                        text=merged_text,
                        published_at=entry.published_at,
                        engagement=0.0,
                    )
                )
                if len(items) >= max_items:
                    return items
        return items

    def _query_terms(self, query: str | None) -> list[str]:
        if not query:
            return []
        return [token.strip().lower() for token in query.split() if token.strip()]


@dataclass(slots=True)
class NewsAPIConnector:
    name: str
    api_key: str
    query: str
    language: str = "en"
    sort_by: str = "publishedAt"

    def fetch(self, max_items: int = 50) -> list[DiscussionItem]:
        if not self.api_key:
            raise ConnectorError("NewsAPI connector requires an API key.")
        if not self.query:
            raise ConnectorError("NewsAPI connector requires a query.")

        params = urllib.parse.urlencode(
            {
                "q": self.query,
                "language": self.language,
                "sortBy": self.sort_by,
                "pageSize": str(max(1, min(100, max_items))),
            }
        )
        url = f"https://newsapi.org/v2/everything?{params}"
        payload = json.loads(_http_get_text(url, headers={"X-Api-Key": self.api_key}))
        status = payload.get("status")
        if status != "ok":
            message = payload.get("message", "Unknown NewsAPI error")
            raise ConnectorError(f"NewsAPI returned status={status}: {message}")

        items: list[DiscussionItem] = []
        for article in payload.get("articles", []):
            text = " ".join(part for part in [article.get("title", ""), article.get("description", "")] if part).strip()
            if not text:
                continue
            published_at = parse_datetime(article.get("publishedAt"))
            items.append(DiscussionItem(text=text, published_at=published_at, engagement=0.0))
            if len(items) >= max_items:
                break
        return items


@dataclass(slots=True)
class HackerNewsConnector:
    name: str
    query: str

    def fetch(self, max_items: int = 50) -> list[DiscussionItem]:
        if not self.query:
            raise ConnectorError("Hacker News connector requires a query.")

        params = urllib.parse.urlencode(
            {
                "query": self.query,
                "tags": "story",
                "hitsPerPage": str(max(1, min(100, max_items))),
            }
        )
        url = f"https://hn.algolia.com/api/v1/search_by_date?{params}"
        payload = json.loads(_http_get_text(url))
        hits = payload.get("hits", [])

        items: list[DiscussionItem] = []
        for hit in hits:
            title = hit.get("title") or hit.get("story_title") or ""
            snippet = hit.get("story_text") or ""
            text = " ".join(part for part in [title, snippet] if part).strip()
            if not text:
                continue
            points = float(hit.get("points") or 0.0)
            comments = float(hit.get("num_comments") or 0.0)
            engagement = max(0.0, points + comments)
            created_at = parse_datetime(hit.get("created_at"))
            items.append(DiscussionItem(text=text, published_at=created_at, engagement=engagement))
            if len(items) >= max_items:
                break
        return items


@dataclass(slots=True)
class FeedEntry:
    title: str
    summary: str
    published_at: datetime


def parse_feed_entries(feed_text: str) -> list[FeedEntry]:
    try:
        root = ET.fromstring(feed_text)
    except ET.ParseError as exc:
        raise ConnectorError(f"Invalid RSS/Atom feed payload: {exc}") from exc

    entries: list[FeedEntry] = []
    channel_items = root.findall("./channel/item")
    if channel_items:
        for item in channel_items:
            title = _xml_text(item.find("title"))
            summary = _xml_text(item.find("description"))
            pub_raw = _xml_text(item.find("pubDate")) or _xml_text(item.find("date"))
            entries.append(FeedEntry(title=title, summary=summary, published_at=parse_datetime(pub_raw)))
        return entries

    atom_entries = root.findall("{http://www.w3.org/2005/Atom}entry")
    for entry in atom_entries:
        title = _xml_text(entry.find("{http://www.w3.org/2005/Atom}title"))
        summary = _xml_text(entry.find("{http://www.w3.org/2005/Atom}summary")) or _xml_text(
            entry.find("{http://www.w3.org/2005/Atom}content")
        )
        updated = _xml_text(entry.find("{http://www.w3.org/2005/Atom}updated")) or _xml_text(
            entry.find("{http://www.w3.org/2005/Atom}published")
        )
        entries.append(FeedEntry(title=title, summary=summary, published_at=parse_datetime(updated)))
    return entries


def parse_datetime(raw: str | None) -> datetime:
    if not raw:
        return datetime.now(UTC)
    cleaned = raw.strip()
    try:
        value = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
    except ValueError:
        try:
            value = parsedate_to_datetime(cleaned)
        except (TypeError, ValueError):
            return datetime.now(UTC)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _http_get_text(url: str, headers: dict[str, str] | None = None) -> str:
    request_headers = {"User-Agent": DEFAULT_USER_AGENT}
    if headers:
        request_headers.update(headers)
    request = urllib.request.Request(url, headers=request_headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
            charset = response.headers.get_content_charset() or "utf-8"
            return response.read().decode(charset, errors="replace")
    except Exception as exc:
        raise ConnectorError(f"Failed to fetch url={url}: {exc}") from exc


def _xml_text(node: ET.Element | None) -> str:
    if node is None or node.text is None:
        return ""
    return " ".join(node.text.split())


def _normalize_discussion_text(text: str) -> str:
    normalized = html.unescape(text)
    normalized = re.sub(r"<[^>]+>", " ", normalized)
    normalized = re.sub(r"https?://\S+", " ", normalized)
    normalized = re.sub(r"\b(?:rss/articles|font|color|nbsp|href|google|news)\b", " ", normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"[^a-zA-Z0-9 .,:;()\-+/]", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized

