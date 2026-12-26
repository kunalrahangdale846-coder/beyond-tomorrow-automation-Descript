import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import render_video


class SubtitleQualityTests(unittest.TestCase):
    def test_single_long_sentence_becomes_three_or_more_short_beats(self):
        narration = (
            "Imagine astronauts repairing a stubborn cooling system outside the station "
            "while mission controllers guide every careful movement."
        )
        beats = render_video.split_narration_into_caption_beats(narration)
        self.assertGreaterEqual(len(beats), 3)
        self.assertTrue(all(len(beat.split()) <= 6 for beat in beats))
        self.assertEqual(" ".join(beats), narration)

    def test_multiple_short_sentences_still_make_three_beats(self):
        narration = "The pump stopped. The crew moved outside. Mission control guided the repair."
        beats = render_video.split_narration_into_caption_beats(narration)
        self.assertGreaterEqual(len(beats), 3)
        self.assertEqual(" ".join(beats), narration)

    def test_short_narration_does_not_create_empty_or_duplicate_beats(self):
        narration = "The pump is working again."
        beats = render_video.split_narration_into_caption_beats(narration)
        self.assertEqual(beats, [narration])

    def test_empty_narration_returns_no_beats(self):
        self.assertEqual(render_video.split_narration_into_caption_beats("  "), [])

    def test_whisper_single_scene_segment_is_split_and_keeps_total_time_window(self):
        narration = (
            "The astronauts carefully inspected the external pump connector before "
            "reconnecting the cooling line and confirming normal station operations."
        )
        rows = [(2.0, 12.0, narration)]
        split = render_video.split_timed_subtitle_rows(rows, narration)
        self.assertGreaterEqual(len(split), 3)
        self.assertAlmostEqual(split[0][0], 2.0)
        self.assertAlmostEqual(split[-1][1], 12.0)
        self.assertEqual(" ".join(row[2] for row in split), narration)
        for previous, current in zip(split, split[1:]):
            self.assertLessEqual(previous[1], current[0] + 1e-8)
            self.assertLessEqual(len(previous[2].split()), 6)

    def test_multiple_whisper_segments_are_each_split_when_they_are_too_long(self):
        first = "Astronauts inspect the pump and its electrical connector"
        second = "Mission control checks telemetry before approving the restart"
        narration = first + " " + second
        rows = [(0.0, 4.0, first), (4.0, 8.0, second)]
        split = render_video.split_timed_subtitle_rows(rows, narration)
        self.assertGreaterEqual(len(split), 3)
        self.assertEqual(" ".join(row[2] for row in split), narration)
        self.assertEqual(split[0][0], 0.0)
        self.assertEqual(split[-1][1], 8.0)

    def test_whisper_rows_with_invalid_or_insufficient_timings_request_fallback(self):
        narration = "Astronauts carefully inspect the external cooling pump connector before restarting the station cooling system."
        self.assertEqual(
            render_video.split_timed_subtitle_rows([(1.0, 1.0, narration)], narration),
            [],
        )
        self.assertEqual(
            render_video.split_timed_subtitle_rows([(0.0, 1.0, "Astronauts inspect it.")], narration),
            [],
        )

    def _srt(self, cues):
        return "\n\n".join(
            f"{index}\n00:00:{start:02d},000 --> 00:00:{end:02d},000\n{text}"
            for index, (start, end, text) in enumerate(cues, 1)
        ) + "\n"


    def test_whisper_timeout_proportional_fallback_keeps_all_words_inside_audio_duration(self):
        narration = (
            "A single Whisper segment is not enough to control the captions, "
            "so the local fallback divides the spoken sentence into readable beats."
        )
        duration = 5.25
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(render_video, "ASSETS", Path(directory)),
                patch("render_video.add_credit"),
            ):
                render_video._write_proportional_subtitles(narration, duration, 3)
            subtitle_path = Path(directory) / "subtitles_03.srt"
            content = subtitle_path.read_text(encoding="utf-8")
            self.assertIsNone(render_video.validate_subtitle_content(content, narration))
            blocks = [block.strip() for block in content.split("\\n\\n") if block.strip()]
            self.assertGreaterEqual(len(blocks), 3)
            end_timestamp = blocks[-1].splitlines()[1].split(" --> ")[1]
            hours, minutes, tail = end_timestamp.split(":")
            seconds, millis = tail.split(",")
            last_end = (
                int(hours) * 3600 + int(minutes) * 60 + int(seconds)
                + int(millis) / 1000
            )
            self.assertLessEqual(last_end, duration + 0.001)

    def test_validator_rejects_single_long_cue_for_long_scene(self):
        narration = "Astronauts repair the cooling pump outside the station while controllers guide them."
        error = render_video.validate_subtitle_content(
            self._srt([(0, 8, "Astronauts repair the cooling pump")]), narration
        )
        self.assertIn("requires at least 3", error)

    def test_validator_accepts_three_readable_narration_matched_cues(self):
        narration = "Astronauts repair the cooling pump outside the station while controllers guide them."
        cues = [
            (0, 2, "Astronauts repair the cooling"),
            (2, 4, "pump outside the station"),
            (4, 8, "while controllers guide them."),
        ]
        self.assertIsNone(render_video.validate_subtitle_content(self._srt(cues), narration))

    def test_validator_allows_a_single_beat_for_a_genuinely_short_scene(self):
        narration = "The pump is fixed."
        self.assertIsNone(
            render_video.validate_subtitle_content(
                self._srt([(0, 2, narration)]), narration
            )
        )

    def test_validator_rejects_bad_timestamp_and_non_positive_duration(self):
        narration = "The pump is fixed."
        bad_timestamp = "1\n00:00:xx,000 --> 00:00:02,000\nThe pump is fixed.\n"
        self.assertIn(
            "invalid SRT timestamp",
            render_video.validate_subtitle_content(bad_timestamp, narration),
        )
        zero_duration = self._srt([(2, 2, narration)])
        self.assertIn(
            "zero/negative duration",
            render_video.validate_subtitle_content(zero_duration, narration),
        )

    def test_validator_rejects_unreadable_overlong_caption(self):
        narration = "Astronauts carefully inspect the cooling pump connector."
        long_caption = "Astronauts carefully inspect the entire external cooling pump and its damaged connector before restarting the station."
        error = render_video.validate_subtitle_content(
            self._srt([(0, 4, long_caption)]), narration
        )
        self.assertIn("too long", error)

    def test_validator_rejects_caption_text_that_does_not_match_narration(self):
        narration = "Astronauts carefully inspect the cooling pump connector."
        incorrect = "A black hole swallowed a distant star."
        error = render_video.validate_subtitle_content(
            self._srt([(0, 2, incorrect)]), narration
        )
        self.assertIn("does not sufficiently match", error)


if __name__ == "__main__":
    unittest.main()
