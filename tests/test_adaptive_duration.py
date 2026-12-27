import unittest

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

    def test_compact_selection_refuses_to_fall_back_to_a_still_only_slideshow(self):
        with self.assertRaisesRegex(RuntimeError, "at least 3 accepted video beats"):
            main.select_compact_story_scenes(
                self._script(),
                self._coverage(video_scenes=(1, 3)),
            )


if __name__ == "__main__":
    unittest.main()
