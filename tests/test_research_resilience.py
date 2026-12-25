import unittest
from unittest.mock import Mock, patch

import requests

from main import research_topic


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


if __name__ == "__main__":
    unittest.main()
