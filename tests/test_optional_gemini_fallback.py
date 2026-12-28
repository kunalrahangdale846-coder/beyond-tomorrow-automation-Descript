import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import main


class OptionalGeminiFallbackTests(unittest.TestCase):
    def test_latest_nasa_completion_headline_overrides_preparation_topic(self):
        decision = {
            "topic": "Astronauts Prep for Spacewalk to Continue Thermal Repairs",
            "supporting_headlines": [
                {
                    "title": "Astronauts Complete Second Spacewalk for Pump Module Replacement",
                    "publisher": "NASA",
                    "url": (
                        "https://www.nasa.gov/blogs/spacestation/2026/12/27/"
                        "spacewalkers-successfully-install-spare-pump-module/"
                    ),
                },
            ],
        }
        self.assertTrue(
            main.selection_confirms_dec27_pump_installation(
                decision,
                decision["supporting_headlines"],
            )
        )

    def test_preparation_headline_without_nasa_completion_evidence_does_not_override(self):
        supporting = [
            {
                "title": "Astronauts Prep for Spacewalk to Continue Thermal Repairs",
                "publisher": "NASA",
                "url": (
                    "https://www.nasa.gov/blogs/spacestation/2026/12/27/"
                    "astronauts-prep-for-spacewalk-to-continue-thermal-repairs/"
                ),
            },
            {
                "title": "Astronauts to take second spacewalk to replace ISS cooling pump",
                "publisher": "Phys.org",
                "url": "https://phys.org/news/2026-12-astronauts-spacewalk-iss-cooling.html",
            },
        ]
        self.assertFalse(
            main.selection_confirms_dec27_pump_installation({}, supporting)
        )

    def test_main_supersedes_preparation_label_when_nasa_reports_pump_installation(self):
        preparation_topic = "Astronauts Prep for Spacewalk to Continue Thermal Repairs"
        supporting = [
            {
                "title": "Astronauts Complete Second Spacewalk for Pump Module Replacement",
                "publisher": "NASA",
                "url": (
                    "https://www.nasa.gov/blogs/spacestation/2026/12/27/"
                    "spacewalkers-successfully-install-spare-pump-module/"
                ),
                "published": "2026-12-27T18:56:46+00:00",
            },
            {
                "title": "Astronauts to take second spacewalk to replace ISS cooling pump",
                "publisher": "Phys.org",
                "url": "https://phys.org/news/2026-12-astronauts-spacewalk-iss-cooling.html",
                "published": "2026-12-26T20:52:03+00:00",
            },
        ]
        decision = {
            "topic": preparation_topic,
            "selected_at": "2026-12-27T21:19:40+00:00",
            "selection_method": "deterministic headline clustering and evidence scoring",
            "trend_score": 0.7942,
            "headline_count": 10,
            "publisher_count": 3,
            "reason": "Preparation headline cluster includes NASA's later completion report.",
            "supporting_headlines": supporting,
        }
        with tempfile.TemporaryDirectory() as directory:
            output_dir = Path(directory)
            with (
                patch.object(main, "API_KEY", ""),
                patch.object(main, "REQUESTED_TOPIC", ""),
                patch.object(main, "OUT", output_dir),
                patch.object(main, "TOPIC_HISTORY_FILE", output_dir / "topic_history.json"),
                patch.object(main, "discover_trending_topic", return_value=(
                    preparation_topic, supporting, decision
                )),
                patch.object(main, "record_topic_history"),
                patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": ""}),
            ):
                main.main()
            script = json.loads((output_dir / "script.json").read_text(encoding="utf-8"))
            metadata = json.loads((output_dir / "video_metadata.json").read_text(encoding="utf-8"))
            selection = json.loads((output_dir / "topic_selection.json").read_text(encoding="utf-8"))

        self.assertEqual(
            script["generation_model"],
            "NASA-primary-source Dec-27 completed-installation editorial fallback",
        )
        self.assertEqual(
            script["selected_topic"],
            "Astronauts Complete Second Spacewalk for Pump Module Replacement",
        )
        self.assertEqual(
            selection["editorial_topic"],
            "Astronauts Complete Second Spacewalk for Pump Module Replacement",
        )
        self.assertEqual(
            selection["discovery_topic"],
            preparation_topic,
        )
        narration = " ".join(scene["narration"] for scene in script["scenes"]).lower()
        self.assertIn("four fluid lines still need connecting", narration)
        self.assertIn("ISS Spare Pump Installed", metadata["title"])

    def test_completed_dec_27_iss_pump_story_uses_current_installation_fallback(self):
        topic = "Astronauts Complete Second Spacewalk for Pump Module Replacement"
        script = main._build_iss_second_spacewalk_installation_fallback(topic)
        narration = " ".join(scene["narration"] for scene in script["scenes"]).lower()

        self.assertEqual(script["generation_model"], "NASA-primary-source Dec-27 completed-installation editorial fallback")
        self.assertEqual(len(script["scenes"]), 7)
        self.assertGreaterEqual(script["narration_word_count"], main.MIN_WORDS)
        self.assertLessEqual(script["narration_word_count"], main.MAX_WORDS)
        self.assertIn("installed the spare", narration)
        self.assertIn("four fluid lines still need connecting", narration)
        self.assertIn("no earlier than december twenty-ninth", narration)
        self.assertNotIn("spare pump has not been installed", narration)
        self.assertIn(
            "https://www.nasa.gov/blogs/spacestation/2026/12/27/spacewalkers-successfully-install-spare-pump-module/",
            " ".join(item["url"] for item in script["research_sources"]),
        )

    def test_completed_pump_topic_is_routed_to_specific_fallback(self):
        topic = "Astronauts Complete Second Spacewalk for Pump Module Replacement"
        script = main.build_fallback_script(topic, [])
        self.assertEqual(
            script["generation_model"],
            "NASA-primary-source Dec-27 completed-installation editorial fallback",
        )

    def test_completed_pump_topic_rejects_stale_dec_24_script_claims(self):
        topic = "Astronauts Complete Second Spacewalk for Pump Module Replacement"
        script = main._build_iss_second_spacewalk_installation_fallback(topic)
        script["scenes"][5]["narration"] = "The spare pump has not been installed."
        with self.assertRaisesRegex(ValueError, "stale Dec-24 repair-state claims"):
            main.validate_current_iss_pump_status(topic, script)

    def test_main_uses_current_dec_27_fallback_for_completed_pump_topic(self):
        topic = "Astronauts Complete Second Spacewalk for Pump Module Replacement"
        with tempfile.TemporaryDirectory() as directory:
            output_dir = Path(directory)
            with (
                patch.object(main, "API_KEY", ""),
                patch.object(main, "REQUESTED_TOPIC", topic),
                patch.object(main, "OUT", output_dir),
                patch.object(main, "TOPIC_HISTORY_FILE", output_dir / "topic_history.json"),
                patch.object(main, "record_topic_history"),
                patch.dict(os.environ, {"TOPIC_SELECTION_FILE": "", "GITHUB_STEP_SUMMARY": ""}),
            ):
                main.main()

            script = json.loads((output_dir / "script.json").read_text(encoding="utf-8"))
            metadata = json.loads((output_dir / "video_metadata.json").read_text(encoding="utf-8"))

        self.assertEqual(
            script["generation_model"],
            "NASA-primary-source Dec-27 completed-installation editorial fallback",
        )
        self.assertEqual(script["selected_topic"], topic)
        self.assertIn("four fluid lines still need connecting", " ".join(
            scene["narration"] for scene in script["scenes"]
        ).lower())
        self.assertIn("ISS Spare Pump Installed", metadata["title"])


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
                with (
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
