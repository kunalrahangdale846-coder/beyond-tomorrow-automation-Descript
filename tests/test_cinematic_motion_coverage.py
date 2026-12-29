import unittest
from unittest.mock import patch

from render_video import validate_cinematic_motion_coverage


def shot(asset, kind="video"):
    return {"asset": f"assets/{asset}", "kind": kind}


def renderer_credit(name):
    return {
        "filename": name,
        "type": "Original semiconductor explanatory motion graphic",
        "source": "Beyond Tomorrow renderer",
        "creator": "Beyond Tomorrow editorial team",
        "license": "Original locally rendered explanatory animation.",
        "source_url": "Not applicable",
    }


def nasa_credit(name):
    return {
        "filename": name,
        "type": "NASA+ official research video",
        "source": "NASA+ official video archive",
        "creator": "NASA",
        "license": "NASA media; item-level restrictions checked.",
        "source_url": "https://plus.nasa.gov/scheduled-video/sample-video/",
    }


def pixabay_credit(name):
    return {
        "filename": name,
        "type": "Pixabay licensed stock video",
        "source": "Pixabay",
        "creator": "Verified contributor",
        "license": "Pixabay Content License.",
        "source_url": "https://pixabay.com/videos/cleanroom-wafer-fabrication-123456/",
    }


class CinematicMotionCoverageTests(unittest.TestCase):
    def test_local_renderer_mp4s_do_not_count_as_real_footage(self):
        scenes = []
        credits = []
        for scene_no in range(1, 8):
            shots = []
            for shot_no in (1, 2):
                name = f"editorial_scene_{scene_no}_{shot_no}.mp4"
                shots.append(shot(name))
                credits.append(renderer_credit(name))
            scenes.append({"scene_no": scene_no, "shots": shots})

        with patch("render_video.CREDITS", credits):
            report = validate_cinematic_motion_coverage(scenes)

        self.assertFalse(report["passed"])
        self.assertEqual(report["motion_beats"], 0)
        self.assertEqual(report["renderer_motion_beats"], 14)
        self.assertIn("local explanatory animations are excluded", report["message"])

    def test_nasa_plus_and_pixabay_clips_count_when_item_credited(self):
        scenes = []
        credits = []
        for scene_no in range(1, 8):
            shots = []
            for shot_no in (1, 2):
                name = f"source_scene_{scene_no}_{shot_no}.mp4"
                shots.append(shot(name))
                credits.append(nasa_credit(name) if scene_no % 2 else pixabay_credit(name))
            scenes.append({"scene_no": scene_no, "shots": shots})

        with patch("render_video.CREDITS", credits):
            report = validate_cinematic_motion_coverage(scenes)

        self.assertTrue(report["passed"], report["message"])
        self.assertEqual(report["motion_beats"], 14)
        self.assertEqual(report["renderer_motion_beats"], 0)

    def test_local_motion_is_excluded_from_mixed_coverage_count(self):
        scenes = []
        credits = []
        for scene_no in range(1, 8):
            shots = []
            for shot_no in (1, 2):
                name = f"scene_{scene_no}_{shot_no}.mp4"
                shots.append(shot(name))
                credits.append(
                    nasa_credit(name) if scene_no <= 4 and shot_no == 1
                    else renderer_credit(name)
                )
            scenes.append({"scene_no": scene_no, "shots": shots})

        with patch("render_video.CREDITS", credits):
            report = validate_cinematic_motion_coverage(scenes)

        self.assertTrue(report["passed"], report["message"])
        self.assertEqual(report["motion_beats"], 4)
        self.assertEqual(report["renderer_motion_beats"], 10)
        # The independent visual-mix gate separately rejects this >35% renderer share.


if __name__ == "__main__":
    unittest.main()
