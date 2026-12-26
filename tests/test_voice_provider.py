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
