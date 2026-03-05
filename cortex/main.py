from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from .engine import CortexEngine
from .ingestion import IngestionResult, TrendIngestionService
from .models import DiscussionItem, ProfessionalProfileInput


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Cortex strategic topic recommendation engine")
    parser.add_argument("--profile", type=Path, required=True, help="Path to profile JSON")
    source_group = parser.add_mutually_exclusive_group(required=True)
    source_group.add_argument("--discussions", type=Path, help="Path to discussions JSON")
    source_group.add_argument("--live-config", type=Path, help="Path to live ingestion config JSON")
    parser.add_argument("--live-query", type=str, default="", help="Override query used by live connectors")
    parser.add_argument("--max-live-items", type=int, default=120, help="Maximum live discussions to ingest")
    parser.add_argument("--max-items-per-connector", type=int, default=60, help="Maximum items fetched per connector")
    parser.add_argument("--top-n", type=int, default=5, help="Number of recommended topics")
    return parser.parse_args()


def load_profile(path: Path) -> ProfessionalProfileInput:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return ProfessionalProfileInput(
        headline=payload.get("headline", ""),
        posts=list(payload.get("posts", [])),
    )


def load_discussions(path: Path) -> list[DiscussionItem]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    discussions: list[DiscussionItem] = []
    for item in payload:
        raw_dt = item.get("published_at")
        published_at = _parse_datetime(raw_dt) if raw_dt else datetime.now(timezone.utc)
        discussions.append(
            DiscussionItem(
                text=item.get("text", ""),
                published_at=published_at,
                engagement=float(item.get("engagement", 0.0)),
            )
        )
    return discussions


def _parse_datetime(raw: str) -> datetime:
    clean = raw.replace("Z", "+00:00")
    value = datetime.fromisoformat(clean)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def render_result(result) -> str:
    lines = [
        f"Primary Expertise: {result.expertise.primary_expertise}",
        f"Secondary Focus: {', '.join(result.expertise.secondary_focus) if result.expertise.secondary_focus else 'N/A'}",
        f"Audience Type: {result.expertise.audience_type}",
        f"Content Style: {result.expertise.content_style_pattern}",
        "",
        "Recommended Topics:",
    ]
    for recommendation in result.recommendations:
        lines.extend(
            [
                "",
                recommendation.topic,
                f"Score: {recommendation.score:.2f}",
                f"Reason: {recommendation.reason}",
                (
                    "Signals: "
                    f"relevance={recommendation.relevance:.2f}, "
                    f"momentum={recommendation.momentum:.2f}, "
                    f"novelty={recommendation.novelty:.2f}, "
                    f"engagement={recommendation.engagement_potential:.2f}"
                ),
            ]
        )
    return "\n".join(lines)


def load_live_discussions(
    config_path: Path,
    live_query: str,
    max_live_items: int,
    max_items_per_connector: int,
) -> IngestionResult:
    service = TrendIngestionService.from_config_file(path=config_path, override_query=(live_query or None))
    return service.fetch_discussions(
        max_items_per_connector=max_items_per_connector,
        max_total=max_live_items,
    )


def main() -> None:
    args = parse_args()
    profile = load_profile(args.profile)

    if args.discussions:
        discussions = load_discussions(args.discussions)
    else:
        live_result = load_live_discussions(
            config_path=args.live_config,
            live_query=args.live_query,
            max_live_items=args.max_live_items,
            max_items_per_connector=args.max_items_per_connector,
        )
        discussions = live_result.discussions
        print(
            f"[live] discussions={len(discussions)} sources={live_result.source_counts}",
            file=sys.stderr,
        )
        for error in live_result.errors:
            print(f"[live][warning] {error}", file=sys.stderr)

    if not discussions:
        print("No discussions were loaded. Provide a valid source with recent content.", file=sys.stderr)
        raise SystemExit(2)

    engine = CortexEngine()
    result = engine.analyze(profile=profile, discussions=discussions, top_n=args.top_n)
    print(render_result(result))


if __name__ == "__main__":
    main()
