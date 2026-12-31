from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import render_video


class GeminiSecurityMotionVisualTests(unittest.TestCase):
    def setUp(self) -> None:
        self.topic = "Theft of Gemini AI model code"
        self.shot = {
            "search_query": "fiber optic cables glowing rack",
            "visual_prompt": (
                "Premium documentary B-roll of fiber optic cables glowing in a server rack. "
                "Generic illustrative context only, not footage of Google's actual facility."
            ),
            "narration": "Google says a cloud testing environment was accessed.",
            "visual_role": "contextual_ai_security_broll",
        }

    def test_topic_detection_is_specific_to_the_gemini_code_incident(self) -> None:
        self.assertTrue(render_video.is_gemini_model_code_theft_topic(self.topic))
        self.assertFalse(render_video.is_gemini_model_code_theft_topic("Gemini launches a new AI feature"))
        self.assertFalse(render_video.is_gemini_model_code_theft_topic("AI security trends"))

    def test_local_motion_fallback_requires_an_ai_security_story_and_relevant_shot(self) -> None:
        with patch.object(render_video, "_CURRENT_TOPIC", self.topic):
            self.assertTrue(render_video.is_gemini_security_motion_eligible(self.shot))
            self.assertFalse(render_video.is_gemini_security_motion_eligible({
                "search_query": "unrelated scenic mountain landscape",
                "visual_prompt": "A scenic mountain landscape at sunrise",
                "narration": "The weather is clear.",
            }))
        with patch.object(render_video, "_CURRENT_TOPIC", "New battery chemistry"):
            self.assertFalse(render_video.is_gemini_security_motion_eligible(self.shot))

    def test_visual_queries_offer_server_and_fiber_optic_context(self) -> None:
        with patch.object(render_video, "_CURRENT_TOPIC", self.topic):
            variants = render_video.visual_query_variants(self.shot)
        self.assertIn("data center server racks close up", variants)
        self.assertIn("server room network cabling close up", variants)
        self.assertEqual(variants[0], "fiber optic cables glowing rack")

    def test_security_operations_visual_queries_expand_to_monitoring_room_stock(self) -> None:
        shot = {
            "search_query": "cybersecurity analyst monitoring network security dashboard",
            "visual_prompt": "A cybersecurity analyst monitoring a network security dashboard.",
        }
        with patch.object(render_video, "_CURRENT_TOPIC", self.topic):
            variants = render_video.visual_query_variants(shot)
        self.assertIn("modern control room data screens", variants)
        self.assertIn("security monitoring control room", variants)
        self.assertIn("network operations center analysts monitors", variants)

    def test_keycard_search_variants_prioritize_physical_access_control_footage(self) -> None:
        shot = {
            "search_query": "employee keycard entry secure server room",
            "visual_prompt": "An employee swipes a security badge at a secure server-room entrance.",
        }
        with patch.object(render_video, "_CURRENT_TOPIC", self.topic):
            variants = render_video.visual_query_variants(shot)
        self.assertEqual(variants[0], "employee keycard entry secure server room")
        self.assertIn("employee security badge reader access control", variants)
        self.assertIn("secure server room keycard entry", variants)

    def test_local_motion_composition_varies_by_the_actual_shot_subject(self) -> None:
        cases = [
            ({"search_query": "employee keycard entry secure server room"}, "access_control"),
            ({"search_query": "software developer source code terminal"}, "code_workstation"),
            ({"search_query": "digital forensics analyst reviewing system logs"}, "digital_forensics"),
            ({"search_query": "cybersecurity analysts monitoring network dashboard"}, "security_operations"),
            ({"search_query": "data center server racks"}, "data_center"),
        ]
        for shot, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(render_video.gemini_security_visual_variant(shot), expected)

    def test_ai_security_motion_visual_obeys_shared_35_percent_cap(self) -> None:
        credits = [
            {"source": "Beyond Tomorrow renderer", "type": "Original explanatory science diagram"}
            for _ in range(5)
        ]
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(render_video, "_CURRENT_TOPIC", self.topic):
                with patch.object(render_video, "_EXPECTED_VISUAL_BEATS", 14):
                    with patch.object(render_video, "CREDITS", credits):
                        with patch.object(render_video, "ASSETS", Path(directory)):
                            with patch.object(render_video.subprocess, "Popen") as popen:
                                with self.assertRaisesRegex(RuntimeError, "cap reached"):
                                    render_video.create_gemini_security_motion_visual(self.shot, 1, 2)
                                popen.assert_not_called()

    def test_shared_renderer_count_includes_ai_security_motion_visual(self) -> None:
        credits = [
            {"source": "Beyond Tomorrow renderer", "type": "Original explanatory science diagram"},
            {"source": "Pixabay", "type": "Pixabay stock video"},
            {"source": "Beyond Tomorrow renderer", "type": "Original AI security incident explanatory motion graphic"},
        ]
        with patch.object(render_video, "CREDITS", credits):
            self.assertEqual(render_video.count_local_renderer_visuals(), 2)

    def test_ai_security_simulation_is_disclosed_as_not_incident_footage(self) -> None:
        credit = {
            "type": "Original AI security incident explanatory motion graphic",
            "source": "Beyond Tomorrow renderer",
            "creator": "Beyond Tomorrow editorial team",
            "notes": (
                "Original conceptual motion graphic; not archival footage or incident evidence. "
                "Illustrative cloud-security simulation only, not footage of Google's systems."
            ),
        }
        label = render_video.visual_label_for_asset(
            Path("editorial_ai_security_motion_scene_01_shot_02.mp4"),
            credit,
            "original_explanatory_motion",
        )
        self.assertEqual(label, "ILLUSTRATIVE SIMULATION • NOT INCIDENT FOOTAGE")


if __name__ == "__main__":
    unittest.main()
