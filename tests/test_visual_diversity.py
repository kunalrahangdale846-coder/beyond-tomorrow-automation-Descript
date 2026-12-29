import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from visual_diversity import validate_visual_diversity


class VisualDiversityTests(unittest.TestCase):
    def _write_pair(self, root: Path, scene_no: int, duplicate: bool = False) -> None:
        # Vary each scene's base palette and framing. Otherwise every scene's
        # first shot is byte-for-byte the same fixture, which correctly trips
        # the production cross-scene duplicate detector even in a "pass" test.
        first = Image.new(
            "RGB",
            (480, 850),
            (min(250, 4 + scene_no * 17), min(250, 12 + scene_no * 11), min(250, 26 + scene_no * 7)),
        )
        draw = ImageDraw.Draw(first)
        offset = (scene_no - 1) * 5
        draw.rounded_rectangle(
            (70 + offset, 120, 400, 620 - offset), radius=30,
            fill=(14, 60, min(240, 105 + scene_no * 9)),
            outline=(min(250, 90 + scene_no * 7), 180, 230), width=12,
        )
        first.save(root / f"preview_frame_scene_{scene_no:02}_shot_01.jpg")

        if duplicate:
            second = first.copy()
        else:
            second = Image.new(
                "RGB",
                (480, 850),
                (min(250, 5 + scene_no * 13), min(250, 18 + scene_no * 9), min(250, 32 + scene_no * 11)),
            )
            second_draw = ImageDraw.Draw(second)
            second_draw.ellipse(
                (55 + offset, 200, 425, 570 - offset),
                fill=(min(250, 120 + scene_no * 8), 54, 160),
                outline=(220, min(250, 180 + scene_no * 6), 255), width=18,
            )
            second_draw.line(
                (30, 720 - offset, 450, 80 + offset),
                fill=(70, min(250, 180 + scene_no * 8), 210), width=20,
            )
        second.save(root / f"preview_frame_scene_{scene_no:02}_shot_02.jpg")

    def test_distinct_shot_compositions_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for scene_no in range(1, 8):
                self._write_pair(root, scene_no, duplicate=False)
            report = validate_visual_diversity(root, 7)
        self.assertTrue(report["passed"], report["errors"])
        self.assertEqual(report["unique_preview_count"], 14)

    def test_repeated_diagram_with_different_filenames_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for scene_no in range(1, 8):
                self._write_pair(root, scene_no, duplicate=True)
            report = validate_visual_diversity(root, 7)
        self.assertFalse(report["passed"])
        self.assertTrue(any("too visually similar" in error for error in report["errors"]))

    def test_reused_shot_across_scenes_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repeated = Image.new("RGB", (480, 850), (18, 35, 55))
            ImageDraw.Draw(repeated).ellipse((70, 180, 410, 650), fill=(180, 90, 40))
            for scene_no in range(1, 8):
                repeated.save(root / f"preview_frame_scene_{scene_no:02}_shot_01.jpg")
                distinct = Image.new("RGB", (480, 850), (scene_no * 25, 35, 90))
                ImageDraw.Draw(distinct).rectangle(
                    (30 + scene_no * 8, 100, 400, 720),
                    fill=(20, min(240, 70 + scene_no * 20), 150),
                )
                distinct.save(root / f"preview_frame_scene_{scene_no:02}_shot_02.jpg")
            report = validate_visual_diversity(root, 7)
        self.assertFalse(report["passed"])
        self.assertTrue(report["near_duplicate_pairs"])

    def test_missing_preview_frame_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            report = validate_visual_diversity(Path(directory), 2)
        self.assertFalse(report["passed"])
        self.assertTrue(any("Missing preview frame" in error for error in report["errors"]))


if __name__ == "__main__":
    unittest.main()
