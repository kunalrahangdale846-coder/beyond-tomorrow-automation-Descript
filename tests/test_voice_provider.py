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
        render_video._CLOUDFLARE_TTS_SCENE_ATTEMPTS = 0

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


    async def test_edge_tts_speaks_full_scene_once_and_times_captions_separately(self):
        narration = (
            "Imagine astronauts repairing a stubborn cooling system outside the station. "
            "Mission controllers guide every careful movement while the crew works above Earth."
        )
        calls = []

        class FakeCommunicate:
            def __init__(self, text, **kwargs):
                calls.append({"text": text, "kwargs": kwargs})

            async def save(self, path):
                Path(path).write_bytes(b"fake full scene Edge TTS output" * 100)

        def fake_ffmpeg(command):
            Path(command[-1]).parent.mkdir(parents=True, exist_ok=True)
            Path(command[-1]).write_bytes(b"normalized full scene audio" * 100)

        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(render_video, "ASSETS", Path(directory)),
                patch("render_video.edge_tts.Communicate", FakeCommunicate),
                patch("render_video.media_duration", return_value=6.0),
                patch("render_video.run", side_effect=fake_ffmpeg) as ffmpeg,
                patch("render_video.add_credit"),
            ):
                audio = await render_video._create_edge_tts_voice(
                    {"narration": narration, "delivery": "wonder"},
                    1,
                )

            self.assertTrue(audio.is_file())
            self.assertEqual(len(calls), 1, "The entire scene must be synthesized in one TTS request.")
            self.assertEqual(calls[0]["text"], narration)
            self.assertEqual(calls[0]["kwargs"]["voice"], render_video.VOICE)
            self.assertIn("+5Hz", calls[0]["kwargs"]["pitch"])
            self.assertEqual(ffmpeg.call_count, 1)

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
            self.assertLessEqual(last_end, 6.0)
            self.assertGreater(last_end, 5.8)

    async def test_edge_tts_failure_uses_quota_independent_piper_backup(self):
        with (
            patch("render_video._create_edge_tts_voice", side_effect=RuntimeError("Edge TTS network unavailable")),
            patch("render_video._create_piper_voice", return_value=Path("piper_voice.mp3")) as piper,
        ):
            result = await render_video._create_backup_voice(
                {"narration": "A complete narration sentence.", "delivery": "warm"}, 1
            )
        self.assertEqual(result, Path("piper_voice.mp3"))
        piper.assert_called_once()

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
