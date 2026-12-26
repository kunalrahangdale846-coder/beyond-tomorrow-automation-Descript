import unittest
from unittest.mock import Mock, patch

import requests

import render_video


class ProviderBackoffTests(unittest.TestCase):
    def test_shared_get_retry_policy_never_retries_or_waits_on_http_429(self):
        self.assertNotIn(429, render_video._RETRY.status_forcelist)
        self.assertFalse(render_video._RETRY.respect_retry_after_header)
        self.assertEqual(render_video._RETRY.total, 2)

    def test_nasa_rate_limit_disables_both_video_and_image_searches_for_run(self):
        response = Mock(status_code=429, headers={"Retry-After": "3600"})
        response.raise_for_status.side_effect = requests.HTTPError(
            "429 Too Many Requests", response=response
        )
        with (
            patch("render_video._NASA_DISABLED_REASON", ""),
            patch("render_video._SESSION.get", return_value=response) as get,
        ):
            self.assertIsNone(render_video.nasa_video("ISS spacewalk", 1, 1))
            self.assertIsNone(render_video.nasa_image("ISS spacewalk", 1, 1))
            get.assert_called_once()

    def test_commons_rate_limit_disables_followup_searches_for_run(self):
        response = Mock(status_code=429, headers={"Retry-After": "3600"})
        response.raise_for_status.side_effect = requests.HTTPError(
            "429 Too Many Requests", response=response
        )
        with (
            patch("render_video._COMMONS_DISABLED_REASON", ""),
            patch("render_video._SESSION.get", return_value=response) as get,
        ):
            self.assertIsNone(render_video.commons_image("black hole", 1, 1))
            self.assertIsNone(render_video.commons_image("black hole", 1, 2))
            get.assert_called_once()


if __name__ == "__main__":
    unittest.main()
