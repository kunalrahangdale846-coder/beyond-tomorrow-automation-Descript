import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import main


class OptionalGeminiFallbackTests(unittest.TestCase):
    def setUp(self):
        main.GEMINI_QUOTA_EXHAUSTED = False
    def test_hbm4e_fallback_keeps_the_topic_specific_and_caveated(self):
        topic = "Mass Production of High-Bandwidth Memory (HBM) Chips"
        script = main.build_fallback_script(topic, [])
        narration = " ".join(scene["narration"] for scene in script["scenes"])
        queries = [
            shot["search_query"]
            for scene in script["scenes"]
            for shot in scene["shots"]
        ]

        self.assertEqual(script["generation_model"],
                         "SK hynix and Reuters HBM4E source-specific editorial fallback")
        self.assertEqual(len(script["scenes"]), 7)
        self.assertTrue(all(len(scene["shots"]) == 2 for scene in script["scenes"]))
        self.assertGreaterEqual(script["narration_word_count"], main.MIN_WORDS)
        # The seven-scene Short must stay within the normal Edge TTS-safe budget.
        self.assertTrue(95 <= script["narration_word_count"] <= 110)
        self.assertEqual(len(set(queries)), 14)
        self.assertIn("December twenty-seventh", narration)
        self.assertIn("Reuters noted that SK hynix had not announced a customer shipment timetable", narration)
        self.assertTrue(any("news/asia-pacific" in source["url"] or "reuters.com" in source["url"]
                            for source in script["research_sources"]))
        self.assertTrue(all("HBM4E" in scene["fact_note"] or "HBM" in scene["fact_note"]
                            for scene in script["scenes"]))

        prompt = main.make_prompt(topic, [])
        self.assertIn("HBM4E / HIGH-BANDWIDTH MEMORY STORY LOCK", prompt)
        self.assertIn("generic server racks", prompt)

    def test_generate_script_reports_missing_key_as_recoverable_runtime_error(self):
        with patch.object(main, "API_KEY", ""), patch.object(
            main, "make_genai_client", side_effect=AssertionError("Gemini client must not be created")
        ):
            with self.assertRaisesRegex(RuntimeError, "GEMINI_API_KEY is unavailable"):
                main.generate_script("A researched science topic", [])

    def test_main_uses_primary_and_independent_hbm4e_sources_without_openalex_or_gemini(self):
        topic = "SK hynix begins mass production of 8-High HBM4E with over 16Gbps speeds"

        with tempfile.TemporaryDirectory() as directory:
            output_dir = Path(directory)
            history_path = output_dir / "topic_history.json"
            with (
                patch.object(main, "API_KEY", ""),
                patch.object(main, "REQUESTED_TOPIC", topic),
                patch.object(main, "OUT", output_dir),
                patch.object(main, "TOPIC_HISTORY_FILE", history_path),
                patch.object(main, "research_topic", side_effect=AssertionError(
                    "OpenAlex must not block the current HBM4E primary-source fallback"
                )) as research,
                patch.object(main, "make_genai_client", side_effect=AssertionError(
                    "Gemini must not be created in quota-free HBM4E production"
                )),
                patch.object(main, "record_topic_history"),
                patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": "", "TOPIC_SELECTION_FILE": ""}),
            ):
                main.main()

            saved_script = json.loads((output_dir / "script.json").read_text(encoding="utf-8"))
            saved_metadata = json.loads((output_dir / "video_metadata.json").read_text(encoding="utf-8"))

        research.assert_not_called()
        self.assertEqual(saved_script["generation_model"],
                         "SK hynix and Reuters HBM4E source-specific editorial fallback")
        self.assertEqual(len(saved_script["scenes"]), 7)
        self.assertEqual(saved_script["narration_word_count"], 110)
        self.assertEqual(len(saved_script["research_sources"]), 3)
        self.assertTrue(any("news.skhynix.com" in item["url"] for item in saved_script["research_sources"]))
        self.assertTrue(any("reuters.com" in item["url"] for item in saved_script["research_sources"]))
        self.assertEqual(saved_metadata["selected_topic"], topic)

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
        # Three direct scholarly records plus the explicit provenance record
        # describing the OpenAlex-only research synthesis.
        self.assertEqual(len(saved_script["research_sources"]), 4)
        self.assertIn(
            "OpenAlex scholarly research fallback",
            saved_script["research_sources"][-1]["title"],
        )
        self.assertTrue(saved_metadata["description"].count("https://example.org/") >= 3)

    def test_gemini_authentication_failure_is_classified_as_terminal(self):
        self.assertTrue(main.is_gemini_authentication_error(RuntimeError("403 PERMISSION_DENIED")))
        self.assertTrue(main.is_gemini_authentication_error(RuntimeError("API key not valid")))
        self.assertFalse(main.is_gemini_authentication_error(RuntimeError("temporary server error")))

    def test_topic_editor_stops_after_quota_timeout_or_auth_failure(self):
        headlines = [
            {
                "id": index,
                "title": f"Science development headline {index}",
                "publisher": f"Publisher {index}",
                "published": "2026-12-26T10:00:00Z",
                "feed": "science",
                "url": f"https://example.org/news-{index}",
            }
            for index in range(1, 4)
        ]
        topic = "A specific, sourced astronomy discovery"
        ranked = [{
            "topic": topic,
            "score": 0.91,
            "publisher_count": 3,
            "headline_count": 3,
        }]
        decision = {
            "topic": topic,
            "trend_score": 0.91,
            "publisher_count": 3,
            "headline_count": 3,
            "mean_headline_age_hours": 4.0,
            "reason": "Three independent publishers covered the same discovery.",
        }
        failures = (
            RuntimeError("429 RESOURCE_EXHAUSTED"),
            TimeoutError("Gemini request deadline exceeded"),
            RuntimeError("403 PERMISSION_DENIED"),
        )

        for failure in failures:
            with self.subTest(failure=str(failure)):
                generate = Mock(side_effect=failure)
                client = SimpleNamespace(models=SimpleNamespace(generate_content=generate))
                main.GEMINI_QUOTA_EXHAUSTED = False
                with (
                    patch.dict(os.environ, {"GEMINI_TOPIC_MAX_CALLS": "1"}),
                    patch.object(main, "fetch_recent_headlines", return_value=headlines),
                    patch.object(main, "load_topic_history", return_value=[]),
                    patch.object(main, "score_topic_candidates", return_value=ranked),
                    patch.object(main, "build_selection_decision", return_value=dict(decision)),
                ):
                    selected, _, _ = main.discover_trending_topic(client)

                self.assertEqual(selected, topic)
                self.assertEqual(generate.call_count, 1)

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
