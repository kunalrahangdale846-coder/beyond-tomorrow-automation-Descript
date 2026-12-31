import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import render_video


class NanoBananaBudgetTests(unittest.TestCase):
    def test_workflow_disables_paid_gemini_images_without_explicit_opt_in(self):
        workflow = Path(".github/workflows/generate_script.yml").read_text(encoding="utf-8")
        self.assertIn("allow_nano_banana:", workflow)
        self.assertIn("default: false", workflow)
        self.assertIn("inputs.allow_nano_banana", workflow)
        self.assertIn("AI_IMAGE_MAX_PER_RUN: ${{ inputs.allow_nano_banana", workflow)
        self.assertIn("'1' || '0'", workflow)
        self.assertNotIn("secrets.GEMINI_API_KEY != '' && (vars.ENABLE_NANO_BANANA || 'true')", workflow)
        self.assertNotIn("secrets.GEMINI_API_KEY != '' && (vars.ENABLE_AI_IMAGES || 'true')", workflow)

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
