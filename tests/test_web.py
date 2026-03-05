import json
import tempfile
import unittest
from pathlib import Path

from cortex.web import CortexWebApp


class WebAppTests(unittest.TestCase):
    def test_profile_persistence_and_query_inference(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            app = CortexWebApp(data_dir=Path(temp_dir))
            self.assertEqual(app.get_linkedin_profile(), {})

            payload = {
                "headline": "Senior Translational Neuroscience Researcher | Brain Computer Interfaces",
                "posts": ["Post A", "Post B"],
            }
            app.linkedin_profile_path.write_text(json.dumps(payload), encoding="utf-8")
            loaded = app.get_linkedin_profile()
            self.assertEqual(loaded["headline"], payload["headline"])

            query = app._infer_live_query(payload["headline"])  # noqa: SLF001 - internal deterministic helper
            self.assertIn("translational", query)
            self.assertIn("neuroscience", query)

    def test_normalize_posts_supports_list_and_multiline_text(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            app = CortexWebApp(data_dir=Path(temp_dir))
            normalized_list = app._normalize_posts([" One ", "", "Two"])  # noqa: SLF001
            normalized_text = app._normalize_posts("Line 1\n\nLine 2")  # noqa: SLF001
            self.assertEqual(normalized_list, ["One", "Two"])
            self.assertEqual(normalized_text, ["Line 1", "Line 2"])

    def test_suggest_from_linkedin_falls_back_when_live_empty(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            app = CortexWebApp(data_dir=Path(temp_dir))
            app.linkedin_profile_path.write_text(
                json.dumps(
                    {
                        "profile_url": "https://www.linkedin.com/in/example/",
                        "headline": "AI Product Leader in Healthcare",
                        "posts": [
                            "We launched ambient scribing for clinicians.",
                            "Interoperability and workflow safety matter for adoption.",
                        ],
                    }
                ),
                encoding="utf-8",
            )

            payload = {
                "top_n": 3,
                "live_config": {
                    "query": "",
                    "rss": {"enabled": False, "feeds": []},
                    "newsapi": {"enabled": False},
                    "hackernews": {"enabled": False},
                },
            }
            run = app.suggest_from_linkedin(payload)

            self.assertTrue(run["recommendations"])
            self.assertEqual(run["source_mode"], "linkedin-fallback-profile")
            self.assertGreater(run["source_counts"].get("profile_fallback", 0), 0)
            self.assertTrue(any("fallback" in err for err in run["errors"]))


if __name__ == "__main__":
    unittest.main()

