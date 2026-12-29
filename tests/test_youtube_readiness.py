import unittest

from youtube_readiness import assess_visual_mix, validate_script_structure


def make_script():
    return {
        "scenes": [
            {
                "narration": "A new discovery changes how scientists understand this process. Researchers collect new observations, repeat the experiment, and compare the result with independent measurements before announcing what the evidence supports.",
                "caption": "THE DISCOVERY",
                "shots": [
                    {"search_query": "scientists observing new scientific discovery"},
                    {"search_query": "close up instrument measuring new discovery"},
                ],
            },
            {
                "narration": "Researchers then compare the measurements with earlier evidence. They explain what remains uncertain, why the result matters, and what the next experiment should test rather than claiming that one study settles the question.",
                "caption": "THE EVIDENCE",
                "shots": [
                    {"search_query": "researchers comparing scientific measurement data"},
                    {"search_query": "laboratory instrument recording repeated measurements"},
                ],
            },
        ]
    }


class ScriptReadinessStructureTests(unittest.TestCase):
    def test_two_scene_story_with_distinct_shot_briefs_passes(self):
        passed, detail = validate_script_structure(make_script())
        self.assertTrue(passed)
        self.assertIn("2 scenes", detail)

    def test_rejects_duplicate_chapter_captions(self):
        script = make_script()
        script["scenes"][1]["caption"] = script["scenes"][0]["caption"]
        passed, detail = validate_script_structure(script)
        self.assertFalse(passed)
        self.assertIn("headings repeat", detail)

    def test_rejects_two_identical_visual_searches_in_a_scene(self):
        script = make_script()
        script["scenes"][0]["shots"][1]["search_query"] = script["scenes"][0]["shots"][0]["search_query"]
        passed, detail = validate_script_structure(script)
        self.assertFalse(passed)
        self.assertIn("two different", detail)

    def test_rejects_incomplete_storyboard(self):
        script = make_script()
        script["scenes"][0]["shots"].pop()
        passed, detail = validate_script_structure(script)
        self.assertFalse(passed)
        self.assertIn("two planned visual beats", detail)

    def test_rejects_a_very_short_script(self):
        script = make_script()
        script["scenes"][0]["narration"] = "Too short."
        script["scenes"][1]["narration"] = "Also short."
        passed, detail = validate_script_structure(script)
        self.assertFalse(passed)
        self.assertIn("too short", detail)



class VisualMixReadinessTests(unittest.TestCase):
    def make_inventory(self, premium_scenes=()):
        scenes = []
        credits = []
        premium_scenes = set(premium_scenes)
        for scene_no in range(1, 8):
            shots = []
            for shot_no in range(1, 3):
                name = f"scene_{scene_no}_shot_{shot_no}.mp4"
                shots.append({"asset": f"assets/{name}"})
                if scene_no in premium_scenes and shot_no == 1:
                    credits.append({
                        "filename": name,
                        "type": "Pixabay stock video",
                        "source": "Pixabay",
                    })
                else:
                    credits.append({
                        "filename": name,
                        "type": "Original semiconductor explanatory motion graphic",
                        "source": "Beyond Tomorrow renderer",
                    })
            scenes.append({"shots": shots})
        return scenes, credits

    def test_all_local_vector_motion_graphics_do_not_pass(self):
        scenes, credits = self.make_inventory()
        passed, details = assess_visual_mix(scenes, credits)
        self.assertFalse(passed)
        self.assertEqual(details["premium_visual_count"], 0)
        self.assertIn("Required: 7 beats across 5 scenes", details["detail"])

    def test_seven_source_clips_across_five_scenes_pass(self):
        scenes, credits = self.make_inventory({1, 2, 3, 4, 5, 6, 7})
        passed, details = assess_visual_mix(scenes, credits)
        self.assertTrue(passed)
        self.assertEqual(details["premium_visual_count"], 7)
        self.assertEqual(details["premium_motion_count"], 7)

    def test_six_external_beats_are_not_enough_for_a_seven_scene_short(self):
        scenes, credits = self.make_inventory({1, 2, 3, 4, 5, 6})
        passed, details = assess_visual_mix(scenes, credits)
        self.assertFalse(passed)
        self.assertEqual(details["premium_visual_count"], 6)
        self.assertIn("Required: 7 beats across 5 scenes", details["detail"])

    def test_source_stills_without_any_source_or_ai_motion_do_not_pass(self):
        scenes, credits = self.make_inventory({1, 2, 3, 4})
        for credit in credits:
            if credit["source"] == "Pixabay":
                credit["type"] = "Pixabay stock image"
                credit["filename"] = credit["filename"].replace(".mp4", ".jpg")
        # Rebuild the selected assets as still images, then verify the motion requirement.
        for scene in scenes:
            scene["shots"][0]["asset"] = scene["shots"][0]["asset"].replace(".mp4", ".jpg")
        passed, details = assess_visual_mix(scenes, credits)
        self.assertFalse(passed)
        self.assertEqual(details["premium_motion_count"], 0)


if __name__ == "__main__":
    unittest.main()
