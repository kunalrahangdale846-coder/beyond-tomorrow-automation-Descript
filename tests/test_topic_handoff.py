import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from select_trending_topic import _write_no_selection_report
from main import load_upstream_topic_selection


class TopicHandoffTests(unittest.TestCase):
    def test_no_qualified_topic_writes_an_empty_topic_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output_dir = root / "output"
            output_dir.mkdir()
            github_output = root / "github_output.txt"
            step_summary = root / "step_summary.md"

            with (
                patch("select_trending_topic.OUT", output_dir),
                patch("select_trending_topic.TOPIC_HISTORY_FILE", root / ".cache" / "topic_history.json"),
                patch.dict(os.environ, {
                    "GITHUB_OUTPUT": str(github_output),
                    "GITHUB_STEP_SUMMARY": str(step_summary),
                }),
            ):
                _write_no_selection_report("No current candidate met the evidence threshold.")

            output_lines = github_output.read_text(encoding="utf-8").splitlines()
            self.assertEqual(output_lines[0], "topic=")
            self.assertEqual(output_lines[1], "selection_status=no_qualified_topic")
            self.assertTrue((output_dir / "topic_selection.json").is_file())
            self.assertIn("No topic selected", step_summary.read_text(encoding="utf-8"))


    def test_upstream_topic_selection_preserves_independent_publisher_evidence(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "topic_selection.json"
            report = {
                "selected_topic": "Astronauts Complete First Spacewalk for Thermal Repairs",
                "decision": {
                    "topic": "Astronauts Complete First Spacewalk for Thermal Repairs",
                    "publisher_count": 2,
                    "headline_count": 4,
                    "supporting_headlines": [
                        {"title": "NASA report one", "url": "https://nasa.gov/one", "publisher": "NASA"},
                        {"title": "Space news report", "url": "https://example.com/two", "publisher": "Space News"},
                        {"title": "NASA report three", "url": "https://nasa.gov/three", "publisher": "NASA"},
                    ],
                },
            }
            path.write_text(json.dumps(report), encoding="utf-8")
            decision, headlines = load_upstream_topic_selection(
                report["selected_topic"], path
            )
            self.assertEqual(decision["publisher_count"], 2)
            self.assertEqual(len(headlines), 3)
            self.assertEqual({item["publisher"] for item in headlines}, {"NASA", "Space News"})

    def test_upstream_topic_selection_rejects_topic_mismatch(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "topic_selection.json"
            path.write_text(json.dumps({
                "selected_topic": "Different topic",
                "decision": {"supporting_headlines": []},
            }), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "does not match"):
                load_upstream_topic_selection("Requested topic", path)

    def test_upstream_topic_selection_rejects_single_publisher_evidence(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "topic_selection.json"
            path.write_text(json.dumps({
                "selected_topic": "Test topic",
                "decision": {
                    "supporting_headlines": [
                        {"title": "One", "url": "https://a.test/1", "publisher": "Same"},
                        {"title": "Two", "url": "https://a.test/2", "publisher": "Same"},
                    ],
                },
            }), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "two independent publishers"):
                load_upstream_topic_selection("Test topic", path)

if __name__ == "__main__":
    unittest.main()
