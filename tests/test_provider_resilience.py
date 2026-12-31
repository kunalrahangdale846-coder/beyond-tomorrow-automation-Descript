import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import requests

import render_video
from main import is_gemini_quota_or_rate_limit_error, is_gemini_timeout_error


def make_response(status: int, body: str = "", headers: dict | None = None) -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response._content = body.encode("utf-8")
    response.headers.update(headers or {})
    return response


class CloudflareCircuitBreakerTests(unittest.TestCase):
    def setUp(self):
        render_video._CLOUDFLARE_ACCOUNT_DISABLED_REASON = ""
        render_video._CLOUDFLARE_MODEL_DISABLED_REASONS.clear()
        render_video._CLOUDFLARE_TTS_DISABLED_REASON = ""
        render_video._CF_IMAGE_DISABLED_REASON = ""
        render_video._CLOUDFLARE_TTS_SCENE_ATTEMPTS = 0
        render_video._AI_IMAGE_ATTEMPTS = 0
        render_video._VISION_REVIEW_ATTEMPTS = 0

    def cloudflare_credentials(self):
        return (
            patch.object(render_video, "CLOUDFLARE_ACCOUNT_ID", "test-account"),
            patch.object(render_video, "CLOUDFLARE_API_TOKEN", "test-token"),
        )

    def test_daily_neuron_quota_opens_account_breaker_without_waiting_or_retrying(self):
        response = make_response(
            429,
            '{"errors":[{"message":"you have used up your daily free allocation of 10,000 neurons"}]}',
            {"Retry-After": "3600"},
        )
        account, token = self.cloudflare_credentials()
        with account, token, patch.object(render_video._SESSION, "post", return_value=response) as post, patch(
            "render_video.time.sleep"
        ) as sleep:
            with self.assertRaises(render_video.AIProviderUnavailable):
                render_video.cloudflare_post_with_retry(
                    "@cf/deepgram/aura-2-en", {"text": "hello"}, (15, 180), "test TTS"
                )
            self.assertIn("account quota", render_video._CLOUDFLARE_ACCOUNT_DISABLED_REASON)
            with self.assertRaises(render_video.AIProviderUnavailable):
                render_video.cloudflare_post_with_retry(
                    "@cf/black-forest-labs/flux-1-schnell", {"prompt": "space"}, (15, 180), "test image"
                )

        self.assertEqual(post.call_count, 1)
        sleep.assert_not_called()

    def test_repeated_connection_failures_open_account_breaker_for_all_models(self):
        account, token = self.cloudflare_credentials()
        with account, token, patch.object(
            render_video._SESSION, "post",
            side_effect=[requests.ConnectionError("network unreachable"), requests.ConnectionError("network unreachable")],
        ) as post, patch("render_video.time.sleep") as sleep:
            with self.assertRaises(render_video.AIProviderUnavailable):
                render_video.cloudflare_post_with_retry(
                    "@cf/test/network-model", {"text": "hello"}, (15, 180), "test request"
                )
            with self.assertRaises(render_video.AIProviderUnavailable):
                render_video.cloudflare_post_with_retry(
                    "@cf/another/network-model", {"prompt": "space"}, (15, 180), "test image"
                )

        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once_with(1)
        self.assertIn("account/network connection unavailable", render_video._CLOUDFLARE_ACCOUNT_DISABLED_REASON)

    def test_any_429_opens_account_breaker_without_retry_or_sleep(self):
        response = make_response(
            429, '{"errors":[{"message":"rate limit exceeded"}]}',
            {"Retry-After": "120"},
        )
        account, token = self.cloudflare_credentials()
        with account, token, patch.object(
            render_video._SESSION, "post", return_value=response
        ) as post, patch("render_video.time.sleep") as sleep:
            with self.assertRaises(render_video.AIProviderUnavailable):
                render_video.cloudflare_post_with_retry(
                    "@cf/test/model", {"text": "hello"}, (15, 180), "test request"
                )
            with self.assertRaises(render_video.AIProviderUnavailable):
                render_video.cloudflare_post_with_retry(
                    "@cf/another-model", {"text": "again"}, (15, 180), "test request"
                )

        self.assertEqual(post.call_count, 1)
        sleep.assert_not_called()
        self.assertIn("HTTP 429", render_video._CLOUDFLARE_ACCOUNT_DISABLED_REASON)

    def test_repeated_5xx_disables_only_the_failing_model_after_one_retry(self):
        responses = [make_response(503, "temporarily unavailable")] * 2
        account, token = self.cloudflare_credentials()
        with account, token, patch.object(
            render_video._SESSION, "post", side_effect=responses
        ) as post, patch("render_video.time.sleep") as sleep:
            with self.assertRaises(render_video.AIProviderUnavailable):
                render_video.cloudflare_post_with_retry(
                    "@cf/test/model", {"text": "hello"}, (15, 180), "test request"
                )
            with self.assertRaises(render_video.AIProviderUnavailable):
                render_video.cloudflare_post_with_retry(
                    "@cf/test/model", {"text": "again"}, (15, 180), "test request"
                )

        self.assertEqual(post.call_count, 2)
        self.assertEqual(sleep.call_count, 1)
        self.assertIn("@cf/test/model", render_video._CLOUDFLARE_MODEL_DISABLED_REASONS)
        self.assertFalse(render_video._CLOUDFLARE_ACCOUNT_DISABLED_REASON)

    def test_connection_timeouts_are_retried_once_then_model_is_disabled(self):
        account, token = self.cloudflare_credentials()
        with account, token, patch.object(
            render_video._SESSION,
            "post",
            side_effect=[requests.Timeout("read timed out"), requests.Timeout("read timed out")],
        ) as post, patch("render_video.time.sleep") as sleep:
            with self.assertRaises(render_video.AIProviderUnavailable):
                render_video.cloudflare_post_with_retry(
                    "@cf/test/timeout-model", {"text": "hello"}, (15, 180), "test request"
                )
            with self.assertRaises(render_video.AIProviderUnavailable):
                render_video.cloudflare_post_with_retry(
                    "@cf/test/timeout-model", {"text": "again"}, (15, 180), "test request"
                )

        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once_with(1)

    def test_authentication_failure_disables_all_cloudflare_models(self):
        response = make_response(403, '{"errors":[{"message":"invalid token"}]}')
        account, token = self.cloudflare_credentials()
        with account, token, patch.object(render_video._SESSION, "post", return_value=response) as post:
            with self.assertRaises(render_video.AIProviderUnavailable):
                render_video.cloudflare_post_with_retry(
                    "@cf/test/model", {"text": "hello"}, (15, 180), "test request"
                )
            with self.assertRaises(render_video.AIProviderUnavailable):
                render_video.cloudflare_post_with_retry(
                    "@cf/other/model", {"prompt": "space"}, (15, 180), "test image"
                )
        self.assertEqual(post.call_count, 1)
        self.assertIn("authentication", render_video._CLOUDFLARE_ACCOUNT_DISABLED_REASON)

    def test_account_quota_prevents_all_later_cloudflare_image_calls(self):
        account, token = self.cloudflare_credentials()
        with account, token, patch.object(
            render_video, "_CLOUDFLARE_ACCOUNT_DISABLED_REASON", "daily neurons exhausted"
        ), patch.object(render_video._SESSION, "post") as post:
            self.assertIsNone(render_video.cloudflare_image("ISS pump connector", 1, 1))
        post.assert_not_called()

    def test_create_voice_switches_to_edge_once_for_all_remaining_scenes(self):
        render_video._CLOUDFLARE_ACCOUNT_DISABLED_REASON = ""
        render_video._CLOUDFLARE_TTS_DISABLED_REASON = ""
        account, token = self.cloudflare_credentials()
        with (
            account,
            token,
            patch.object(render_video, "ENABLE_CLOUDFLARE_TTS", True),
            patch(
                "render_video._create_cloudflare_voice",
                side_effect=render_video.AIProviderUnavailable("daily account quota exhausted"),
            ) as cloudflare,
            patch(
                "render_video._create_edge_tts_voice",
                new_callable=AsyncMock,
                return_value=Path("edge_voice.mp3"),
            ) as edge,
        ):
            first = self._run_voice(1)
            second = self._run_voice(2)

        self.assertEqual(first, Path("edge_voice.mp3"))
        self.assertEqual(second, Path("edge_voice.mp3"))
        self.assertEqual(cloudflare.call_count, 1)
        self.assertEqual(edge.await_count, 2)

    @staticmethod
    def _run_voice(scene_no: int):
        import asyncio
        return asyncio.run(render_video.create_voice({"narration": "A short narration."}, scene_no))


class GeminiCircuitBreakerTests(unittest.TestCase):
    def setUp(self):
        render_video._AI_DISABLED_REASON = ""
        render_video._VISION_DISABLED_REASON = ""
        render_video._VISION_REVIEW_ATTEMPTS = 0
        render_video._AI_IMAGE_ATTEMPTS = 0

    def test_gemini_image_timeout_disables_further_image_generation_calls(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(render_video, "ASSETS", Path(directory)), patch.object(
            render_video, "AI_KEY", "test-key"
        ), patch.object(
            render_video, "ENABLE_AI_IMAGES", True
        ), patch.object(
            render_video, "ENABLE_NANO_BANANA", True
        ), patch.object(
            render_video._SESSION, "post", side_effect=requests.Timeout("read operation timed out")
        ) as post:
            self.assertIsNone(render_video.gemini_image("ISS external cooling pump", 1, 1))
            self.assertIsNone(render_video.gemini_image("ISS solar array", 2, 1))

        self.assertEqual(post.call_count, 1)
        self.assertIn("timed out", render_video._AI_DISABLED_REASON.lower())

    def test_visual_review_timeout_opens_breaker_for_the_rest_of_the_run(self):
        with tempfile.TemporaryDirectory() as directory:
            image_path = Path(directory) / "frame.jpg"
            from PIL import Image
            Image.new("RGB", (120, 160), (20, 40, 60)).save(image_path)
            model = Mock(side_effect=TimeoutError("read operation timed out"))
            client = SimpleNamespace(models=SimpleNamespace(generate_content=model))
            with patch.object(render_video, "AI_KEY", "test-key"), patch.object(
                render_video, "_VISION_CLIENT", client
            ), patch.object(
                render_video, "local_source_visual_gate", return_value=True
            ), patch("render_video.time.sleep"):
                self.assertTrue(render_video.visual_matches_narration(
                    image_path, {"narration": "Astronaut repairs pump", "search_query": "ISS astronaut pump"}, 1, 1
                ))
                self.assertIn("timed out", render_video._VISION_DISABLED_REASON.lower())
                self.assertTrue(render_video.visual_matches_narration(
                    image_path, {"narration": "Astronaut inspects array", "search_query": "ISS astronaut array"}, 2, 1
                ))

        self.assertEqual(model.call_count, 2)



class NarrationProviderLockTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        render_video.CREDITS.clear()
        render_video._CREDITED.clear()
        render_video._CLOUDFLARE_ACCOUNT_DISABLED_REASON = ""
        render_video._CLOUDFLARE_TTS_DISABLED_REASON = ""
        render_video._CLOUDFLARE_MODEL_DISABLED_REASONS.clear()

    def tearDown(self):
        render_video.CREDITS.clear()
        render_video._CREDITED.clear()

    @staticmethod
    def add_voice_credit(scene_no: int, provider: str):
        path_name = f"voice_{scene_no:02}.mp3"
        if provider == "Cloudflare Deepgram Aura-2":
            kind, source = "AI-generated human-style narration", "Deepgram Aura-2 via Cloudflare Workers AI"
        else:
            kind, source = "AI text-to-speech narration", "Microsoft Edge TTS"
        render_video.add_credit(
            kind, path_name, source, "test voice",
            "test license", "https://example.com/voice",
        )

    async def test_mid_run_cloudflare_quota_switch_rebuilds_all_scenes_with_one_voice(self):
        async def initial_voice(scene, scene_no):
            provider = "Cloudflare Deepgram Aura-2" if scene_no == 1 else "Microsoft Edge TTS"
            self.add_voice_credit(scene_no, provider)
            return Path(f"output/assets/voice_{scene_no:02}.mp3")

        async def edge_voice(scene, scene_no):
            self.add_voice_credit(scene_no, "Microsoft Edge TTS")
            return Path(f"output/assets/voice_{scene_no:02}.mp3")

        scenes = [{"narration": f"Scene {index} narration."} for index in range(1, 4)]
        with tempfile.TemporaryDirectory() as directory, patch.object(
            render_video, "ASSETS", Path(directory)
        ), patch("render_video.create_voice", side_effect=initial_voice) as create, patch(
            "render_video._create_edge_tts_voice", new_callable=AsyncMock, side_effect=edge_voice
        ) as edge, patch("render_video.fit_voice_tracks_to_short_duration") as fit_duration:
            tracks = await render_video.prepare_voice_tracks(scenes)

        self.assertEqual(len(tracks), 3)
        self.assertEqual(create.await_count, 3)
        self.assertEqual(edge.await_count, 3)
        self.assertEqual(
            {render_video._voice_provider_for_asset(path) for path in tracks},
            {"Microsoft Edge TTS"},
        )
        self.assertFalse(any("Deepgram" in item["source"] for item in render_video.CREDITS))

    async def test_all_cloudflare_scenes_remain_cloudflare_without_unnecessary_regeneration(self):
        async def cloudflare_voice(scene, scene_no):
            self.add_voice_credit(scene_no, "Cloudflare Deepgram Aura-2")
            return Path(f"output/assets/voice_{scene_no:02}.mp3")

        scenes = [{"narration": f"Scene {index} narration."} for index in range(1, 4)]
        with patch("render_video.create_voice", side_effect=cloudflare_voice) as create, patch(
            "render_video._create_edge_tts_voice", new_callable=AsyncMock
        ) as edge, patch("render_video.fit_voice_tracks_to_short_duration") as fit_duration:
            tracks = await render_video.prepare_voice_tracks(scenes)

        self.assertEqual(create.await_count, 3)
        edge.assert_not_awaited()
        self.assertEqual(
            {render_video._voice_provider_for_asset(path) for path in tracks},
            {"Cloudflare Deepgram Aura-2"},
        )


class GeminiQuotaClassificationTests(unittest.TestCase):
    def test_quota_and_rate_limit_responses_are_recognized(self):
        self.assertTrue(is_gemini_quota_or_rate_limit_error(RuntimeError("429 RESOURCE_EXHAUSTED")))
        self.assertTrue(is_gemini_quota_or_rate_limit_error(RuntimeError("used up your daily free allocation")))

    def test_unrelated_validation_error_is_not_misclassified_as_quota(self):
        self.assertFalse(is_gemini_quota_or_rate_limit_error(ValueError("invalid storyboard JSON")))

    def test_gemini_deadlines_are_recognized_without_misclassifying_validation_errors(self):
        self.assertTrue(is_gemini_timeout_error(TimeoutError("read operation timed out")))
        self.assertTrue(is_gemini_timeout_error(RuntimeError("deadline exceeded")))
        self.assertFalse(is_gemini_timeout_error(ValueError("invalid storyboard JSON")))


if __name__ == "__main__":
    unittest.main()
