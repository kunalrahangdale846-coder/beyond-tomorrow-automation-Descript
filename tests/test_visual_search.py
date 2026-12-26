import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from render_video import (
    create_fallback_visual,
    curiosity_curated_video,
    curiosity_photo_source_order,
    is_curiosity_topic,
    is_iss_spacewalk_topic,
    iss_spacewalk_visual_queries,
    local_source_relevance_score,
    local_visual_quality_score,
    normalize_visual_qa_verdict,
    openverse_tag_match_score,
    pixabay_tag_match_score,
    visual_query_variants,
)


class VisualSearchTests(unittest.TestCase):
    def test_black_hole_search_expands_to_cinematic_subject_terms(self):
        variants = visual_query_variants({
            "search_query": "Black hole accretion disk and event horizon"
        })
        joined = " | ".join(variants).lower()
        self.assertIn("black hole", joined)
        self.assertIn("accretion disk", joined)
        self.assertIn("gravitational lensing", joined)
        self.assertIn("event horizon", joined)

    def test_pixabay_fused_blackhole_tag_matches_two_word_search(self):
        score = pixabay_tag_match_score(
            "black hole accretion disk",
            "blackhole, accretion, disk, deep space",
        )
        self.assertGreaterEqual(score, 4)

    def test_unrelated_pixabay_tags_do_not_match_black_hole_search(self):
        score = pixabay_tag_match_score(
            "black hole accretion disk",
            "forest, landscape, mountain, sunset",
        )
        self.assertLess(score, 2)


    def test_openverse_scores_direct_black_hole_metadata(self):
        score = openverse_tag_match_score(
            "M87 black hole event horizon",
            {
                "title": "Event Horizon Telescope image of M87",
                "tags": [{"name": "black hole"}, {"name": "accretion disk"}],
            },
        )
        self.assertGreaterEqual(score, 3)

    def test_visual_qa_accepts_a_list_containing_one_verdict(self):
        verdict = normalize_visual_qa_verdict(
            '[{"relevant": true, "score": 0.94, "visual_quality": 0.88, "depicted": "black hole"}]'
        )
        self.assertTrue(verdict["relevant"])
        self.assertEqual(verdict["score"], 0.94)
        self.assertEqual(verdict["visual_quality"], 0.88)

    def test_visual_qa_list_fails_closed_if_any_frame_is_irrelevant(self):
        verdict = normalize_visual_qa_verdict([
            {"relevant": True, "score": 0.91, "visual_quality": 0.9},
            {"relevant": False, "score": 0.20, "visual_quality": 0.8},
        ])
        self.assertFalse(verdict["relevant"])
        self.assertEqual(verdict["score"], 0.20)

    def test_curiosity_topic_uses_curated_mars_media(self):
        self.assertTrue(is_curiosity_topic(
            "Scientific exploration and operations of the Curiosity Mars rover"
        ))
        self.assertFalse(is_curiosity_topic("Perseverance rover finds an ancient lake"))

    def test_curiosity_boxwork_queries_prioritize_nasa_boxwork_panoramas(self):
        choices = curiosity_photo_source_order("Curiosity boxwork ridges and geological patterns")
        self.assertEqual(choices[0], "PIA26696")
        self.assertIn("PIA26559", choices)

    def test_curiosity_gale_crater_queries_prioritize_the_2026_panorama(self):
        choices = curiosity_photo_source_order("Gale crater valley panorama and Mount Sharp")
        self.assertEqual(choices[0], "PIA26781")

    def test_curiosity_track_queries_prioritize_the_rover_tracks_panorama(self):
        choices = curiosity_photo_source_order("Curiosity rover tracks while driving across Mars")
        self.assertEqual(choices[0], "PIA26471")

    def test_oversized_curiosity_motion_clip_is_skipped_without_aborting(self):
        with patch(
            "render_video._curiosity_cached_source",
            side_effect=ValueError("Asset exceeds 44,000,000 byte download limit"),
        ):
            result = curiosity_curated_video("Curiosity Mars rover landscape", 1, 1)
        self.assertIsNone(result)

    def test_iss_spacewalk_topic_is_detected_for_mission_specific_visuals(self):
        self.assertTrue(is_iss_spacewalk_topic(
            "Astronauts Complete First Spacewalk for Thermal Repairs"
        ))
        self.assertFalse(is_iss_spacewalk_topic("NASA Webb Little Red Dots and QSO1"))

    def test_broad_iss_spacewalk_topic_uses_mission_specific_visuals(self):
        self.assertTrue(is_iss_spacewalk_topic("International Space Station spacewalk repairs"))
        self.assertTrue(is_iss_spacewalk_topic("ISS spacewalk maintenance"))
        self.assertFalse(is_iss_spacewalk_topic("NASA Webb Little Red Dots and QSO1"))

    def test_spacewalk_queries_target_the_stuck_pump_connector(self):
        queries = iss_spacewalk_visual_queries({
            "search_query": "ISS ammonia quick disconnect fluid line pump module",
            "narration": "A stubborn spool positioning clamp blocked the fluid line.",
        })
        self.assertTrue(any("quick disconnect" in item.lower() for item in queries))
        self.assertTrue(any("pump module" in item.lower() for item in queries))

    def test_local_source_gate_matches_actual_source_metadata_not_query_echo(self):
        credit = {
            "type": "NASA image",
            "source": "NASA Image and Video Library",
            "creator": "NASA/JSC",
            "source_url": "https://images.nasa.gov/details/example",
            "notes": "NASA library title: NASA astronaut Anil Menon outside the International Space Station during a spacewalk.",
        }
        shot = {"search_query": "Anil Menon ISS spacewalk handrail"}
        self.assertGreaterEqual(local_source_relevance_score(credit, shot), 3)

    def test_iss_spacewalk_visual_fallback_creates_labelled_original_art(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch("render_video.ASSETS", Path(directory)), patch(
                "render_video._CURRENT_TOPIC", "Christmas Eve ISS spacewalk repairs"
            ), patch("render_video.add_credit") as add_credit:
                path = create_fallback_visual(
                    {"search_query": "ISS spacewalk astronaut ammonia fluid line"},
                    1,
                    1,
                )
                self.assertTrue(path.is_file())
                with Image.open(path) as image:
                    self.assertEqual(image.size, (1080, 1920))
                self.assertIn("original iss explanatory reconstruction", add_credit.call_args.args[0].lower())
                notes = add_credit.call_args.args[-1].lower()
                self.assertIn("not archival footage", notes)
                self.assertIn("station truss", notes)
                self.assertIn("solar arrays", notes)
                self.assertIn("fluid-line service point", notes)

    def test_local_source_gate_rejects_unrelated_asset_metadata(self):
        credit = {
            "type": "NASA image",
            "source": "NASA Image and Video Library",
            "creator": "NASA/JPL",
            "source_url": "https://images.nasa.gov/details/landscape",
            "notes": "NASA library title: Curiosity rover panorama of Gale Crater.",
        }
        shot = {"search_query": "ISS ammonia pump module cooling loop"}
        self.assertLess(local_source_relevance_score(credit, shot), 2)

if __name__ == "__main__":
    unittest.main()
