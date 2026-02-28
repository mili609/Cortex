import json
import unittest
from pathlib import Path

from cortex.engine import CortexEngine
from cortex.main import load_discussions, load_profile


class CortexEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.base = Path(__file__).resolve().parents[1]

    def test_engine_generates_ranked_recommendations(self) -> None:
        profile = load_profile(self.base / "examples" / "profile.json")
        discussions = load_discussions(self.base / "examples" / "discussions.json")

        result = CortexEngine().analyze(profile=profile, discussions=discussions, top_n=5)
        sorted_recommendations = sorted(result.recommendations, key=lambda x: x.score, reverse=True)

        self.assertTrue(result.expertise.primary_expertise)
        self.assertEqual(len(result.recommendations), 5)
        self.assertTrue(all(0.0 <= item.score <= 1.0 for item in result.recommendations))
        self.assertEqual(result.recommendations, sorted_recommendations)
        self.assertTrue(all(item.reason for item in result.recommendations))

    def test_input_examples_are_well_formed_json(self) -> None:
        profile_payload = json.loads((self.base / "examples" / "profile.json").read_text(encoding="utf-8"))
        discussions_payload = json.loads((self.base / "examples" / "discussions.json").read_text(encoding="utf-8"))

        self.assertIsInstance(profile_payload.get("headline"), str)
        self.assertIsInstance(profile_payload.get("posts"), list)
        self.assertIsInstance(discussions_payload, list)


if __name__ == "__main__":
    unittest.main()
