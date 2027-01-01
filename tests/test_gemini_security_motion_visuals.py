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

    def test_metadata_fallback_rejects_transit_turnstile_for_employee_badge_story(self) -> None:
        credit = {
            "type": "Pixabay stock video",
            "source": "Pixabay",
            "creator": "Expatsiam",
            "notes": (
                "Pixabay API tags: metro, Bangkok, public transport, passenger, fare gate, "
                "turnstile, ticket, travel card, contactless payment, commute, station, entry, "
                "access control. Selected rendition: large."
            ),
        }
        shot = {
            "search_query": "employee access badge reader office security",
            "visual_prompt": "A real employee using a badge reader at a corporate office door.",
            "narration": "A weakness involving an employee credential enabled access.",
            "visual_role": "contextual_ai_security_broll",
        }
        with patch.object(render_video, "_CURRENT_TOPIC", self.topic):
            self.assertEqual(render_video.local_source_relevance_score(credit, shot), 0)

    def test_metadata_fallback_rejects_generic_padlock_contract_photo_for_badge_story(self) -> None:
        credit = {
            "type": "Pixabay stock image",
            "source": "Pixabay",
            "creator": "TyliJura",
            "notes": (
                "Pixabay API tags: contract, agreement, document, legal, business, signature, "
                "paperwork, padlock, lock, key, security, protection, confidential, secure."
            ),
        }
        shot = {
            "search_query": "employee keycard entry secure server room",
            "visual_prompt": "An employee entering a secure server room with a keycard.",
            "narration": "Layered protection begins with employee credentials.",
            "visual_role": "contextual_ai_security_broll",
        }
        with patch.object(render_video, "_CURRENT_TOPIC", self.topic):
            self.assertEqual(render_video.local_source_relevance_score(credit, shot), 0)

    def test_metadata_fallback_accepts_specific_employee_badge_reader_metadata(self) -> None:
        credit = {
            "type": "Pixabay stock video",
            "source": "Pixabay",
            "creator": "OfficeBroll",
            "notes": (
                "Pixabay API tags: employee, office, security badge, RFID access card, "
                "card reader, corporate door, entrance, authentication."
            ),
        }
        shot = {
            "search_query": "employee access badge reader office security",
            "visual_prompt": "An employee using a badge reader at an office entrance.",
            "narration": "A weakness involving an employee credential enabled access.",
            "visual_role": "contextual_ai_security_broll",
        }
        with patch.object(render_video, "_CURRENT_TOPIC", self.topic):
            self.assertGreaterEqual(render_video.local_source_relevance_score(credit, shot), 2)

    def test_local_motion_composition_varies_by_the_actual_shot_subject(self) -> None:
        cases = [
            ({"search_query": "employee keycard entry secure server room"}, "secure_server_entry"),
            ({"search_query": "software developer source code terminal"}, "code_workstation"),
            ({"search_query": "digital forensics analyst reviewing system logs"}, "digital_forensics"),
            ({"search_query": "cybersecurity analysts monitoring network dashboard"}, "security_operations"),
            ({"search_query": "data center server racks"}, "data_center"),
        ]
        for shot, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(render_video.gemini_security_visual_variant(shot), expected)

    def test_incident_visual_fallbacks_use_distinct_identity_and_entry_compositions(self) -> None:
        cases = [
            ({"search_query": "employee types secure login with multifactor authentication"}, "credential_login"),
            ({"search_query": "biometric identity verification facial recognition security"}, "biometric_identity"),
            ({"search_query": "employee keycard entry secure server room"}, "secure_server_entry"),
        ]
        for shot, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(render_video.gemini_security_visual_variant(shot), expected)

    def test_code_story_visual_queries_separate_monitor_detail_from_wide_workstation(self) -> None:
        with patch.object(render_video, "_CURRENT_TOPIC", self.topic):
            detail = render_video.visual_query_variants({
                "search_query": "software developer source code terminal",
            })
            wide = render_video.visual_query_variants({
                "search_query": "computer programmer typing code close up",
            })
        self.assertEqual(detail[0], "macro source code editor on computer")
        self.assertEqual(wide[0], "software engineer side profile dual monitors")
        self.assertNotEqual(detail[0], wide[0])

    def test_ai_security_motion_visual_obeys_shared_45_percent_emergency_cap(self) -> None:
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
