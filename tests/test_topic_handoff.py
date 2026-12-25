import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from select_trending_topic import _write_no_selection_report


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


if __name__ == "__main__":
    unittest.main()
