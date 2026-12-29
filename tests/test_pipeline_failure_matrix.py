import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import render_video


class FullPipelineFailureMatrixTests(unittest.TestCase):
    def setUp(self):
        render_video._CLOUDFLARE_ACCOUNT_DISABLED_REASON = ""
        render_video._CLOUDFLARE_MODEL_DISABLED_REASONS.clear()
        render_video._CLOUDFLARE_TTS_DISABLED_REASON = ""
        render_video._CF_IMAGE_DISABLED_REASON = ""
        render_video._AI_DISABLED_REASON = ""
        render_video._VISION_DISABLED_REASON = ""
        render_video._NASA_DISABLED_REASON = ""
        render_video._COMMONS_DISABLED_REASON = ""
        render_video._OPENVERSE_DISABLED_REASON = ""
        render_video._PIXABAY_DISABLED_REASON = ""
        render_video._PIXABAY_IMAGE_IDS_USED.clear()
        render_video._PIXABAY_VIDEO_IDS_USED.clear()
        render_video._PIXABAY_CREATOR_COUNTS.clear()
        render_video._NASA_VIDEO_IDS_USED.clear()

    def tearDown(self):
        render_video._CLOUDFLARE_ACCOUNT_DISABLED_REASON = ""
        render_video._CLOUDFLARE_MODEL_DISABLED_REASONS.clear()
        render_video._CLOUDFLARE_TTS_DISABLED_REASON = ""
        render_video._CF_IMAGE_DISABLED_REASON = ""
        render_video._AI_DISABLED_REASON = ""
        render_video._VISION_DISABLED_REASON = ""
        render_video._NASA_DISABLED_REASON = ""
        render_video._COMMONS_DISABLED_REASON = ""
        render_video._OPENVERSE_DISABLED_REASON = ""
        render_video._PIXABAY_DISABLED_REASON = ""
        render_video._PIXABAY_IMAGE_IDS_USED.clear()
        render_video._PIXABAY_VIDEO_IDS_USED.clear()
        render_video._NASA_VIDEO_IDS_USED.clear()

    @staticmethod
    def pixabay_video_hit():
        return {
            "id": 1234567,
            "user": "SpaceMediaCreator",
            "tags": "ISS astronaut pump connector spacewalk",
            "duration": 18,
            "videos": {
                "large": {
                    "url": "https://cdn.example.test/iss-spacewalk.mp4",
                    "width": 1920,
                    "height": 1080,
                }
            },
        }

    def test_cloudflare_image_budget_cap_prevents_additional_generation(self):
        with (
            patch.object(render_video, "CLOUDFLARE_IMAGE_MAX_PER_RUN", 0),
            patch.object(render_video, "_CF_IMAGE_GENERATION_ATTEMPTS", 0),
            patch("render_video.cloudflare_post_with_retry") as post,
        ):
            result = render_video.cloudflare_image("AI chiplet packaging", 1, 1)
        self.assertIsNone(result)
        post.assert_not_called()

    def test_cloudflare_quota_and_gemini_timeout_together_still_allow_verified_local_source(self):
        credit = {
            "type": "Pixabay stock image",
            "filename": "pixabay_scene_01_shot_01.jpg",
            "source": "Pixabay",
            "creator": "SpaceMediaCreator",
            "license": "Pixabay Content License; verify current license and item page before publication",
            "source_url": "https://pixabay.com/photos/iss-spacewalk-astronaut-1234567/",
            "notes": "Pixabay API tags: ISS, astronaut, pump, connector.",
        }
        self.assertTrue(render_video.is_verified_pixabay_credit(credit))
        with (
            patch.object(render_video, "_CLOUDFLARE_ACCOUNT_DISABLED_REASON", "daily neuron quota exhausted"),
            patch.object(render_video, "_VISION_DISABLED_REASON", "Gemini review timed out"),
            patch.object(render_video, "CREDITS", [credit]),
            patch("render_video.local_source_relevance_score", return_value=4),
            patch("render_video.local_visual_quality_score", return_value=0.86),
        ):
            accepted = render_video.local_source_visual_gate(
                Path(credit["filename"]),
                {"search_query": "ISS astronaut pump connector"},
                [],
                1,
                1,
            )
        self.assertTrue(accepted)

    def test_all_optional_providers_down_fails_closed_for_non_iss_topic(self):
        shot = {"search_query": "a newly discovered exoplanet atmosphere"}
        with (
            patch.object(render_video, "_CURRENT_TOPIC", "A newly discovered exoplanet atmosphere"),
            patch("render_video.is_curiosity_topic", return_value=False),
            patch("render_video.is_iss_spacewalk_topic", return_value=False),
            patch("render_video.visual_query_variants", return_value=["exoplanet atmosphere telescope spectrum"]),
            patch("render_video.nasa_video", return_value=None),
            patch("render_video.pixabay_video", return_value=None),
            patch("render_video.gemini_video", return_value=None),
            patch("render_video.nasa_image", return_value=None),
            patch("render_video.openverse_image", return_value=None),
            patch("render_video.pixabay_image", return_value=None),
            patch("render_video.commons_image", return_value=None),
            patch("render_video.cloudflare_image", return_value=None),
            patch("render_video.gemini_image", return_value=None),
            patch("render_video.create_fallback_visual") as fallback,
        ):
            with self.assertRaisesRegex(RuntimeError, "No source or generated image passed"):
                render_video.get_visual(shot, 1, 1)
        fallback.assert_not_called()

    def test_all_optional_providers_down_rejects_iss_story_without_approved_visual(self):
        shot = {"search_query": "ISS astronaut pump connector"}
        with (
            patch.object(render_video, "_CURRENT_TOPIC", "ISS spacewalk pump connector repairs"),
            patch("render_video.is_curiosity_topic", return_value=False),
            patch("render_video.is_iss_spacewalk_topic", return_value=True),
            patch("render_video.iss_spacewalk_visual_queries", return_value=[
                "NASA ISS astronaut spacewalk pump connector",
                "NASA ISS external fluid line repair",
            ]),
            patch("render_video.nasa_plus_spacewalk_video", return_value=None),
            patch("render_video.iss_curated_archive_video", return_value=None),
            patch("render_video.visual_query_variants", return_value=["ISS astronaut pump connector"]),
            patch("render_video.nasa_video", return_value=None),
            patch("render_video.pixabay_video", return_value=None),
            patch("render_video.gemini_video", return_value=None),
            patch("render_video.nasa_image", return_value=None),
            patch("render_video.openverse_image", return_value=None),
            patch("render_video.pixabay_image", return_value=None),
            patch("render_video.commons_image", return_value=None),
            patch("render_video.cloudflare_image", return_value=None),
            patch("render_video.gemini_image", return_value=None),
            patch("render_video.create_fallback_visual") as fallback,
        ):
            with self.assertRaisesRegex(RuntimeError, "No source or generated image passed"):
                render_video.get_visual(shot, 1, 1)
        fallback.assert_not_called()

    def test_oversized_first_nasa_clip_does_not_block_second_relevant_clip(self):
        search_response = Mock()
        search_response.raise_for_status.return_value = None
        search_response.json.return_value = {
            "collection": {
                "items": [
                    {
                        "data": [{
                            "nasa_id": "ISS-FIRST",
                            "title": "ISS astronaut spacewalk pump connector repair",
                            "description": "International Space Station extravehicular activity.",
                            "center": "NASA/JSC",
                        }],
                        "href": "https://images-assets.nasa.gov/video/first/collection.json",
                    },
                    {
                        "data": [{
                            "nasa_id": "ISS-SECOND",
                            "title": "ISS astronaut spacewalk pump connector repair",
                            "description": "International Space Station extravehicular activity.",
                            "center": "NASA/JSC",
                        }],
                        "href": "https://images-assets.nasa.gov/video/second/collection.json",
                    },
                ]
            }
        }
        first_listing = Mock()
        first_listing.raise_for_status.return_value = None
        first_listing.json.return_value = [
            "https://images-assets.nasa.gov/video/first/ISS-FIRST_1080p30.mp4"
        ]
        second_listing = Mock()
        second_listing.raise_for_status.return_value = None
        second_listing.json.return_value = [
            "https://images-assets.nasa.gov/video/second/ISS-SECOND_720p30.mp4"
        ]

        def render_excerpt(url, target, start, duration):
            if "first" in url:
                raise RuntimeError("Remote source returned HTTP 503 while seeking")
            target.write_bytes(b"valid-placeholder-portrait-excerpt" * 1000)
            return target

        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(render_video, "ASSETS", Path(directory)),
                patch.object(render_video, "_NASA_DISABLED_REASON", ""),
                patch.object(
                    render_video._SESSION,
                    "get",
                    side_effect=[search_response, first_listing, second_listing],
                ) as get,
                patch("render_video.relevant_nasa_item", return_value=True),
                patch("render_video.remote_video_duration", return_value=203.9),
                patch("render_video.render_remote_video_excerpt", side_effect=render_excerpt) as trim,
                patch("render_video.add_credit") as add_credit,
            ):
                result = render_video.nasa_video("ISS astronaut pump connector repair", 1, 1)
                result_exists = result.is_file() if result else False

        self.assertIsNotNone(result)
        self.assertEqual(result.name, "nasa_scene_01_shot_01.mp4")
        self.assertTrue(result_exists)
        self.assertEqual(get.call_count, 3)
        self.assertEqual(trim.call_count, 2)
        self.assertIn("ISS-SECOND", render_video._NASA_VIDEO_IDS_USED)
        self.assertEqual(add_credit.call_count, 1)
        self.assertIn("203.9s source", add_credit.call_args.args[-1])

    def test_pixabay_video_duplicate_id_is_not_downloaded_twice(self):
        search_response = Mock()
        search_response.raise_for_status.return_value = None
        search_response.json.return_value = {"hits": [self.pixabay_video_hit()]}

        def download(url, target, **kwargs):
            target.write_bytes(b"valid-placeholder-video")
            return target

        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(render_video, "ASSETS", Path(directory)),
                patch.object(render_video, "PIXABAY_API_KEY", "test-key"),
                patch.object(render_video, "_PIXABAY_DISABLED_REASON", ""),
                patch.object(render_video._SESSION, "get", return_value=search_response) as get,
                patch("render_video.safe_download", side_effect=download) as safe_download,
                patch("render_video.media_duration", return_value=18.0),
                patch("render_video.add_credit") as add_credit,
            ):
                first = render_video.pixabay_video("ISS astronaut pump connector", 1, 1)
                first_exists = first.is_file() if first else False
                second = render_video.pixabay_video("ISS astronaut pump connector", 1, 2)

        self.assertIsNotNone(first)
        self.assertTrue(first_exists)
        self.assertIsNone(second)
        self.assertEqual(get.call_count, 2)
        self.assertEqual(safe_download.call_count, 1)
        self.assertEqual(add_credit.call_count, 1)
        self.assertIn("1234567", render_video._PIXABAY_VIDEO_IDS_USED)


if __name__ == "__main__":
    unittest.main()
