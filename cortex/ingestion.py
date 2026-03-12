from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from .connectors import ConnectorError, HackerNewsConnector, NewsAPIConnector, RSSConnector, TrendConnector
from .models import DiscussionItem


@dataclass(slots=True)
class IngestionResult:
    discussions: list[DiscussionItem]
    source_counts: dict[str, int]
    errors: list[str]


class TrendIngestionService:
    def __init__(self, connectors: list[TrendConnector]) -> None:
        self.connectors = connectors

    @classmethod
    def from_config_dict(
        cls,
        config: dict,
        override_query: str | None = None,
    ) -> "TrendIngestionService":
        connectors = build_connectors(config=config, override_query=override_query)
        return cls(connectors=connectors)

    @classmethod
    def from_config_file(
        cls,
        path: Path,
        override_query: str | None = None,
    ) -> "TrendIngestionService":
        payload = json.loads(path.read_text(encoding="utf-8"))
        return cls.from_config_dict(config=payload, override_query=override_query)

    def fetch_discussions(
        self,
        max_items_per_connector: int = 60,
        max_total: int = 200,
    ) -> IngestionResult:
        source_counts: dict[str, int] = {}
        errors: list[str] = []
        merged: list[DiscussionItem] = []
        seen_fingerprints: set[str] = set()

        for connector in self.connectors:
            try:
                items = connector.fetch(max_items=max_items_per_connector)
            except ConnectorError as exc:
                errors.append(f"{connector.name}: {exc}")
                continue
            except Exception as exc:  # pragma: no cover - defensive fallback
                errors.append(f"{connector.name}: unexpected error ({exc})")
                continue

            source_counts[connector.name] = len(items)
            for item in items:
                fingerprint = _discussion_fingerprint(item.text)
                if not fingerprint or fingerprint in seen_fingerprints:
                    continue
                seen_fingerprints.add(fingerprint)
                merged.append(item)

        merged.sort(key=lambda item: item.published_at, reverse=True)
        if max_total > 0:
            merged = merged[:max_total]
        return IngestionResult(discussions=merged, source_counts=source_counts, errors=errors)


def build_connectors(config: dict, override_query: str | None = None) -> list[TrendConnector]:
    connectors: list[TrendConnector] = []
    default_query = (override_query or config.get("query") or "").strip()

    rss_cfg = config.get("rss", {})
    if rss_cfg.get("enabled", True):
        feeds = list(rss_cfg.get("feeds", []))
        if feeds:
            connectors.append(
                RSSConnector(
                    name=rss_cfg.get("name", "rss"),
                    feed_urls=feeds,
                    query=(override_query or rss_cfg.get("query") or default_query or None),
                )
            )

    news_cfg = config.get("newsapi", {})
    if news_cfg.get("enabled", False):
        api_key = news_cfg.get("api_key", "")
        api_key_env = news_cfg.get("api_key_env", "")
        if not api_key and api_key_env:
            api_key = os.getenv(api_key_env, "")
        connectors.append(
            NewsAPIConnector(
                name=news_cfg.get("name", "newsapi"),
                api_key=api_key,
                query=(override_query or news_cfg.get("query") or default_query),
                language=news_cfg.get("language", "en"),
                sort_by=news_cfg.get("sort_by", "publishedAt"),
            )
        )

    hn_cfg = config.get("hackernews", {})
    if hn_cfg.get("enabled", False):
        connectors.append(
            HackerNewsConnector(
                name=hn_cfg.get("name", "hackernews"),
                query=(override_query or hn_cfg.get("query") or default_query),
            )
        )

    return connectors


def default_live_config() -> dict:
    return {
        "query": "",
        "rss": {
            "enabled": True,
            "name": "science-rss",
            "feeds": [
                "https://news.google.com/rss/search?q=neuroscience",
                "https://www.sciencedaily.com/rss/mind_brain/neuroscience.xml",
                "https://export.arxiv.org/rss/q-bio.NC",
                "https://news.google.com/rss/search?q=site:nature.com+science",
                "https://news.google.com/rss/search?q=site:sciencedaily.com+science",
                "https://news.google.com/rss/search?q=site:sciencenews.org+science",
                "https://news.google.com/rss/search?q=site:phys.org+science",
                "https://news.google.com/rss/search?q=site:livescience.com+science",
                "https://news.google.com/rss/search?q=site:scitechdaily.com+science",
                "https://news.google.com/rss/search?q=site:snexplores.org+science",
                "https://news.google.com/rss/search?q=site:science.org+research",
                "https://news.google.com/rss/search?q=site:scientificamerican.com+science",
                "https://news.google.com/rss/search?q=site:newscientist.com+science",
                "https://news.google.com/rss/search?q=site:discovermagazine.com+science",
                "https://news.google.com/rss/search?q=site:technologyreview.com+research",
                "https://news.google.com/rss/search?q=site:eurekalert.org+science",
                "https://news.google.com/rss/search?q=site:futurity.org+research",
                "https://news.google.com/rss/search?q=site:sciencealert.com+science",
            ],
        },
        "newsapi": {
            "enabled": False,
            "name": "newsapi",
            "api_key_env": "NEWSAPI_KEY",
            "query": "",
            "language": "en",
            "sort_by": "publishedAt",
        },
        "hackernews": {
            "enabled": False,
            "name": "hackernews",
            "query": "",
        },
    }


def _discussion_fingerprint(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", text.strip().lower())
    cleaned = re.sub(r"[^a-z0-9 ]", "", cleaned)
    return cleaned[:220]

