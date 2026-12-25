import unittest
from unittest.mock import Mock, patch

import requests

from main import _build_iss_spacewalk_thermal_fallback, is_iss_spacewalk_thermal_topic, research_topic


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
        self.assertTrue(125 <= data["narration_word_count"] <= 155)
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
            "no earlier than December twenty-seventh",
            " ".join(scene["narration"] for scene in data["scenes"]).lower(),
        )

    def test_unrelated_science_topic_does_not_enter_spacewalk_fallback(self):
        self.assertFalse(is_iss_spacewalk_thermal_topic("NASA Webb Little Red Dots and QSO1"))

if __name__ == "__main__":
    unittest.main()
