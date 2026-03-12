import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cortex.connectors import _normalize_discussion_text, parse_feed_entries
from cortex.history import RunStore, compare_runs
from cortex.ingestion import TrendIngestionService
from cortex.models import DiscussionItem


class _FakeConnector:
    def __init__(self, name: str, items: list[DiscussionItem]) -> None:
        self.name = name
        self._items = items

    def fetch(self, max_items: int = 50) -> list[DiscussionItem]:
        return self._items[:max_items]


class IngestionTests(unittest.TestCase):
    def test_ingestion_dedupes_and_sorts(self) -> None:
        now = datetime.now(UTC)
        connector_a = _FakeConnector(
            name="a",
            items=[
                DiscussionItem(text="Neurotech policy update", published_at=now - timedelta(hours=1), engagement=5),
                DiscussionItem(text="BCI clinical trial design", published_at=now - timedelta(hours=2), engagement=3),
            ],
        )
        connector_b = _FakeConnector(
            name="b",
            items=[
                DiscussionItem(text="Neurotech policy update", published_at=now - timedelta(hours=1), engagement=8),
                DiscussionItem(text="Closed loop stimulation debate", published_at=now - timedelta(minutes=15), engagement=4),
            ],
        )
        service = TrendIngestionService(connectors=[connector_a, connector_b])
        result = service.fetch_discussions(max_items_per_connector=10, max_total=10)

        self.assertEqual(result.source_counts, {"a": 2, "b": 2})
        self.assertEqual(len(result.discussions), 3)
        self.assertEqual(result.discussions[0].text, "Closed loop stimulation debate")
        self.assertEqual(result.errors, [])

    def test_parse_feed_entries_supports_rss_and_atom(self) -> None:
        rss_payload = """<?xml version='1.0'?>
<rss version='2.0'><channel><item><title>A</title><description>B</description><pubDate>Tue, 03 Mar 2026 10:00:00 GMT</pubDate></item></channel></rss>
"""
        atom_payload = """<?xml version='1.0'?>
<feed xmlns='http://www.w3.org/2005/Atom'><entry><title>X</title><summary>Y</summary><updated>2026-03-03T10:00:00Z</updated></entry></feed>
"""
        rss_entries = parse_feed_entries(rss_payload)
        atom_entries = parse_feed_entries(atom_payload)

        self.assertEqual(rss_entries[0].title, "A")
        self.assertEqual(atom_entries[0].title, "X")
        self.assertIsNotNone(rss_entries[0].published_at.tzinfo)
        self.assertIsNotNone(atom_entries[0].published_at.tzinfo)

    def test_normalize_discussion_text_strips_html_and_feed_noise(self) -> None:
        raw = "Neuroscience - Science News <a href='https://news.google.com/rss/articles/ABC'>link</a> &nbsp; font color"
        cleaned = _normalize_discussion_text(raw)

        self.assertIn("Neuroscience", cleaned)
        self.assertIn("Science", cleaned)
        self.assertNotIn("<a", cleaned)
        self.assertNotIn("http", cleaned)
        self.assertNotIn("nbsp", cleaned.lower())
        self.assertNotIn("font", cleaned.lower())
        self.assertNotIn("color", cleaned.lower())


class HistoryTests(unittest.TestCase):
    def test_run_store_and_compare(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "runs.jsonl"
            store = RunStore(path)
            run_a = {
                "id": "a",
                "created_at": "2026-02-28T10:00:00+00:00",
                "recommendations": [
                    {"topic": "Topic 1", "score": 0.80},
                    {"topic": "Topic 2", "score": 0.70},
                ],
            }
            run_b = {
                "id": "b",
                "created_at": "2026-02-28T11:00:00+00:00",
                "recommendations": [
                    {"topic": "Topic 1", "score": 0.85},
                    {"topic": "Topic 3", "score": 0.65},
                ],
            }
            store.append(run_a)
            store.append(run_b)

            rows = store.list_runs(limit=10)
            self.assertEqual(rows[0]["id"], "b")
            self.assertEqual(store.get_run("a")["id"], "a")

            comparison = compare_runs(run_a, run_b)
            self.assertEqual(comparison["left_id"], "a")
            self.assertEqual(comparison["right_id"], "b")
            self.assertEqual(len(comparison["added"]), 1)
            self.assertEqual(len(comparison["removed"]), 1)
            self.assertEqual(comparison["changed"][0]["topic"], "Topic 1")


if __name__ == "__main__":
    unittest.main()

