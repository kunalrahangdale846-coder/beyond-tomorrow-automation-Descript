import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from youtube_readiness import (
    assess_thumbnail_quality,
    assess_visual_mix,
    validate_script_structure,
)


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
                use_source_video = scene_no in premium_scenes and shot_no == 1
                filename = (
                    f"scene_{scene_no}_shot_{shot_no}.mp4"
                    if use_source_video else f"scene_{scene_no}_shot_{shot_no}.jpg"
                )
                shots.append({"asset": f"assets/{filename}"})
                if use_source_video:
                    credits.append({
                        "filename": filename,
                        "type": "Pixabay stock video",
                        "source": "Pixabay",
                        "creator": "Verified stock contributor",
                        "license": "Pixabay Content License.",
                        "source_url": f"https://pixabay.com/videos/id-{scene_no}01/",
                        "notes": "Item-level source record for test moving footage.",
                    })
                else:
                    credits.append({
                        "filename": filename,
                        "type": "Original programmatic explanatory illustration",
                        "source": "Beyond Tomorrow renderer",
                        "creator": "Beyond Tomorrow",
                        "license": "Original code-generated illustration.",
                        "source_url": "Not applicable",
                        "notes": "Original conceptual illustration, not documentary footage.",
                    })
            scenes.append({"shots": shots})
        return scenes, credits

    def test_all_local_vector_motion_graphics_do_not_pass(self):
        scenes, credits = self.make_inventory()
        passed, details = assess_visual_mix(scenes, credits)
        self.assertFalse(passed)
        self.assertEqual(details["premium_visual_count"], 0)
        self.assertIn("Required: 4 beats across 4 scenes", details["detail"])

    def test_four_source_clips_across_four_scenes_pass(self):
        scenes, credits = self.make_inventory({1, 2, 3, 4})
        for credit in credits:
            if credit["source"] == "Beyond Tomorrow renderer":
                credit.update({
                    "type": "AI-generated image (Gemini Nano Banana Pro)",
                    "source": "Google Gemini",
                    "creator": "Google Gemini Developer API",
                    "license": "AI-generated original visual.",
                    "source_url": "https://ai.google.dev/gemini-api/docs/image-generation",
                    "notes": "Scene-specific generated supporting still.",
                })
        passed, details = assess_visual_mix(scenes, credits)
        self.assertTrue(passed, details["detail"])
        self.assertEqual(details["premium_visual_count"], 14)
        self.assertEqual(details["premium_motion_count"], 4)

    def test_official_nasa_plus_video_is_counted_from_first_party_url(self):
        scenes = []
        credits = []
        for scene_no in range(1, 8):
            shots = []
            for shot_no in (1, 2):
                nasa_name = f"nasa_plus_scene_{scene_no}_shot_{shot_no}.mp4"
                shots.append({"asset": f"assets/{nasa_name}"})
                credits.append({
                    "filename": nasa_name,
                    "type": "NASA+ official ISS spacewalk video",
                    "source": "NASA+ official video archive",
                    "source_url": f"https://plus.nasa.gov/scheduled-video/spacewalk-{scene_no}-{shot_no}/",
                    "license": "NASA media; check item page for third-party restrictions.",
                    "creator": "NASA",
                    "notes": "NASA+ item-level video record.",
                })
            scenes.append({"shots": shots})
        passed, details = assess_visual_mix(scenes, credits)
        self.assertTrue(passed, details["detail"])
        self.assertEqual(details["premium_visual_count"], 14)
        self.assertEqual(details["premium_motion_count"], 14)
        self.assertEqual(details["visual_categories"]["source_motion"], 14)

    def test_renderer_art_cannot_dominate_the_cinematic_mix(self):
        scenes, credits = self.make_inventory({1, 2, 3, 4})
        passed, details = assess_visual_mix(scenes, credits)
        self.assertFalse(passed)
        self.assertIn("Renderer illustrations exceed", details["detail"])

    def test_official_nasa_plus_video_is_counted_from_first_party_url(self):
        scenes = []
        credits = []
        for scene_no in range(1, 8):
            nasa_name = f"nasa_plus_scene_{scene_no}.mp4"
            local_name = f"local_scene_{scene_no}.mp4"
            scenes.append({"shots": [
                {"asset": f"assets/{nasa_name}"},
                {"asset": f"assets/{local_name}"},
            ]})
            credits.extend([
                {
                    "filename": nasa_name,
                    "type": "NASA+ official ISS spacewalk video",
                    "source": "NASA+ official video archive",
                    "source_url": f"https://plus.nasa.gov/scheduled-video/spacewalk-{scene_no}/",
                    "license": "NASA media; check item page for third-party restrictions.",
                },
                {
                    "filename": local_name,
                    "type": "Original semiconductor explanatory motion graphic",
                    "source": "Beyond Tomorrow renderer",
                },
            ])
        passed, details = assess_visual_mix(scenes, credits)
        self.assertTrue(passed, details["detail"])
        self.assertEqual(details["premium_visual_count"], 7)
        self.assertEqual(details["premium_motion_count"], 7)
        self.assertEqual(details["visual_categories"]["source_motion"], 7)

    def test_renderer_art_cannot_dominate_the_cinematic_mix(self):
        scenes, credits = self.make_inventory({1, 2, 3, 4})
        passed, details = assess_visual_mix(scenes, credits)
        self.assertFalse(passed)
        self.assertIn("Renderer illustrations exceed", details["detail"])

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


class ThumbnailQualityTests(unittest.TestCase):
    def test_rejects_blank_thumbnail(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "blank.jpg"
            Image.new("RGB", (1280, 720), (10, 10, 10)).save(path)
            passed, detail = assess_thumbnail_quality(path)
            self.assertFalse(passed)
            self.assertIn("contrast", detail)

    def test_accepts_high_detail_thumbnail(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "hero.jpg"
            image = Image.new("RGB", (1280, 720), (8, 20, 38))
            draw = ImageDraw.Draw(image)
            for x in range(60, 1220, 22):
                draw.line((x, 80, 1280 - x, 680), fill=(90, 155, 220), width=4)
            draw.rectangle((70, 100, 620, 610), outline=(230, 240, 255), width=12)
            draw.text((100, 300), "BEYOND TOMORROW", fill=(255, 255, 255))
            image.save(path)
            passed, detail = assess_thumbnail_quality(path)
            self.assertTrue(passed, detail)


class ThumbnailQualityTests(unittest.TestCase):
    def test_rejects_blank_thumbnail(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "blank.jpg"
            Image.new("RGB", (1280, 720), (10, 10, 10)).save(path)
            passed, detail = assess_thumbnail_quality(path)
            self.assertFalse(passed)
            self.assertIn("contrast", detail)

    def test_accepts_high_detail_thumbnail(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "hero.jpg"
            image = Image.new("RGB", (1280, 720), (8, 20, 38))
            draw = ImageDraw.Draw(image)
            for x in range(60, 1220, 22):
                draw.line((x, 80, 1280 - x, 680), fill=(90, 155, 220), width=4)
            draw.rectangle((70, 100, 620, 610), outline=(230, 240, 255), width=12)
            draw.text((100, 300), "BEYOND TOMORROW", fill=(255, 255, 255))
            image.save(path)
            passed, detail = assess_thumbnail_quality(path)
            self.assertTrue(passed, detail)


if __name__ == "__main__":
    unittest.main()
