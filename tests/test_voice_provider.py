import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import render_video


class VoiceProviderTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        render_video._CLOUDFLARE_TTS_DISABLED_REASON = ""
        render_video._CLOUDFLARE_ACCOUNT_DISABLED_REASON = ""
        render_video._CLOUDFLARE_MODEL_DISABLED_REASONS.clear()

    async def test_exhausted_cloudflare_quota_switches_to_edge_once(self):
        quota_error = render_video.AIProviderUnavailable(
            "Cloudflare Workers AI Deepgram narration failed with HTTP 429: "
            "you have used up your daily free allocation of 10,000 neurons"
        )
        with (
            patch.object(render_video, "CLOUDFLARE_ACCOUNT_ID", "test-account"),
            patch.object(render_video, "CLOUDFLARE_API_TOKEN", "test-token"),
            patch.object(render_video, "ENABLE_CLOUDFLARE_TTS", True),
            patch("render_video._create_cloudflare_voice", side_effect=quota_error) as cloudflare,
            patch(
                "render_video._create_edge_tts_voice",
                new_callable=AsyncMock,
                return_value=Path("edge_voice.mp3"),
            ) as edge,
        ):
            first = await render_video.create_voice({"narration": "First scene."}, 1)
            second = await render_video.create_voice({"narration": "Second scene."}, 2)

        self.assertEqual(first, Path("edge_voice.mp3"))
        self.assertEqual(second, Path("edge_voice.mp3"))
        self.assertEqual(cloudflare.call_count, 1)
        self.assertEqual(edge.await_count, 2)
        self.assertIn("daily free allocation", render_video._CLOUDFLARE_TTS_DISABLED_REASON)


    async def test_edge_tts_single_sentence_creates_multiple_timed_caption_cues(self):
        narration = (
            "Imagine astronauts repairing a stubborn cooling system outside the station "
            "while mission controllers guide every careful movement."
        )

        class FakeCommunicate:
            def __init__(self, text, **kwargs):
                self.text = text

            async def save(self, path):
                Path(path).write_bytes(b"fake Edge TTS phrase audio" * 40)

        def fake_ffmpeg(command):
            Path(command[-1]).parent.mkdir(parents=True, exist_ok=True)
            Path(command[-1]).write_bytes(b"fake concatenated audio" * 80)

        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(render_video, "ASSETS", Path(directory)),
                patch("render_video.edge_tts.Communicate", FakeCommunicate),
                patch("render_video.media_duration", return_value=1.0),
                patch("render_video.run", side_effect=fake_ffmpeg),
                patch("render_video.add_credit"),
            ):
                audio = await render_video._create_edge_tts_voice(
                    {"narration": narration, "delivery": "wonder"},
                    1,
                )

            self.assertTrue(audio.is_file())
            subtitle_path = Path(directory) / "subtitles_01.srt"
            blocks = [
                block.strip()
                for block in subtitle_path.read_text(encoding="utf-8").split("\n\n")
                if block.strip()
            ]
            self.assertGreaterEqual(len(blocks), 3)
            cue_text = [block.splitlines()[2] for block in blocks]
            self.assertEqual(" ".join(cue_text), narration)
            end_timestamp = blocks[-1].splitlines()[1].split(" --> ")[1]
            hours, minutes, tail = end_timestamp.split(":")
            seconds, millis = tail.split(",")
            last_end = (
                int(hours) * 3600 + int(minutes) * 60 + int(seconds)
                + int(millis) / 1000
            )
            expected_audio_window = len(blocks) + 0.20 * (len(blocks) - 1)
            self.assertLessEqual(last_end, expected_audio_window + 0.01)

    async def test_non_quota_cloudflare_errors_are_not_silently_hidden(self):
        with (
            patch.object(render_video, "CLOUDFLARE_ACCOUNT_ID", "test-account"),
            patch.object(render_video, "CLOUDFLARE_API_TOKEN", "test-token"),
            patch.object(render_video, "ENABLE_CLOUDFLARE_TTS", True),
            patch(
                "render_video._create_cloudflare_voice",
                side_effect=RuntimeError("invalid Cloudflare credentials"),
            ),
            patch("render_video._create_edge_tts_voice", new_callable=AsyncMock) as edge,
        ):
            with self.assertRaisesRegex(RuntimeError, "invalid Cloudflare credentials"):
                await render_video.create_voice({"narration": "Scene."}, 1)
        edge.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
