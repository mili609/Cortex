from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from .engine import CortexEngine
from .models import DiscussionItem, ProfessionalProfileInput


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Cortex strategic topic recommendation engine")
    parser.add_argument("--profile", type=Path, required=True, help="Path to profile JSON")
    parser.add_argument("--discussions", type=Path, required=True, help="Path to discussions JSON")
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


def main() -> None:
    args = parse_args()
    profile = load_profile(args.profile)
    discussions = load_discussions(args.discussions)
    engine = CortexEngine()
    result = engine.analyze(profile=profile, discussions=discussions, top_n=args.top_n)
    print(render_result(result))


if __name__ == "__main__":
    main()

