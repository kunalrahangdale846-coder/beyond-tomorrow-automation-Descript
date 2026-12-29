import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import render_video


class ScenePreviewFrameTests(unittest.TestCase):
    def test_still_image_gets_named_jpeg_for_visual_diversity_gate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.webp"
            Image.new("RGB", (540, 960), (40, 90, 160)).save(source, format="WEBP")
            with patch.object(render_video, "ASSETS", root / "assets"):
                preview = render_video.create_scene_preview_frame(source, 3, 2, "image")
            self.assertEqual(preview.name, "preview_frame_scene_03_shot_02.jpg")
            self.assertTrue(preview.is_file())
            with Image.open(preview) as image:
                self.assertEqual(image.format, "JPEG")
                self.assertEqual(image.size, (540, 960))

    def test_video_preview_uses_the_same_exact_scene_shot_name(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "clip.mp4"
            source.write_bytes(b"video-placeholder")
            expected = root / "assets" / "preview_frame_scene_05_shot_01.jpg"
            expected.parent.mkdir(parents=True)
            Image.new("RGB", (480, 850), (20, 80, 110)).save(expected, format="JPEG")
            with (
                patch.object(render_video, "ASSETS", root / "assets"),
                patch.object(render_video, "extract_video_still", return_value=expected) as extract,
            ):
                result = render_video.create_scene_preview_frame(source, 5, 1, "video")
            self.assertEqual(result, expected)
            extract.assert_called_once_with(source, "scene_05_shot_01")

    def test_unknown_kind_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.png"
            Image.new("RGB", (100, 100)).save(source)
            with patch.object(render_video, "ASSETS", root / "assets"):
                with self.assertRaises(ValueError):
                    render_video.create_scene_preview_frame(source, 1, 1, "unknown")


if __name__ == "__main__":
    unittest.main()
