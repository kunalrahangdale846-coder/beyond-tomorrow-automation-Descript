import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main


class OptionalGeminiFallbackTests(unittest.TestCase):
    def test_generate_script_reports_missing_key_as_recoverable_runtime_error(self):
        with patch.object(main, "API_KEY", ""), patch.object(
            main, "make_genai_client", side_effect=AssertionError("Gemini client must not be created")
        ):
            with self.assertRaisesRegex(RuntimeError, "GEMINI_API_KEY is unavailable"):
                main.generate_script("A researched science topic", [])

    def test_main_builds_linked_source_fallback_without_gemini_key(self):
        topic = "How magnetars produce powerful repeating radio bursts"
        sources = [
            {
                "title": f"Scholarly study {index}",
                "year": "2026",
                "authors": "Research collaboration",
                "type": "article",
                "url": f"https://example.org/paper-{index}",
                "abstract": (
                    "This scholarly article reports observations and analysis of magnetars, "
                    "radio bursts, magnetic fields, and high energy astrophysical processes."
                ),
            }
            for index in range(1, 4)
        ]
        fallback_script = {
            "title": "Magnetars: The Stars That Send Radio Bursts",
            "description": "A cautious, source-linked science explainer.",
            "tags": ["science", "space"],
            "scenes": [{"narration": "A magnetar is a highly magnetic neutron star."}],
            "narration_word_count": 10,
            "generation_model": "linked-source editorial fallback",
            "research_sources": sources,
        }

        with tempfile.TemporaryDirectory() as directory:
            output_dir = Path(directory)
            history_path = output_dir / "topic_history.json"
            with (
                patch.object(main, "API_KEY", ""),
                patch.object(main, "REQUESTED_TOPIC", topic),
                patch.object(main, "OUT", output_dir),
                patch.object(main, "TOPIC_HISTORY_FILE", history_path),
                patch.object(main, "make_genai_client", side_effect=AssertionError(
                    "Gemini client must not be created when no key is configured"
                )),
                patch.object(main, "research_topic", return_value=sources),
                patch.object(main, "build_fallback_script", return_value=fallback_script) as build_fallback,
                patch.object(main, "record_topic_history"),
                patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": ""}),
            ):
                main.main()

            saved_script = json.loads((output_dir / "script.json").read_text(encoding="utf-8"))
            saved_metadata = json.loads((output_dir / "video_metadata.json").read_text(encoding="utf-8"))

        build_fallback.assert_called_once()
        self.assertEqual(saved_script["generation_model"], "linked-source editorial fallback")
        self.assertEqual(len(saved_script["research_sources"]), 3)
        self.assertTrue(saved_metadata["description"].count("https://example.org/") >= 3)

    def test_no_key_and_insufficient_linked_sources_refuses_unsourced_script(self):
        topic = "A speculative claim without enough scientific sources"
        sources = [
            {
                "title": "Only one scholarly record",
                "year": "2026",
                "authors": "Research team",
                "type": "article",
                "url": "https://example.org/one-paper",
                "abstract": "A limited scientific abstract.",
            }
        ]

        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(main, "API_KEY", ""),
                patch.object(main, "REQUESTED_TOPIC", topic),
                patch.object(main, "OUT", Path(directory)),
                patch.object(main, "make_genai_client", side_effect=AssertionError(
                    "Gemini client must not be created when no key is configured"
                )),
                patch.object(main, "research_topic", return_value=sources),
                patch.object(main, "build_fallback_script") as build_fallback,
                patch.object(main, "record_topic_history"),
                patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": ""}),
            ):
                with self.assertRaisesRegex(RuntimeError, "fewer than three linked scholarly records"):
                    main.main()

            build_fallback.assert_not_called()
            self.assertFalse((Path(directory) / "script.json").exists())


if __name__ == "__main__":
    unittest.main()
