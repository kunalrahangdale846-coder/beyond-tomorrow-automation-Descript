import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import render_video


def make_credit(filename, *, source_url=None, source="NASA Image and Video Library",
                license_text="NASA media; check item page"):
    return {
        "type": "NASA video" if Path(filename).suffix.lower() == ".mp4" else "NASA image",
        "filename": filename,
        "source": source,
        "creator": "NASA/JSC",
        "license": license_text,
        "source_url": source_url or f"https://images.nasa.gov/details/{filename}",
        "notes": "Item-level source record for the test visual.",
    }


class VisualDeliveryManifestTests(unittest.TestCase):
    def _build_package(self, root, video_scenes=None, scene_count=7):
        if video_scenes is None:
            video_scenes = {1, 3, 5, 7}
        assets = root / "assets"
        assets.mkdir(parents=True, exist_ok=True)
        scenes = []
        credits = []
        for scene_no in range(1, scene_count + 1):
            shots = []
            for shot_no in range(1, 3):
                is_video = scene_no in video_scenes and shot_no == 1
                suffix = ".mp4" if is_video else ".png"
                filename = f"visual_scene_{scene_no:02}_shot_{shot_no:02}{suffix}"
                path = assets / filename
                if is_video:
                    path.write_bytes(b"mock mp4 payload" * 1200)
                    kind = "video"
                else:
                    Image.effect_noise((640, 360), 85).convert("RGB").save(path, format="PNG")
                    kind = "image"
                shots.append({
                    "asset": f"assets/{filename}",
                    "kind": kind,
                    "source_label": "NASA Image and Video Library",
                })
                credits.append(make_credit(filename))
            scenes.append({"scene_no": scene_no, "shots": shots})
        return scenes, credits, assets

    def test_valid_manifest_verifies_all_14_media_files_and_credits(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scenes, credits, _ = self._build_package(root)
            with patch("render_video.media_duration", return_value=5.5):
                result = render_video.validate_visual_delivery_manifest(scenes, credits, root)
        self.assertIsNone(result)

    def test_confirmed_quota_exhaustion_uses_medium_motion_minimum_with_reported_tier(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scenes, credits, _ = self._build_package(
                root, video_scenes={1, 2}, scene_count=7
            )
            with patch.object(
                render_video, "_CLOUDFLARE_ACCOUNT_DISABLED_REASON",
                "Cloudflare daily neuron quota exhausted",
            ):
                report = render_video.validate_cinematic_motion_coverage(
                    scenes, credits=credits
                )
                self.assertTrue(report["passed"], report["message"])
                self.assertEqual(report["quality_tier"], "medium")
                self.assertEqual(report["minimum_motion_beats"], 2)
                self.assertEqual(report["minimum_motion_scenes"], 2)
                render_video.write_visual_coverage_report(report, scenes, root / "visual_coverage_report.json")
                with patch("render_video.media_duration", return_value=5.5):
                    result = render_video.validate_visual_delivery_manifest(scenes, credits, root)
            self.assertIsNone(result)

    def test_normal_tier_does_not_lower_motion_minimum_without_quota_exhaustion(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scenes, credits, _ = self._build_package(
                root, video_scenes={1, 2}, scene_count=7
            )
            with patch.object(render_video, "_CLOUDFLARE_ACCOUNT_DISABLED_REASON", ""):
                report = render_video.validate_cinematic_motion_coverage(
                    scenes, credits=credits
                )
        self.assertFalse(report["passed"])
        self.assertEqual(report["quality_tier"], "high")
        self.assertEqual(report["minimum_motion_beats"], 4)
        self.assertEqual(report["minimum_motion_scenes"], 4)

    def test_compact_four_scene_manifest_accepts_three_well_distributed_video_beats(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scenes, credits, _ = self._build_package(
                root, video_scenes={1, 2, 4}, scene_count=4
            )
            with patch("render_video.media_duration", return_value=5.5):
                result = render_video.validate_visual_delivery_manifest(scenes, credits, root)
        self.assertIsNone(result)


    def test_ultra_short_two_scene_manifest_accepts_one_video_and_three_stills(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scenes, credits, _ = self._build_package(
                root, video_scenes={1}, scene_count=2
            )
            with patch("render_video.media_duration", return_value=5.5):
                result = render_video.validate_visual_delivery_manifest(scenes, credits, root)
        self.assertIsNone(result)

    def test_rejects_missing_item_level_credit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scenes, credits, _ = self._build_package(root)
            credits.pop(0)
            with patch("render_video.media_duration", return_value=5.5):
                result = render_video.validate_visual_delivery_manifest(scenes, credits, root)
        self.assertIn("needs exactly one item-level credit; found 0", result)

    def test_rejects_duplicate_item_level_credits(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scenes, credits, _ = self._build_package(root)
            credits.append(dict(credits[0]))
            with patch("render_video.media_duration", return_value=5.5):
                result = render_video.validate_visual_delivery_manifest(scenes, credits, root)
        self.assertIn("needs exactly one item-level credit; found 2", result)

    def test_rejects_incomplete_creator_or_license_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scenes, credits, _ = self._build_package(root)
            credits[0]["creator"] = ""
            with patch("render_video.media_duration", return_value=5.5):
                result = render_video.validate_visual_delivery_manifest(scenes, credits, root)
        self.assertIn("missing creator", result)

    def test_rejects_non_https_source_link(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scenes, credits, _ = self._build_package(root)
            credits[0]["source_url"] = "http://example.org/asset"
            with patch("render_video.media_duration", return_value=5.5):
                result = render_video.validate_visual_delivery_manifest(scenes, credits, root)
        self.assertIn("no valid HTTPS item/model URL", result)

    def test_allows_explicitly_disclosed_original_renderer_art(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scenes, credits, _ = self._build_package(root)
            # A single renderer-made explanatory still is permitted; the
            # cinematic motion quota must still be met by actual sourced footage.
            credits[1].update({
                "type": "Original explanatory science diagram",
                "source": "Beyond Tomorrow renderer",
                "creator": "Beyond Tomorrow",
                "license": "Original code-generated explanatory artwork",
                "source_url": "Not applicable",
                "notes": "Original conceptual diagram; not an observation or archival image.",
            })
            scenes[0]["shots"][1]["source_label"] = "Beyond Tomorrow renderer"
            with patch("render_video.media_duration", return_value=5.5):
                result = render_video.validate_visual_delivery_manifest(scenes, credits, root)
        self.assertIsNone(result)

    def test_rejects_corrupt_still_image(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scenes, credits, assets = self._build_package(root)
            (assets / Path(scenes[0]["shots"][1]["asset"]).name).write_bytes(b"not an image" * 1500)
            with patch("render_video.media_duration", return_value=5.5):
                result = render_video.validate_visual_delivery_manifest(scenes, credits, root)
        self.assertIn("is not a readable image", result)

    def test_rejects_video_that_is_too_short_to_be_a_usable_visual(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scenes, credits, _ = self._build_package(root)
            with patch("render_video.media_duration", return_value=1.4):
                result = render_video.validate_visual_delivery_manifest(scenes, credits, root)
        self.assertIn("invalid duration 1.40s", result)

    def test_rejects_zero_video_slideshow_at_final_delivery_gate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scenes, credits, _ = self._build_package(root, video_scenes=set())
            result = render_video.validate_visual_delivery_manifest(scenes, credits, root)
        self.assertIn("Cinematic motion coverage failed", result)

    def test_rejects_timeline_path_traversal(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scenes, credits, _ = self._build_package(root)
            scenes[0]["shots"][0]["asset"] = "assets/../../outside.mp4"
            result = render_video.validate_visual_delivery_manifest(scenes, credits, root)
        self.assertIn("unsafe asset path", result)

    def test_rejects_missing_visual_asset_on_disk(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scenes, credits, assets = self._build_package(root)
            (assets / Path(scenes[0]["shots"][0]["asset"]).name).unlink()
            result = render_video.validate_visual_delivery_manifest(scenes, credits, root)
        self.assertIn("is missing or too small", result)

    def test_rejects_incorrect_number_of_scenes_or_visual_beats(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scenes, credits, _ = self._build_package(root)
            scenes[0]["shots"].pop()
            result = render_video.validate_visual_delivery_manifest(scenes, credits, root)
        self.assertIn("must contain exactly 2 visual beats", result)


if __name__ == "__main__":
    unittest.main()
