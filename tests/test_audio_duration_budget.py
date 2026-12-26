import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import render_video


class AudioDurationBudgetTests(unittest.TestCase):
    def test_current_88_6_second_failure_fits_under_72_second_target(self):
        factor = render_video.calculate_voice_tempo_factor([88.6])
        self.assertAlmostEqual(factor, 88.6 / 72.0, places=5)
        self.assertLessEqual(factor, 1.25)

    def test_duration_already_within_budget_is_not_changed(self):
        self.assertEqual(
            render_video.calculate_voice_tempo_factor([18.0, 19.0, 20.0]),
            1.0,
        )

    def test_very_long_narration_fails_safely_instead_of_sounding_rushed(self):
        with self.assertRaisesRegex(RuntimeError, "Regenerate a shorter spoken script"):
            render_video.calculate_voice_tempo_factor([100.0])

    def test_invalid_track_durations_are_rejected(self):
        for value in (0.0, -1.0, float("nan"), float("inf")):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    render_video.calculate_voice_tempo_factor([value])

    def test_srt_timestamps_scale_with_audio_speed_without_changing_caption_text(self):
        original = (
            "1\n00:00:00,000 --> 00:00:03,000\nAstronauts repair the cooling\n\n"
            "2\n00:00:03,000 --> 00:00:06,000\npump outside the station\n\n"
            "3\n00:00:06,000 --> 00:00:09,000\nwhile controllers guide them.\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "subtitles_01.srt"
            path.write_text(original, encoding="utf-8")
            render_video._scale_srt_timeline(path, 1.5)
            updated = path.read_text(encoding="utf-8")

        self.assertIn("00:00:00,000 --> 00:00:02,000", updated)
        self.assertIn("00:00:02,000 --> 00:00:04,000", updated)
        self.assertIn("00:00:04,000 --> 00:00:06,000", updated)
        self.assertIn("Astronauts repair the cooling", updated)
        self.assertIn("pump outside the station", updated)
        self.assertIn("while controllers guide them.", updated)
        self.assertIsNone(
            render_video.validate_subtitle_content(
                updated,
                "Astronauts repair the cooling pump outside the station while controllers guide them.",
            )
        )

    def test_srt_retiming_rejects_missing_or_malformed_timestamp_files(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.srt"
            path.write_text("not a subtitle file", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "no valid timing rows"):
                render_video._scale_srt_timeline(path, 1.1)
            with self.assertRaisesRegex(RuntimeError, "subtitle file is missing"):
                render_video._scale_srt_timeline(Path(directory) / "missing.srt", 1.1)

    def test_full_duration_fit_retimes_mp3_and_srt_together_for_the_88_6_second_case(self):
        narration = (
            "Astronauts repair the cooling pump outside the station while controllers guide them."
        )
        subtitles = (
            "1\\n00:00:00,000 --> 00:00:03,000\\nAstronauts repair the cooling\\n\\n"
            "2\\n00:00:03,000 --> 00:00:06,000\\npump outside the station\\n\\n"
            "3\\n00:00:06,000 --> 00:00:09,000\\nwhile controllers guide them.\\n"
        )

        with tempfile.TemporaryDirectory() as directory:
            assets = Path(directory) / "assets"
            assets.mkdir()
            track = assets / "voice_01.mp3"
            track.write_bytes(b"original audio" * 200)
            subtitle_path = assets / "subtitles_01.srt"
            subtitle_path.write_text(subtitles, encoding="utf-8")

            def fake_ffmpeg(command):
                Path(command[-1]).write_bytes(b"retimed audio" * 200)

            with patch.object(render_video, "ASSETS", assets), patch.object(
                render_video, "media_duration", side_effect=[88.6, 72.0, 72.0]
            ) as probe, patch.object(render_video, "run", side_effect=fake_ffmpeg) as ffmpeg:
                factor = render_video.fit_voice_tracks_to_short_duration(
                    [track], [{"narration": narration}]
                )

            updated = subtitle_path.read_text(encoding="utf-8")

        self.assertAlmostEqual(factor, 88.6 / 72.0, places=5)
        self.assertEqual(probe.call_count, 3)
        self.assertEqual(ffmpeg.call_count, 1)
        self.assertIn(f"atempo={factor:.6f}", ffmpeg.call_args.args[0])
        self.assertIn("Astronauts repair the cooling", updated)
        self.assertIn("pump outside the station", updated)
        self.assertIn("while controllers guide them.", updated)
        self.assertIsNone(render_video.validate_subtitle_content(updated, narration))

    def test_subtitles_are_still_validated_when_audio_needs_no_speed_adjustment(self):
        with tempfile.TemporaryDirectory() as directory:
            assets = Path(directory) / "assets"
            assets.mkdir()
            malformed = assets / "subtitles_01.srt"
            malformed.write_text("caption without valid timing", encoding="utf-8")

            with patch.object(render_video, "ASSETS", assets), patch.object(
                render_video, "media_duration", return_value=20.0
            ):
                with self.assertRaisesRegex(RuntimeError, "subtitle validation failed"):
                    render_video.fit_voice_tracks_to_short_duration(
                        [Path(directory) / "voice_01.mp3"],
                        [{"narration": "A valid spoken sentence."}],
                    )

    def test_tempo_factor_validation_rejects_invalid_limits(self):
        with self.assertRaises(ValueError):
            render_video.calculate_voice_tempo_factor([50.0], max_video_seconds=0)
        with self.assertRaises(ValueError):
            render_video.calculate_voice_tempo_factor([50.0], max_speed_factor=0.9)


if __name__ == "__main__":
    unittest.main()
