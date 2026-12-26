import math
import tempfile
import unittest
from pathlib import Path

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
            "1\\n00:00:00,000 --> 00:00:03,000\\nAstronauts repair the cooling\\n\\n"
            "2\\n00:00:03,000 --> 00:00:06,000\\npump outside the station\\n\\n"
            "3\\n00:00:06,000 --> 00:00:09,000\\nwhile controllers guide them.\\n"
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

    def test_tempo_factor_validation_rejects_invalid_limits(self):
        with self.assertRaises(ValueError):
            render_video.calculate_voice_tempo_factor([50.0], max_video_seconds=0)
        with self.assertRaises(ValueError):
            render_video.calculate_voice_tempo_factor([50.0], max_speed_factor=0.9)


if __name__ == "__main__":
    unittest.main()
