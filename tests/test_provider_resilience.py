import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import requests

import render_video
from main import is_gemini_quota_or_rate_limit_error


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

    def test_temporary_429_honours_only_one_short_retry_not_long_retry_after(self):
        responses = [
            make_response(429, '{"errors":[{"message":"rate limit exceeded"}]}', {"Retry-After": "120"}),
            make_response(200, '{"result":{"ok":true}}'),
        ]
        account, token = self.cloudflare_credentials()
        with account, token, patch.object(
            render_video._SESSION, "post", side_effect=responses
        ) as post, patch("render_video.time.sleep") as sleep:
            result = render_video.cloudflare_post_with_retry(
                "@cf/test/model", {"text": "hello"}, (15, 180), "test request"
            )

        self.assertEqual(result.status_code, 200)
        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once_with(1)
        self.assertNotIn("@cf/test/model", render_video._CLOUDFLARE_MODEL_DISABLED_REASONS)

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
        with (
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

    def test_gemini_image_timeout_disables_further_image_generation_calls(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(render_video, "ASSETS", Path(directory)), patch.object(
            render_video, "AI_KEY", "test-key"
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
            ):
                self.assertTrue(render_video.visual_matches_narration(
                    image_path, {"narration": "Astronaut repairs pump", "search_query": "ISS astronaut pump"}, 1, 1
                ))
                self.assertIn("timed out", render_video._VISION_DISABLED_REASON.lower())
                self.assertTrue(render_video.visual_matches_narration(
                    image_path, {"narration": "Astronaut inspects array", "search_query": "ISS astronaut array"}, 2, 1
                ))

        self.assertEqual(model.call_count, 1)


class GeminiQuotaClassificationTests(unittest.TestCase):
    def test_quota_and_rate_limit_responses_are_recognized(self):
        self.assertTrue(is_gemini_quota_or_rate_limit_error(RuntimeError("429 RESOURCE_EXHAUSTED")))
        self.assertTrue(is_gemini_quota_or_rate_limit_error(RuntimeError("used up your daily free allocation")))

    def test_unrelated_validation_error_is_not_misclassified_as_quota(self):
        self.assertFalse(is_gemini_quota_or_rate_limit_error(ValueError("invalid storyboard JSON")))


if __name__ == "__main__":
    unittest.main()
