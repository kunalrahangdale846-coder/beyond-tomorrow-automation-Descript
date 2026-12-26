import unittest
from unittest.mock import Mock, patch

import requests

from main import (
    MAX_WORDS, MIN_WORDS, _build_hubble_supernova_fallback,
    _build_iss_spacewalk_thermal_fallback, _build_little_red_dots_fallback,
    _build_roman_first_images_fallback, build_fallback_script, is_iss_spacewalk_thermal_topic,
    make_prompt, research_topic,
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
        self.assertIn("two of four fluid-line connections", all_narration)
        self.assertIn("spare pump has not been installed yet", all_narration)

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

    def test_generation_prompt_uses_the_same_measured_duration_budget(self):
        prompt = make_prompt("A science topic", [])
        self.assertIn("95-110 spoken words", prompt)
        self.assertIn("12-17 spoken words", prompt)
        self.assertIn("Never pad the narration", prompt)

if __name__ == "__main__":
    unittest.main()
