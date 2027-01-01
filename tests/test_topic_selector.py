from __future__ import annotations

from datetime import datetime, timedelta, timezone
import requests
from pathlib import Path
import tempfile
import unittest

from topic_selector import (
    TOPIC_SELECTOR_VERSION,
    GENERIC_TOPIC_TERMS,
    build_fallback_candidates,
    load_topic_history,
    record_topic_history,
    score_topic_candidates,
    informative_tokens,
    classify_topic_area,
    SCIENCE_FEEDS,
    DIRECT_SCIENCE_FEEDS,
    GOOGLE_NEWS_RSS,
    fetch_recent_headlines,
    _publisher_is_trusted_independent,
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
        self.assertEqual(ranked[0]["trusted_publisher_count"], 3)

    def test_supporting_coverage_older_than_96_hours_is_rejected(self) -> None:
        headlines = [
            article(0, "NASA Webb telescope spots massive black hole in tiny red galaxy", "Reuters", 110),
            article(1, "James Webb finds black hole inside a little red dot galaxy", "BBC", 124),
            article(2, "Astronomers explain how Webb measured a black hole in a red galaxy", "Nature News", 132, "general_science"),
        ]
        ranked = score_topic_candidates([{
            "topic": "Webb telescope black hole in a red galaxy",
            "headline_ids": [0, 1, 2],
        }], headlines, [], now=NOW)
        self.assertEqual(ranked, [])

    def test_well_corroborated_coverage_within_96_hours_is_eligible(self) -> None:
        headlines = [
            article(0, "NASA Webb telescope spots massive black hole in tiny red galaxy", "Reuters", 78),
            article(1, "James Webb finds black hole inside a little red dot galaxy", "BBC", 84),
            article(2, "Astronomers explain how Webb measured a black hole in a red galaxy", "Nature News", 90, "general_science"),
        ]
        ranked = score_topic_candidates([{
            "topic": "Webb telescope black hole in a red galaxy",
            "headline_ids": [0, 1, 2],
        }], headlines, [], now=NOW)
        self.assertEqual(len(ranked), 1)
        self.assertEqual(ranked[0]["publisher_count"], 3)
        self.assertEqual(ranked[0]["trusted_publisher_count"], 3)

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

    def test_year_end_listicle_cluster_is_rejected_as_one_story(self) -> None:
        headlines = [
            article(0, "Top Molecular Biology Stories of 2026", "The Scientist", 4, "life_sciences"),
            article(1, "Top Genetics Stories of 2026", "The Scientist", 96, "life_sciences"),
            article(2, "The Top 5 Robotics Stories of 2026", "IEEE Spectrum", 120, "robotics_automation"),
            article(3, "The Ten Most Significant Science Stories of 2026", "Smithsonian Magazine", 144, "general_science"),
        ]
        ranked = score_topic_candidates([{
            "topic": "Top Molecular Biology Stories of 2026",
            "headline_ids": [0, 1, 2, 3],
        }], headlines, [], now=NOW)
        self.assertEqual(ranked, [])

    def test_roundup_headline_cannot_support_a_specific_discovery(self) -> None:
        headlines = [
            article(0, "Webb telescope detects black hole in tiny red galaxy", "Reuters", 8),
            article(1, "Astronomers explain Webb black hole in red galaxy", "BBC", 17),
            article(2, "Top Astronomy Stories of 2026 includes Webb discoveries", "Nature News", 28),
        ]
        ranked = score_topic_candidates([{
            "topic": "Webb telescope black hole in a red galaxy",
            "headline_ids": [0, 1, 2],
        }], headlines, [], now=NOW)
        self.assertEqual(len(ranked), 1)
        self.assertEqual(ranked[0]["headline_count"], 2)

    def test_ai_in_your_brain_topic_rejects_unrelated_privacy_and_sleep_headlines(self) -> None:
        headlines = [
            article(
                0,
                "PlayStation privacy policy: 3 ways AI uses your data",
                "Shattered",
                5,
                "artificial_intelligence",
            ),
            article(
                1,
                "Get Ready for AI in Your Brain",
                "WIRED",
                4,
                "artificial_intelligence",
            ),
            article(
                2,
                "How white and pink noise really affect your sleep and your brain",
                "New Scientist",
                8,
                "life_sciences",
            ),
        ]
        ranked = score_topic_candidates([{
            "topic": "Get Ready for AI in Your Brain",
            "headline_ids": [0, 1, 2],
        }], headlines, [], now=NOW)
        self.assertEqual(ranked, [])

    def test_generic_editorial_words_are_not_story_specific_terms(self) -> None:
        terms = informative_tokens("Get Ready for AI in Your Brain")
        self.assertEqual(terms - GENERIC_TOPIC_TERMS, {"brain"})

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

    def test_dark_matter_context_cannot_merge_unrelated_cosmic_lensing_stories(self) -> None:
        # Two independent publishers discuss dark matter generally, but only
        # ScienceDaily reports the specific cosmic-light distortion/lensing angle.
        headlines = [
            {
                **article(
                    0,
                    "Unusual high-energy nuclear recoil leads to a theory of a new fundamental force",
                    "Phys.org",
                    2,
                    "physics_quantum",
                ),
                "summary": "A new theory may explain dark matter through an unusual nuclear recoil and a proposed fundamental force.",
            },
            {
                **article(
                    1,
                    "Strange distortions in cosmic light could unmask dark matter",
                    "ScienceDaily",
                    24,
                    "space_astronomy",
                ),
                "summary": "Wave-like dark matter may leave fingerprints in light from distant cosmic objects through gravitational lensing.",
            },
            {
                **article(
                    2,
                    "New particle recoil results revive a theory of dark matter",
                    "Reuters",
                    30,
                    "physics_quantum",
                ),
                "summary": "Researchers discuss a possible dark matter signal in nuclear recoil data; the report does not cover telescope observations.",
            },
        ]
        ranked = score_topic_candidates([{
            "topic": "Dark matter detected through cosmic light distortions",
            "headline_ids": [0, 1, 2],
        }], headlines, [], now=NOW)
        self.assertEqual(
            ranked,
            [],
            "Only one publisher supports the cosmic-light-distortion angle; broad dark-matter overlap is insufficient.",
        )

    def test_direct_technology_rss_recovers_when_google_news_returns_503(self) -> None:
        class FakeResponse:
            def __init__(self, content: bytes, status_code: int = 200) -> None:
                self.content = content
                self.status_code = status_code

            def raise_for_status(self) -> None:
                if self.status_code >= 400:
                    raise requests.HTTPError(f"HTTP {self.status_code} from fake Google News")

        def rss_item(title: str, slug: str) -> bytes:
            item = f"""
            <item>
              <title>{title}</title>
              <link>https://publisher.example/{slug}</link>
              <pubDate>2026-12-25T11:00:00Z</pubDate>
              <description>Anthropic removed the Claude Desktop telemetry module following privacy criticism. The company said the test module did not read message or document content.</description>
            </item>
            """
            return f"<rss><channel>{item}</channel></rss>".encode("utf-8")

        class FakeSession:
            def get(self, url: str, **kwargs: object) -> FakeResponse:
                if url == GOOGLE_NEWS_RSS:
                    return FakeResponse(b"<rss><channel /></rss>", status_code=503)
                if url == "https://feeds.bbci.co.uk/news/technology/rss.xml":
                    return FakeResponse(rss_item(
                        "Anthropic removes Claude Desktop telemetry module after privacy criticism",
                        "bbc-claude-privacy",
                    ))
                if url == "https://www.theverge.com/rss/index.xml":
                    return FakeResponse(rss_item(
                        "Claude Desktop removes hidden device telemetry module after privacy backlash",
                        "verge-claude-privacy",
                    ))
                return FakeResponse(b"<rss><channel /></rss>")

        headlines = fetch_recent_headlines(now=NOW, session=FakeSession())
        self.assertEqual(len(headlines), 2)
        self.assertEqual(
            {item["publisher"] for item in headlines},
            {"BBC News", "The Verge"},
        )
        self.assertTrue(all(item["discovery_source"] == "direct_rss" for item in headlines))
        selected = score_topic_candidates([{
            "topic": "Anthropic Claude Desktop telemetry privacy criticism",
            "headline_ids": [item["id"] for item in headlines],
        }], headlines, [], now=NOW)
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["publisher_count"], 2)
        self.assertEqual(selected[0]["trusted_publisher_count"], 2)

    def test_direct_rss_fallback_includes_major_technology_publishers(self) -> None:
        feeds = {name: (url, publisher, category)
                 for name, url, publisher, category in DIRECT_SCIENCE_FEEDS}
        for name, publisher in (
            ("bbc_technology", "BBC News"),
            ("guardian_technology", "The Guardian"),
            ("the_verge_technology", "The Verge"),
            ("ars_technica", "Ars Technica"),
            ("techcrunch", "TechCrunch"),
            ("mit_technology_review", "MIT Technology Review"),
            ("wired_technology", "WIRED"),
        ):
            with self.subTest(feed=name):
                self.assertIn(name, feeds)
                self.assertEqual(feeds[name][1], publisher)
                self.assertEqual(feeds[name][2], "frontier_technology")

    def test_targeted_ai_privacy_and_model_security_search_lanes_exist(self) -> None:
        queries = dict(SCIENCE_FEEDS)
        self.assertIn("ai_product_privacy", queries)
        self.assertIn("ai_model_security", queries)
        self.assertIn("telemetry", queries["ai_product_privacy"].lower())
        self.assertIn("privacy", queries["ai_product_privacy"].lower())
        self.assertIn("code theft", queries["ai_model_security"].lower())
        self.assertIn("security breach", queries["ai_model_security"].lower())

    def test_dedicated_hbm_feed_is_prioritized_before_the_broad_semiconductor_feed(self) -> None:
        names = [name for name, _query in SCIENCE_FEEDS]
        self.assertLess(names.index("ai_memory_hbm"), names.index("semiconductors_computing"))
        query = dict(SCIENCE_FEEDS)["ai_memory_hbm"].lower()
        self.assertIn("hbm4e", query)
        self.assertIn("high-bandwidth memory", query)

    def test_trusted_publisher_allowlist_includes_technology_and_biomedical_press(self) -> None:
        for publisher in (
            "The Robot Report", "Tom's Hardware", "Semiconductor Engineering",
            "STAT News", "Fierce Biotech", "MIT Technology Review",
            "South China Morning Post", "Yonhap News Agency",
            "Korea JoongAng Daily", "Nikkei Asia",
        ):
            with self.subTest(publisher=publisher):
                self.assertTrue(_publisher_is_trusted_independent(
                    publisher, "new developments in robotics and technology"
                ))

    def test_channel_topics_cover_both_science_and_frontier_technology(self) -> None:
        feed_names = {name for name, _query in SCIENCE_FEEDS}
        self.assertIn("space_astronomy", feed_names)
        self.assertIn("artificial_intelligence", feed_names)
        self.assertIn("semiconductors_computing", feed_names)
        self.assertIn("robotics_automation", feed_names)
        self.assertIn("cybersecurity", feed_names)

    def test_editorial_area_classifier_recognizes_chip_ai_and_space_stories(self) -> None:
        self.assertEqual(
            classify_topic_area("SK hynix begins HBM4E memory mass production"),
            "chips_computing",
        )
        self.assertEqual(
            classify_topic_area("A new generative AI model changes software engineering"),
            "artificial_intelligence",
        )
        self.assertEqual(
            classify_topic_area("NASA astronauts complete an ISS spacewalk"),
            "space_astronomy",
        )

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
