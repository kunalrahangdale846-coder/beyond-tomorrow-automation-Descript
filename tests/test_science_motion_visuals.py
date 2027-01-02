from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import render_video


class GeminiSecurityVisualVariantTests(unittest.TestCase):
    def test_shot_brief_wins_over_incidental_access_word_in_narration(self) -> None:
        shot = {
            "search_query": "cybersecurity analysts monitoring network security dashboard computers",
            "visual_prompt": "Show analysts monitoring multiple network-security dashboards.",
            "narration": (
                "Google says it blocked access and found no signs of tampering, "
                "insider involvement or user-data access."
            ),
        }
        self.assertEqual(render_video.gemini_security_visual_variant(shot), "security_operations")

    def test_keycard_search_selects_access_control_visual(self) -> None:
        shot = {
            "search_query": "employee keycard entry secure server room",
            "visual_prompt": "Show a person using a security badge reader at a secure room.",
            "narration": "The investigation continues.",
        }
        self.assertEqual(render_video.gemini_security_visual_variant(shot), "secure_server_entry")

    def test_server_network_search_selects_distinct_network_topology_visual(self) -> None:
        shot = {
            "search_query": "security analyst monitoring server network",
            "visual_prompt": "Show connected servers in an abstract network topology.",
        }
        self.assertEqual(
            render_video.gemini_security_visual_variant(shot),
            "network_infrastructure",
        )

    def test_renderer_visual_limit_rounds_up_to_a_whole_storyboard_beat(self) -> None:
        self.assertEqual(render_video.local_renderer_visual_limit(14), 7)
        self.assertEqual(render_video.local_renderer_visual_limit(8), 4)


class DarkMatterLensingFallbackTests(unittest.TestCase):
    def setUp(self) -> None:
        self.topic = "Dark matter detected through cosmic light distortions"
        self.shot = {
            "search_query": "photon trajectories warping transparent gravitational field",
            "visual_prompt": "Illustrate starlight bending around an invisible foreground mass through gravitational lensing.",
            "narration": "The mass bends the light from a distant galaxy, creating distorted images.",
        }

    def test_lensing_animation_is_limited_to_relevant_dark_matter_shots(self) -> None:
        with patch.object(render_video, "_CURRENT_TOPIC", self.topic):
            self.assertTrue(render_video.is_dark_matter_lensing_motion_eligible(self.shot))
            self.assertFalse(render_video.is_dark_matter_lensing_motion_eligible({
                "search_query": "dramatic galaxy beauty shot",
                "visual_prompt": "A generic galaxy with stars",
                "narration": "The universe is vast.",
            }))
        with patch.object(render_video, "_CURRENT_TOPIC", "A new battery chemistry breakthrough"):
            self.assertFalse(render_video.is_dark_matter_lensing_motion_eligible(self.shot))

    def test_specific_lensing_queries_are_added_after_original_scene_query(self) -> None:
        with patch.object(render_video, "_CURRENT_TOPIC", self.topic):
            variants = render_video.visual_query_variants(self.shot)
        self.assertIn("gravitational lensing Einstein ring distant galaxy", variants)
        self.assertIn("Hubble gravitational lensing galaxy arcs", variants)
        self.assertEqual(variants[0], "photon trajectories warping transparent gravitational field")

    def test_lensing_animation_obeys_shared_45_percent_emergency_cap(self) -> None:
        credits = [
            {"source": "Beyond Tomorrow renderer", "type": "Original explanatory science diagram"}
            for _ in range(7)
        ]
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(render_video, "_CURRENT_TOPIC", self.topic):
                with patch.object(render_video, "_EXPECTED_VISUAL_BEATS", 14):
                    with patch.object(render_video, "CREDITS", credits):
                        with patch.object(render_video, "ASSETS", Path(directory)):
                            with patch.object(render_video.subprocess, "Popen") as popen:
                                with self.assertRaisesRegex(RuntimeError, "cap reached"):
                                    render_video.create_dark_matter_lensing_motion_visual(self.shot, 1, 2)
                                popen.assert_not_called()

    def test_renderer_motion_count_includes_other_original_local_visuals(self) -> None:
        credits = [
            {"source": "Beyond Tomorrow renderer", "type": "Original explanatory science diagram"},
            {"source": "Pixabay", "type": "Pixabay stock video"},
            {"source": "Beyond Tomorrow renderer", "type": "Original dark-matter gravitational-lensing motion graphic"},
        ]
        with patch.object(render_video, "CREDITS", credits):
            self.assertEqual(render_video.count_local_renderer_visuals(), 2)

    def test_lensing_animation_is_labelled_as_a_simulation(self) -> None:
        credit = {
            "type": "Original dark-matter gravitational-lensing motion graphic",
            "source": "Beyond Tomorrow renderer",
            "creator": "Beyond Tomorrow editorial team",
            "notes": "Original conceptual motion graphic; not telescope footage or measured observational data. Illustrative scientific simulation of light paths bending around an invisible foreground mass.",
        }
        label = render_video.visual_label_for_asset(
            Path("editorial_dark_matter_lensing_scene_01_shot_02.mp4"),
            credit,
            "original_explanatory_motion",
        )
        self.assertEqual(label, "ILLUSTRATIVE SIMULATION • NOT OBSERVATIONAL DATA")


if __name__ == "__main__":
    unittest.main()
