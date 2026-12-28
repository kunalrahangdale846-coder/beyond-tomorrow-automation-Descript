import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from visual_diversity import validate_visual_diversity


class VisualDiversityTests(unittest.TestCase):
    def _write_pair(self, root: Path, scene_no: int, duplicate: bool = False) -> None:
        first = Image.new("RGB", (480, 850), (4, 12, 26))
        draw = ImageDraw.Draw(first)
        draw.rounded_rectangle(
            (70, 120, 400, 620), radius=30,
            fill=(14, 60, 105), outline=(90, 180, 230), width=12,
        )
        first.save(root / f"preview_frame_scene_{scene_no:02}_shot_01.jpg")
        if duplicate:
            second = first.copy()
        else:
            second = Image.new("RGB", (480, 850), (5, 18, 32))
            second_draw = ImageDraw.Draw(second)
            second_draw.ellipse(
                (55, 200, 425, 570), fill=(120, 54, 160),
                outline=(220, 180, 255), width=18,
            )
            second_draw.line((30, 720, 450, 80), fill=(70, 220, 210), width=20)
        second.save(root / f"preview_frame_scene_{scene_no:02}_shot_02.jpg")

    def test_distinct_shot_compositions_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for scene_no in range(1, 8):
                self._write_pair(root, scene_no, duplicate=False)
                path = root / f"preview_frame_scene_{scene_no:02}_shot_02.jpg"
                with Image.open(path) as source:
                    image = source.convert("RGB")
                ImageDraw.Draw(image).rectangle(
                    (scene_no * 9, 10, scene_no * 9 + 22, 48),
                    fill=(scene_no * 25, 180, 210),
                )
                image.save(path)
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

    def test_missing_preview_frame_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            report = validate_visual_diversity(Path(directory), 2)
        self.assertFalse(report["passed"])
        self.assertTrue(any("Missing preview frame" in error for error in report["errors"]))


if __name__ == "__main__":
    unittest.main()
