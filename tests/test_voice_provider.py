import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import render_video


class VoiceProviderTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        render_video._CLOUDFLARE_TTS_DISABLED_REASON = ""

    async def test_exhausted_cloudflare_quota_switches_to_edge_once(self):
        quota_error = render_video.AIProviderUnavailable(
            "Cloudflare Workers AI Deepgram narration failed with HTTP 429: "
            "you have used up your daily free allocation of 10,000 neurons"
        )
        with (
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


    async def test_edge_tts_synthesizes_the_full_scene_in_one_continuous_take(self):
        narration = (
            "Imagine astronauts repairing a stubborn cooling system outside the station "
            "while mission controllers guide every careful movement."
        )
        calls = []

        class FakeCommunicate:
            def __init__(self, text, **kwargs):
                calls.append({"text": text, **kwargs})

            async def save(self, path):
                Path(path).write_bytes(b"complete continuous Edge TTS audio" * 80)

        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(render_video, "ASSETS", Path(directory)),
                patch("render_video.edge_tts.Communicate", FakeCommunicate),
                patch("render_video.media_duration", return_value=5.0),
                patch("render_video.add_credit"),
            ):
                audio = await render_video._create_edge_tts_voice(
                    {"narration": narration, "delivery": "wonder"},
                    1,
                )

            self.assertTrue(audio.is_file())
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0]["text"], narration)
            self.assertEqual(calls[0]["voice"], render_video.VOICE)
            subtitle_path = Path(directory) / "subtitles_01.srt"
            self.assertTrue(subtitle_path.is_file())
            self.assertIsNone(
                render_video.validate_subtitle_content(
                    subtitle_path.read_text(encoding="utf-8"), narration
                )
            )

    def test_narration_duration_gate_rejects_truncated_audio(self):
        narration = " ".join(["spoken"] * 18)
        with self.assertRaisesRegex(RuntimeError, "truncated or too fast"):
            render_video.validate_narration_audio_duration(
                narration, 2.0, "test TTS"
            )

    def test_narration_duration_gate_accepts_a_complete_scene(self):
        narration = " ".join(["spoken"] * 18)
        render_video.validate_narration_audio_duration(
            narration, 5.0, "test TTS"
        )

    async def test_non_quota_cloudflare_errors_are_not_silently_hidden(self):
        with (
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
