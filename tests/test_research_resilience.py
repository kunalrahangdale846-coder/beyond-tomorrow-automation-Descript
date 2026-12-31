import unittest
from unittest.mock import Mock, patch

import requests

from main import (
    MAX_WORDS, MIN_WORDS, _build_gemini_model_code_theft_fallback,
    _build_hubble_supernova_fallback, _build_iss_spacewalk_thermal_fallback,
    _build_little_red_dots_fallback, _build_roman_first_images_fallback,
    build_fallback_script, is_factory_robotics_topic, is_gemini_model_code_theft_topic,
    is_iss_spacewalk_thermal_topic, make_prompt, research_topic, validate_script,
)


class ResearchResilienceTests(unittest.TestCase):
    def test_openalex_429_retries_then_recovers(self):
        words = (
            "This research presents observations and analysis of astrophysical objects, "
            "their physical properties, energetic processes, measured spectra, and implications "
            "for understanding stellar evolution and high energy environments."
        ).split()
        abstract_index = {word: [index] for index, word in enumerate(words)}
        work = {
            "title": "Observations of a high energy star cluster",
            "publication_year": 2026,
            "type": "article",
            "authorships": [],
            "primary_location": {"landing_page_url": "https://example.org/paper"},
            "doi": None,
            "abstract_inverted_index": abstract_index,
        }
        limited = Mock(status_code=429, headers={"Retry-After": "0"})
        recovered = Mock(status_code=200, headers={})
        recovered.json.return_value = {"results": [work]}
        recovered.raise_for_status.return_value = None

        with (
            patch("main.requests.get", side_effect=[limited, recovered]) as get,
            patch("main.time.sleep") as sleep,
        ):
            sources = research_topic("high energy star cluster")

        self.assertEqual(get.call_count, 2)
        sleep.assert_called_once()
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]["title"], work["title"])
        self.assertEqual(sources[0]["url"], "https://example.org/paper")


    def test_gemini_code_theft_topic_detector_is_specific(self):
        self.assertTrue(is_gemini_model_code_theft_topic("Theft of Gemini AI model code"))
        self.assertTrue(is_gemini_model_code_theft_topic("Google Gemini code stolen in cyber intrusion"))
        self.assertTrue(is_gemini_model_code_theft_topic(
            "Hacker steals Google's powerful AI code, feds search for attacker"
        ))
        self.assertTrue(is_gemini_model_code_theft_topic(
            "Google's AI model source code was stolen by hackers"
        ))
        self.assertFalse(is_gemini_model_code_theft_topic("Gemini launches a new AI feature"))
        self.assertFalse(is_gemini_model_code_theft_topic("AI model security trends"))
        self.assertFalse(is_gemini_model_code_theft_topic("Google launches new AI tools"))

    def test_gemini_code_theft_fallback_uses_primary_and_independent_reporting(self):
        topic = "Theft of Gemini AI model code"
        data = _build_gemini_model_code_theft_fallback(topic)
        self.assertEqual(len(data["scenes"]), 7)
        self.assertEqual(sum(len(scene["shots"]) for scene in data["scenes"]), 14)
        self.assertTrue(95 <= data["narration_word_count"] <= 110)
        urls = {source["url"] for source in data["research_sources"]}
        self.assertIn(
            "https://blog.google/innovation-and-ai/technology/safety-security/unauthorized-exfiltration-testing-environment/",
            urls,
        )
        self.assertIn(
            "https://www.reuters.com/business/what-we-know-about-hack-that-hit-googles-ai-models-2026-12-30/",
            urls,
        )
        self.assertIn("https://apnews.com/article/a51f30e04f8287febea1b03cefcbf938", urls)
        narration = " ".join(scene["narration"] for scene in data["scenes"]).lower()
        self.assertIn("employee credential", narration)
        self.assertIn("unreleased models were not accessed", narration)
        self.assertIn("full scope of stolen code", narration)
        self.assertNotIn("model weights were stolen", narration)
        self.assertFalse(any("openalex" in url for url in urls))
        self.assertTrue(all(
            shot["visual_role"] == "contextual_ai_security_broll"
            for scene in data["scenes"] for shot in scene["shots"]
        ))

    def test_hbm4e_fallback_fits_the_safe_edge_tts_short_duration_budget(self):
        from main import _build_hbm4e_fallback

        script = _build_hbm4e_fallback(
            "SK hynix starts HBM4E chip production as Samsung rivalry intensifies"
        )
        self.assertEqual(len(script["scenes"]), 7)
        self.assertTrue(95 <= script["narration_word_count"] <= 110)
        self.assertLessEqual(script["narration_word_count"], 110)
        narration = " ".join(scene["narration"] for scene in script["scenes"]).lower()
        self.assertIn("not a customer shipment", narration)
        self.assertIn("company", narration)
        self.assertIn("customer shipment timetable", narration)
        self.assertIn("company-reported figures", narration)
        self.assertEqual(len(script["research_sources"]), 3)
        self.assertTrue(all(len(scene["shots"]) == 2 for scene in script["scenes"]))

    def test_spacewalk_topic_uses_nasa_primary_source_fallback(self):
        topic = "Astronauts Complete First Spacewalk for Thermal Repairs"
        self.assertTrue(is_iss_spacewalk_thermal_topic(topic))
        data = _build_iss_spacewalk_thermal_fallback(topic)
        self.assertEqual(len(data["scenes"]), 7)
        self.assertEqual(sum(len(scene["shots"]) for scene in data["scenes"]), 14)
        self.assertTrue(MIN_WORDS <= data["narration_word_count"] <= MAX_WORDS)
        self.assertEqual(len(data["research_sources"]), 5)
        self.assertTrue(all(
            source["url"].startswith("https://www.nasa.gov/")
            for source in data["research_sources"]
        ))
        all_narration = " ".join(scene["narration"] for scene in data["scenes"])
        self.assertIn("Two of four fluid lines came free", all_narration)
        self.assertIn("spare pump has not been installed", all_narration)

    def test_broad_international_space_station_spacewalk_topic_uses_fallback(self):
        self.assertTrue(is_iss_spacewalk_thermal_topic(
            "International Space Station spacewalk repairs"
        ))
        data = _build_iss_spacewalk_thermal_fallback(
            "International Space Station spacewalk repairs"
        )
        self.assertEqual(len(data["scenes"]), 7)
        self.assertEqual(len(data["research_sources"]), 5)
        self.assertIn(
            "no earlier than december twenty-seventh",
            " ".join(scene["narration"] for scene in data["scenes"]).lower(),
        )

    def test_unrelated_science_topic_does_not_enter_spacewalk_fallback(self):
        self.assertFalse(is_iss_spacewalk_thermal_topic("NASA Webb Little Red Dots and QSO1"))


    def test_every_editorial_fallback_fits_the_realistic_short_voice_budget(self):
        generic_sources = [{
            "title": "Ocean salinity observations",
            "year": "2026",
            "url": "https://example.org/ocean-salinity",
            "abstract": "Researchers measured changing ocean salinity patterns using repeated satellite and field observations.",
        }]
        scripts = [
            _build_iss_spacewalk_thermal_fallback("ISS thermal repair spacewalk"),
            _build_hubble_supernova_fallback("Hubble supernova observations"),
            _build_roman_first_images_fallback("Roman telescope first images"),
            _build_little_red_dots_fallback("Webb Little Red Dots QSO1"),
            build_fallback_script("Ocean salinity measurements and climate research", generic_sources),
        ]
        for script in scripts:
            with self.subTest(title=script["title"]):
                self.assertTrue(MIN_WORDS <= script["narration_word_count"] <= MAX_WORDS)
                self.assertEqual(len(script["scenes"]), 7)
                self.assertTrue(all(len(scene["shots"]) == 2 for scene in script["scenes"]))

    def test_europe_factory_robotics_fallback_stays_on_topic_and_has_primary_sources(self):
        topic = "Europe bets on factory know-how in AI robot race against US, China"
        data = build_fallback_script(topic, [{
            "title": "OpenAlex scholarly research fallback",
            "year": "2026",
            "url": "https://openalex.org/W1234567890;https://openalex.org/W1234567891;https://openalex.org/W1234567892",
            "type": "scholarly-record synthesis; human fact-check required",
        }])
        self.assertEqual(len(data["scenes"]), 7)
        self.assertTrue(95 <= data["narration_word_count"] <= 110)
        self.assertEqual(sum(len(scene["shots"]) for scene in data["scenes"]), 14)
        self.assertTrue(all(
            any(term in shot["search_query"].lower() for term in (
                "robot", "robotic", "humanoid", "actuator", "assembly line", "production line",
                "machine tending", "factory automation",
            ))
            for scene in data["scenes"] for shot in scene["shots"]
        ))
        urls = {source.get("url") for source in data["research_sources"]}
        self.assertIn(
            "https://www.reuters.com/world/china/europe-bets-factory-know-how-ai-robot-race-against-us-china-2026-12-23/",
            urls,
        )
        self.assertIn(
            "https://www.schaeffler.com/en/investor-relations/events-publications/ir-releases/ir_releases_detail.jsp?id=88159810",
            urls,
        )

    def test_factory_robotics_validator_rejects_cloud_computing_visual_drift(self):
        topic = "Europe bets on factory know-how in AI robot race against US, China"
        data = build_fallback_script(topic, [])
        data["scenes"][4]["shots"][0]["search_query"] = "cloud computing data flow network"
        with self.assertRaisesRegex(ValueError, "Scene 5, shot 1 is off-topic"):
            validate_script(data, topic=topic)

    def test_generation_prompt_uses_the_same_measured_duration_budget(self):
        prompt = make_prompt("A science topic", [])
        self.assertIn("95-110 spoken words", prompt)
        self.assertIn("12-17 spoken words", prompt)
        self.assertIn("Never pad the narration", prompt)

if __name__ == "__main__":
    unittest.main()
