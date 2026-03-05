from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path


@dataclass(slots=True)
class TopicChange:
    topic: str
    left_score: float | None
    right_score: float | None
    delta: float | None


class RunStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def append(self, record: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=True) + "\n")

    def list_runs(self, limit: int = 30) -> list[dict]:
        if not self.path.exists():
            return []
        rows: list[dict] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        rows.sort(key=lambda item: item.get("created_at", ""), reverse=True)
        return rows[:limit]

    def get_run(self, run_id: str) -> dict | None:
        if not self.path.exists():
            return None
        for run in self.list_runs(limit=2000):
            if run.get("id") == run_id:
                return run
        return None


def compare_runs(left: dict, right: dict) -> dict:
    left_topics = {item["topic"]: float(item["score"]) for item in left.get("recommendations", [])}
    right_topics = {item["topic"]: float(item["score"]) for item in right.get("recommendations", [])}

    changes: list[TopicChange] = []
    all_topics = sorted(set(left_topics) | set(right_topics))
    for topic in all_topics:
        left_score = left_topics.get(topic)
        right_score = right_topics.get(topic)
        delta = None
        if left_score is not None and right_score is not None:
            delta = round(right_score - left_score, 2)
        changes.append(TopicChange(topic=topic, left_score=left_score, right_score=right_score, delta=delta))

    added = [change for change in changes if change.left_score is None and change.right_score is not None]
    removed = [change for change in changes if change.left_score is not None and change.right_score is None]
    persisted = [change for change in changes if change.left_score is not None and change.right_score is not None]
    persisted.sort(key=lambda item: abs(item.delta or 0.0), reverse=True)

    return {
        "left_id": left.get("id"),
        "right_id": right.get("id"),
        "left_created_at": left.get("created_at"),
        "right_created_at": right.get("created_at"),
        "added": [asdict(change) for change in added],
        "removed": [asdict(change) for change in removed],
        "changed": [asdict(change) for change in persisted],
        "generated_at": datetime.now(UTC).isoformat(),
    }
