import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import main


class AdaptiveDurationTests(unittest.TestCase):
    @staticmethod
    def _script():
        return {
            "scenes": [
                {
                    "narration": f"Source scene {index} explains a relevant scientific detail.",
                    "caption": f"SCENE {index}",
                    "visual_direction": f"Scene {index} visual coverage",
                    "fact_note": f"Fact note for source scene {index}.",
                    "shots": [
                        {"visual_prompt": f"Visual prompt {index} A", "search_query": f"subject {index} wide"},
                        {"visual_prompt": f"Visual prompt {index} B", "search_query": f"subject {index} close up"},
                    ],
                }
                for index in range(1, 8)
            ]
        }

    @staticmethod
    def _coverage(video_scenes=(1, 3, 5)):
        return {
            "motion_beats": len(video_scenes),
            "motion_scenes": len(video_scenes),
            "scenes": [
                {
                    "scene_no": index,
                    "video_beats": 1 if index in video_scenes else 0,
                    "still_beats": 1 if index in video_scenes else 2,
                }
                for index in range(1, 8)
            ],
        }

    def test_compact_selection_keeps_three_video_scenes_and_the_original_closing_scene(self):
        selected = main.select_compact_story_scenes(self._script(), self._coverage())
        self.assertEqual(
            [scene["_source_scene_no"] for scene in selected],
            [1, 3, 5, 7],
        )
        self.assertEqual(
            [scene["_coverage_video_beats"] for scene in selected],
            [1, 1, 1, 0],
        )
        self.assertTrue(all(len(scene["shots"]) == 2 for scene in selected))


    @staticmethod
    def _source_image_record(filename):
        return {
            "asset": f"assets/{filename}",
            "kind": "image",
            "search_query": "ISS astronaut spacewalk station exterior",
            "visual_prompt": "Authentic ISS astronaut spacewalk",
            "source_label": "NASA Image and Video Library",
            "credit": {
                "type": "NASA image",
                "filename": filename,
                "source": "NASA Image and Video Library",
                "creator": "NASA/JSC",
                "license": "NASA media; public domain",
                "source_url": f"https://images.nasa.gov/details/{filename}",
                "notes": "NASA source image; verified still.",
            },
        }

    def test_ultra_short_selects_one_video_scene_and_one_two_still_scene(self):
        script = self._script()
        coverage_scenes = []
        for index in range(1, 8):
            if index == 2:
                shots = [
                    {"asset": "assets/approved_video.mp4", "kind": "video", "search_query": "ISS astronaut spacewalk"},
                    self._source_image_record("approved_image_2.jpg"),
                ]
            elif index == 4:
                shots = [
                    self._source_image_record("approved_image_4a.jpg"),
                    self._source_image_record("approved_image_4b.jpg"),
                ]
            else:
                shots = [
                    {"asset": f"assets/other_{index}_a.jpg", "kind": "image"},
                    {"asset": f"assets/other_{index}_b.jpg", "kind": "image"},
                ]
            coverage_scenes.append({
                "scene_no": index,
                "video_beats": 1 if index == 2 else 0,
                "still_beats": 1 if index in {2, 4} else 2,
                "shots": shots,
            })
        selected = main.select_ultra_short_story_scenes(
            script,
            {"motion_beats": 1, "motion_scenes": 1, "scenes": coverage_scenes},
        )
        self.assertEqual([scene["_source_scene_no"] for scene in selected], [2, 4])
        self.assertTrue(all(len(scene["shots"]) == 2 for scene in selected))
        self.assertEqual(
            sum(scene["_coverage_video_beats"] for scene in selected),
            1,
        )

    def test_ultra_short_fallback_keeps_complete_sentences_when_they_fit(self):
        scene = {
            "narration": "The station crew replaced a cooling pump. The system then returned to normal operation."
        }
        self.assertEqual(
            main.concise_source_narration(scene),
            scene["narration"],
        )

    def test_ultra_short_refuses_uncredited_or_generated_stills(self):
        shot = self._source_image_record("generated.jpg")
        shot["credit"].update({
            "type": "AI-generated image",
            "source": "Cloudflare Workers AI",
            "source_url": "https://example.com/generated",
        })
        self.assertFalse(main.is_independent_source_image(shot))

    def test_compact_selection_refuses_to_fall_back_to_a_still_only_slideshow(self):
        with self.assertRaisesRegex(RuntimeError, "at least 3 accepted video beats"):
            main.select_compact_story_scenes(
                self._script(),
                self._coverage(video_scenes=(1, 3)),
            )

    def test_invalid_ai_rewrite_does_not_poison_deterministic_compact_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            scenes = []
            coverage_scenes = []
            for index in range(1, 8):
                narration = (
                    f"NASA scene {index} explains the station repair using verified mission details "
                    "and clear scientific context."
                )
                shots = [
                    {"visual_prompt": f"Prompt {index} A", "search_query": f"ISS scene {index} wide"},
                    {"visual_prompt": f"Prompt {index} B", "search_query": f"ISS scene {index} close"},
                ]
                scenes.append({
                    "narration": narration,
                    "delivery": "curious",
                    "caption": f"SCENE {index}",
                    "visual_direction": f"Verified scene {index} visuals",
                    "fact_note": f"Source-grounded fact {index}.",
                    "shots": shots,
                })
                coverage_scenes.append({
                    "scene_no": index,
                    "video_beats": 1 if index in (1, 3, 5) else 0,
                    "still_beats": 1 if index in (1, 3, 5) else 2,
                    "shots": [],
                })

            original = {
                "title": "ISS pump repair",
                "hook": "A pump repair in orbit",
                "description": "A sourced account of the ISS pump repair.",
                "tags": ["NASA", "ISS"],
                "selected_topic": "ISS pump module replacement",
                "scenes": scenes,
            }
            coverage = {
                "reason": "insufficient_standard_motion_coverage",
                "motion_beats": 3,
                "motion_scenes": 3,
                "scenes": coverage_scenes,
            }
            (output / "script.json").write_text(json.dumps(original), encoding="utf-8")
            (output / "visual_coverage_report.json").write_text(
                json.dumps(coverage), encoding="utf-8"
            )

            invalid_candidate = {
                "title": "Compact ISS pump repair",
                "hook": "A pump is installed, but the repair is not done.",
                "description": "A concise, source-grounded update.",
                "tags": ["NASA", "ISS"],
                "scenes": [
                    {
                        "narration": "NASA astronauts installed the replacement pump during their latest spacewalk.",
                        "delivery": "cinematic",
                        "caption": f"COMPACT {index}",
                        "visual_direction": "Use only the approved source visuals.",
                        "fact_note": "Preserved source evidence.",
                        "shots": [],
                    }
                    for index in range(4)
                ],
            }
            fake_client = SimpleNamespace(
                models=SimpleNamespace(
                    generate_content=Mock(
                        return_value=SimpleNamespace(text=json.dumps(invalid_candidate))
                    )
                ),
                close=Mock(),
            )

            with (
                patch.object(main, "OUT", output),
                patch.object(main, "SCRIPT_PROFILE", "compact"),
                patch.object(main, "MIN_WORDS", 42),
                patch.object(main, "MAX_WORDS", 72),
                patch.object(main, "EXPECTED_SCENES", 4),
                patch.object(main, "SCENE_MIN_WORDS", 9),
                patch.object(main, "SCENE_MAX_WORDS", 18),
                patch.object(main, "API_KEY", "test-key"),
                patch.object(main, "SCRIPT_MODELS", ["model-one", "model-two"]),
                patch.object(main, "make_genai_client", return_value=fake_client),
            ):
                main.adapt_script_for_visual_coverage()

            result = json.loads((output / "script.json").read_text(encoding="utf-8"))
            self.assertEqual(
                result["generation_model"],
                "deterministic visual-coverage compact edit",
            )
            self.assertEqual(len(result["scenes"]), 4)
            self.assertTrue(all(scene["delivery"] == "curious" for scene in result["scenes"]))
            self.assertTrue(all(len(scene["shots"]) == 2 for scene in result["scenes"]))


if __name__ == "__main__":
    unittest.main()
