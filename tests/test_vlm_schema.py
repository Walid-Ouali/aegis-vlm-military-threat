"""Run from the project root: .venv\\Scripts\\python -m unittest tests.test_vlm_schema"""
import unittest

from backend.vlm_analyzer import TacticalAssessment, drop_cut_sentence


class SchemaTest(unittest.TestCase):
    def test_free_text_is_bounded(self):
        # Unbounded text lets the VLM loop until the JSON is cut off
        props = TacticalAssessment.model_json_schema()["properties"]
        self.assertIn("maxLength", props["tactical_summary"])
        self.assertIn("maxLength", props["recommended_action"])
        self.assertIn("maxItems", props["detected_weapons_or_gear"])
        self.assertIn("maxLength", props["detected_weapons_or_gear"]["items"])

    def test_unfinished_sentence_is_dropped(self):
        self.assertEqual(drop_cut_sentence("Area is calm. No weap"), "Area is calm.")
        self.assertEqual(drop_cut_sentence("Area is calm."), "Area is calm.")
        self.assertEqual(drop_cut_sentence("No full stop"), "No full stop")


if __name__ == "__main__":
    unittest.main()
