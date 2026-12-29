import unittest

from youtube_readiness import validate_script_structure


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


if __name__ == "__main__":
    unittest.main()
