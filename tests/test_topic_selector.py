from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest

from topic_selector import (
    DIRECT_SCIENCE_FEEDS,
    TOPIC_SELECTOR_VERSION,
    build_fallback_candidates,
    load_topic_history,
    record_topic_history,
    score_topic_candidates,
    informative_tokens,
)


NOW = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)


def article(
    article_id: int,
    title: str,
    publisher: str,
    hours_old: float,
    feed: str = "space_astronomy",
) -> dict:
    published = NOW - timedelta(hours=hours_old)
    return {
        "id": article_id,
        "title": title,
        "url": f"https://example.org/{article_id}",
        "published": published.isoformat(),
        "age_hours": hours_old,
        "publisher": publisher,
        "publisher_key": publisher.lower(),
        "feed": feed,
    }


class TopicScoringTests(unittest.TestCase):
    def setUp(self) -> None:
        self.headlines = [
            article(0, "NASA Webb telescope spots massive black hole in tiny red galaxy", "Reuters", 8),
            article(1, "James Webb finds black hole inside a little red dot galaxy", "BBC", 17),
            article(2, "Astronomers explain how Webb measured a black hole in a red galaxy", "Nature News", 28, "general_science"),
            article(3, "New quantum computer sets an unrelated laboratory benchmark", "Science Daily", 12, "physics_quantum"),
        ]

    def test_nasa_space_station_primary_feed_is_included(self) -> None:
        feeds = {
            (name, url, publisher, category)
            for name, url, publisher, category in DIRECT_SCIENCE_FEEDS
        }
        self.assertEqual(
            DIRECT_SCIENCE_FEEDS[0],
            (
                "nasa_space_station",
                "https://www.nasa.gov/blogs/spacestation/feed/",
                "NASA",
                "space_astronomy",
            ),
        )

    def test_nasa_dot_gov_alias_is_not_counted_as_a_second_publisher(self) -> None:
        headlines = [
            article(
                0,
                "NASA astronauts complete second spacewalk for pump module replacement",
                "NASA",
                2,
            ),
            article(
                1,
                "NASA.gov astronauts install spare pump during second ISS spacewalk",
                "NASA.gov",
                3,
            ),
            article(
                2,
                "Astronauts complete second spacewalk for ISS cooling pump replacement",
                "Phys.org",
                4,
            ),
        ]
        ranked = score_topic_candidates([{
            "topic": "Astronauts complete second spacewalk for pump module replacement",
            "headline_ids": [0, 1, 2],
        }], headlines, [], now=NOW)
        self.assertEqual(len(ranked), 1)
        self.assertEqual(ranked[0]["publisher_count"], 2)
        self.assertEqual(ranked[0]["trusted_publisher_count"], 2)
        self.assertEqual(set(ranked[0]["independent_publishers"]), {"nasa", "phys org"})

    def test_nasa_completion_source_outside_six_display_headlines_still_supersedes_prep(self) -> None:
        completion_url = (
            "https://www.nasa.gov/blogs/spacestation/2026/12/27/"
            "spacewalkers-successfully-install-spare-pump-module/"
        )
        completion = [
            article(0, "Astronauts Complete Second Spacewalk for Pump Module Replacement", "NASA", 1),
            article(1, "Astronauts install spare pump after second ISS spacewalk", "Reuters", 2),
            article(2, "NASA astronauts complete pump replacement spacewalk", "BBC", 3),
            article(3, "Second ISS spacewalk completes cooling pump installation", "Phys.org", 4),
            article(4, "Astronauts finish second spacewalk on station pump replacement", "New Scientist", 5),
            article(5, "ISS astronauts complete pump module replacement during spacewalk", "AP News", 6),
            article(6, "Second spacewalk successfully installs the station spare pump", "The Guardian", 7),
            article(7, "NASA confirms spare pump installed after ISS spacewalk", "Spaceflight Now", 8),
            article(8, "Spacewalkers Successfully Install Spare Pump Module", "NASA", 40),
        ]
        completion[0]["url"] = "https://news.google.com/rss/articles/nasa-completion-headline"
        completion[-1]["url"] = completion_url
        preparation = [
            article(20, "Astronauts Prep for Spacewalk to Continue Thermal Repairs", "NASA", 1),
            article(21, "ISS crew prepare second spacewalk to replace cooling pump", "Reuters", 2),
            article(22, "Astronauts prepare for thermal repair spacewalk at ISS", "Phys.org", 3),
        ]
        candidates = [
            {
                "topic": "Astronauts Prep for Spacewalk to Continue Thermal Repairs",
                "headline_ids": [20, 21, 22],
            },
            {
                "topic": "Astronauts Complete Second Spacewalk for Pump Module Replacement",
                "headline_ids": list(range(9)),
            },
        ]
        ranked = score_topic_candidates(
            candidates, completion + preparation, [], now=NOW
        )
        self.assertEqual(len(ranked), 1)
        self.assertIn("Complete Second Spacewalk", ranked[0]["topic"])
        self.assertEqual(len(ranked[0]["supporting_headlines"]), 6)
        self.assertNotIn("_all_supporting_headlines", ranked[0])

    def test_prep_cluster_is_retitled_when_nasa_completion_is_in_its_supporting_evidence(self) -> None:
        completion_title = "Astronauts Complete Second Spacewalk for Pump Module Replacement"
        headlines = [
            article(0, completion_title, "NASA (.gov)", 1),
            article(
                1,
                "Second Spacewalk Begins to Replace Failed Pump Module",
                "NASA",
                3,
            ),
            article(
                2,
                "Astronauts prepare for thermal repair spacewalk at ISS",
                "Phys.org",
                4,
            ),
        ]
        headlines[0]["url"] = (
            "https://news.google.com/rss/articles/nasa-completion-report"
        )
        headlines[0]["summary"] = (
            "Astronauts complete the second spacewalk and install the spare pump module."
        )
        headlines[1]["summary"] = (
            "NASA astronauts continued replacing the failed external cooling-loop pump module."
        )
        ranked = score_topic_candidates(
            [{
                "topic": "Astronauts Prep for Spacewalk to Continue Thermal Repairs",
                "headline_ids": [0, 1, 2],
            }],
            headlines,
            [],
            now=NOW,
        )
        self.assertEqual(len(ranked), 1)
        self.assertEqual(ranked[0]["topic"], completion_title)

    def test_nasa_second_spacewalk_completion_outranks_older_first_spacewalk_coverage(self) -> None:
        headlines = [
            article(0, "Astronauts Complete Second Spacewalk for Pump Module Replacement", "NASA", 1),
            article(1, "Astronauts install spare pump after second ISS spacewalk", "Reuters", 2),
            article(2, "NASA astronauts complete pump replacement spacewalk", "BBC", 3),
            article(3, "Astronauts Complete First Spacewalk for Thermal Repairs", "NASA", 60),
            article(4, "BBC reports crew finish first ISS thermal-repair spacewalk", "BBC", 61),
            article(5, "First station repair spacewalk completes thermal work", "Phys.org", 62),
        ]
        candidates = [
            {
                "topic": "Astronauts Complete First Spacewalk for Thermal Repairs",
                "headline_ids": [3, 4, 5],
            },
            {
                "topic": "Astronauts Complete Second Spacewalk for Pump Module Replacement",
                "headline_ids": [0, 1, 2],
            },
        ]
        ranked = score_topic_candidates(candidates, headlines, [], now=NOW)
        self.assertEqual(len(ranked), 2)
        self.assertIn("Complete Second Spacewalk", ranked[0]["topic"])
        self.assertNotIn("_current_iss_pump_completion", ranked[0])
        self.assertNotIn("_all_supporting_headlines", ranked[0])

    def test_preparation_topic_remains_when_no_authoritative_completion_evidence_exists(self) -> None:
        headlines = [
            article(0, "Astronauts Prep for Spacewalk to Continue Thermal Repairs", "NASA", 1),
            article(1, "ISS crew prepare second spacewalk to replace cooling pump", "Reuters", 2),
            article(2, "Astronauts prepare for thermal repair spacewalk at ISS", "Phys.org", 3),
        ]
        ranked = score_topic_candidates([{
            "topic": "Astronauts Prep for Spacewalk to Continue Thermal Repairs",
            "headline_ids": [0, 1, 2],
        }], headlines, [], now=NOW)
        self.assertEqual(len(ranked), 1)
        self.assertIn("Prep for Spacewalk", ranked[0]["topic"])

    def test_independent_recent_coverage_is_ranked(self) -> None:
        candidates = [{
            "topic": "Webb telescope black hole in a red galaxy",
            "reason": "Multiple publishers reported the same Webb observation.",
            "headline_ids": [0, 1, 2],
        }]
        ranked = score_topic_candidates(candidates, self.headlines, [], now=NOW)
        self.assertEqual(len(ranked), 1)
        self.assertEqual(ranked[0]["publisher_count"], 3)
        self.assertEqual(ranked[0]["headline_count"], 3)
        self.assertGreater(ranked[0]["score"], 0.5)

    def test_iss_and_spacewalk_aliases_support_one_topic(self) -> None:
        topic = "International Space Station cooling pump repair spacewalk"
        headlines = [
            article(0, "NASA astronauts conduct ISS spacewalk to repair station hardware", "NASA", 8),
            article(1, "ISS maintenance work addresses a failing cooling pump", "Phys.org", 14),
            article(2, "Spacewalks help repair the ISS cooling pump", "New Scientist", 21),
        ]
        topic_terms = informative_tokens(topic)
        self.assertIn("iss", topic_terms)
        self.assertIn("spacewalk", informative_tokens("ISS astronauts perform a spacewalk"))
        ranked = score_topic_candidates([{
            "topic": topic,
            "headline_ids": [0, 1, 2],
        }], headlines, [], now=NOW)
        self.assertEqual(len(ranked), 1)
        self.assertEqual(ranked[0]["publisher_count"], 3)
        self.assertEqual(ranked[0]["trusted_publisher_count"], 3)

    def test_generic_mission_name_without_story_specific_terms_is_rejected(self) -> None:
        topic = "Scientific research on the International Space Station"
        headlines = [
            article(0, "Christmas in Low Earth Orbit", "NASA", 8),
            article(1, "Life aboard the International Space Station", "BBC", 12),
            article(2, "Astronauts mark a holiday on the ISS", "New Scientist", 18),
        ]
        ranked = score_topic_candidates([{
            "topic": topic,
            "headline_ids": [0, 1, 2],
        }], headlines, [], now=NOW)
        self.assertEqual(ranked, [])

    def test_two_direct_matches_from_two_trusted_publishers_are_eligible(self) -> None:
        ranked = score_topic_candidates([{
            "topic": "Webb telescope black hole in a red galaxy",
            "headline_ids": [0, 1],
        }], self.headlines, [], now=NOW)
        self.assertEqual(len(ranked), 1)
        self.assertEqual(ranked[0]["publisher_count"], 2)
        self.assertEqual(ranked[0]["trusted_publisher_count"], 2)
        self.assertEqual(ranked[0]["headline_count"], 2)

    def test_three_publishers_with_two_trusted_sources_are_eligible(self) -> None:
        headlines = [
            article(0, "NASA Webb telescope detects black hole in a red galaxy", "Nature", 8),
            article(1, "Webb black hole discovery in red galaxy explained", "The Register", 18),
            article(2, "Astronomers study Webb black hole in red galaxy", "New Scientist", 30),
        ]
        ranked = score_topic_candidates([{
            "topic": "Webb black hole in a red galaxy",
            "headline_ids": [0, 1, 2],
        }], headlines, [], now=NOW)
        self.assertEqual(len(ranked), 1)
        self.assertEqual(ranked[0]["publisher_count"], 3)
        self.assertEqual(ranked[0]["trusted_publisher_count"], 2)

    def test_single_publisher_candidate_is_rejected(self) -> None:
        headlines = [
            article(0, "NASA Webb telescope discovers black hole in red galaxy", "Reuters", 8),
            article(1, "Webb black hole observation explained by Reuters", "Reuters", 12),
        ]
        ranked = score_topic_candidates([{
            "topic": "Webb telescope black hole in red galaxy",
            "headline_ids": [0, 1],
        }], headlines, [], now=NOW)
        self.assertEqual(ranked, [])

    def test_weakly_grounded_topic_is_rejected(self) -> None:
        ranked = score_topic_candidates([{
            "topic": "A cure for every disease is coming",
            "headline_ids": [0, 1, 2],
        }], self.headlines, [], now=NOW)
        self.assertEqual(ranked, [])

    def test_recent_duplicate_topic_is_rejected(self) -> None:
        history = [{
            "topic": "Webb telescope black hole in a red galaxy",
            "selected_at": (NOW - timedelta(days=5)).isoformat(),
            "selector_version": TOPIC_SELECTOR_VERSION,
        }]
        ranked = score_topic_candidates([{
            "topic": "Webb black hole in a red galaxy",
            "headline_ids": [0, 1, 2],
        }], self.headlines, history, now=NOW)
        self.assertEqual(ranked, [])

    def test_old_topic_can_be_selected_again_after_cooldown(self) -> None:
        history = [{
            "topic": "Webb telescope black hole in a red galaxy",
            "selected_at": (NOW - timedelta(days=30)).isoformat(),
            "selector_version": TOPIC_SELECTOR_VERSION,
        }]
        ranked = score_topic_candidates([{
            "topic": "Webb black hole in a red galaxy",
            "headline_ids": [0, 1, 2],
        }], self.headlines, history, now=NOW)
        self.assertEqual(len(ranked), 1)

    def test_unrelated_headline_cannot_lend_support_to_a_cluster(self) -> None:
        ranked = score_topic_candidates([{
            "topic": "Webb black hole in a red galaxy",
            "headline_ids": [0, 1, 3],
        }], self.headlines, [], now=NOW)
        # The two Webb articles independently qualify; the quantum-computer item
        # must not be counted toward the topic's direct-support headline count.
        self.assertEqual(len(ranked), 1)
        self.assertEqual(ranked[0]["headline_count"], 2)
        self.assertEqual(ranked[0]["publisher_count"], 2)

    def test_company_and_trade_press_only_candidate_is_rejected(self) -> None:
        launch_headlines = [
            article(0, "Mistral launches Discovery team to build open AI for scientists", "Mistral AI", 8, "general_science"),
            article(1, "Mistral Discovery creates new scientific research team", "EU Startups", 12, "general_science"),
            article(2, "Mistral takes aim at closed AI ecosystems with research division", "Unite.AI", 16, "general_science"),
            article(3, "Mistral Discovery targets cheaper AI for scientific research", "eWeek", 20, "general_science"),
            article(4, "Mistral announces new open-science model initiative", "CASRAI", 24, "general_science"),
        ]
        ranked = score_topic_candidates([{
            "topic": "The launch of Mistral Discovery for open science AI",
            "headline_ids": [0, 1, 2, 3, 4],
        }], launch_headlines, [], now=NOW)
        self.assertEqual(ranked, [])

    def test_fallback_clustering_finds_cross_publisher_story(self) -> None:
        candidates = build_fallback_candidates(self.headlines)
        selected = score_topic_candidates(candidates, self.headlines, [], now=NOW)
        self.assertTrue(any(item["publisher_count"] >= 2 for item in selected))

    def test_old_selector_history_does_not_block_new_evidence_rules(self) -> None:
        history = [{
            "topic": "Webb telescope black hole in a red galaxy",
            "selected_at": (NOW - timedelta(days=2)).isoformat(),
            "selector_version": "1.0",
        }]
        ranked = score_topic_candidates([{
            "topic": "Webb black hole in a red galaxy",
            "headline_ids": [0, 1, 2],
        }], self.headlines, history, now=NOW)
        self.assertEqual(len(ranked), 1)

    def test_history_persists_iso_dates_and_recent_topics(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ".cache" / "topic_history.json"
            record_topic_history(path, "A new science topic", selected_at=NOW)
            history = load_topic_history(path)
            self.assertEqual(len(history), 1)
            self.assertEqual(history[0]["topic"], "A new science topic")
            self.assertIsNotNone(datetime.fromisoformat(history[0]["selected_at"]))


if __name__ == "__main__":
    unittest.main()
