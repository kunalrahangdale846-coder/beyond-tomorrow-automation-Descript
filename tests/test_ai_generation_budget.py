import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import render_video


class NanoBananaBudgetTests(unittest.TestCase):
    def test_image_generation_is_disabled_without_paid_opt_in(self):
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(render_video, "ASSETS", Path(directory)),
                patch.object(render_video, "ENABLE_AI_IMAGES", False),
                patch.object(render_video, "ENABLE_NANO_BANANA", False),
                patch.object(render_video, "AI_KEY", "test-api-key"),
                patch.object(render_video, "_AI_DISABLED_REASON", ""),
                patch.object(render_video._SESSION, "post") as post,
            ):
                result = render_video.gemini_image("A cinematic semiconductor memory package", 1, 1)
        self.assertIsNone(result)
        post.assert_not_called()

    def test_image_generation_stops_at_per_run_cap_without_calling_api(self):
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(render_video, "ASSETS", Path(directory)),
                patch.object(render_video, "ENABLE_AI_IMAGES", True),
                patch.object(render_video, "ENABLE_NANO_BANANA", True),
                patch.object(render_video, "AI_KEY", "test-api-key"),
                patch.object(render_video, "AI_IMAGE_MAX_PER_RUN", 2),
                patch.object(render_video, "_AI_IMAGE_ATTEMPTS", 2),
                patch.object(render_video, "_AI_DISABLED_REASON", ""),
                patch.object(render_video._SESSION, "post") as post,
            ):
                result = render_video.gemini_image("A cinematic semiconductor memory package", 1, 1)

        self.assertIsNone(result)
        post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
