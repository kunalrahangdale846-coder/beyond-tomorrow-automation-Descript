import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from render_video import (
    create_fallback_visual,
    is_approved_iss_reconstruction,
    validate_visual_asset_policy,
)


TOPIC = "Christmas Eve spacewalk disrupted by a finicky connector on the International Space Station"


def nasa_credit(filename: str) -> dict:
    return {
        "type": "NASA image",
        "filename": filename,
        "source": "NASA Image and Video Library",
        "creator": "NASA/JSC",
        "license": "NASA media; check item page for third-party restrictions",
        "source_url": f"https://images.nasa.gov/details/{filename}",
        "notes": "NASA library title: International Space Station extravehicular activity.",
    }


def reconstruction_credit(filename: str) -> dict:
    return {
        "type": "Original ISS explanatory reconstruction",
        "filename": filename,
        "source": "Beyond Tomorrow renderer",
        "creator": "Beyond Tomorrow",
        "license": "Original generated graphic",
        "source_url": "Not applicable",
        "notes": (
            "ISS extravehicular-activity reconstruction showing the station truss, solar arrays, "
            "an EVA astronaut and the external fluid-line service point. The image itself is visibly "
            "labelled 'ILLUSTRATIVE RECONSTRUCTION • NOT ARCHIVAL FOOTAGE'. It is not archival footage "
            "and it is not a NASA photograph; it is original explanatory artwork used only after source "
            "and AI image providers fail."
        ),
    }



def nasa_plus_credit(filename: str) -> dict:
    return {
        "type": "NASA+ official ISS spacewalk video",
        "filename": filename,
        "source": "NASA+ official video archive",
        "creator": "NASA",
        "license": "NASA media; review event page for third-party restrictions",
        "source_url": "https://plus.nasa.gov/scheduled-video/u-s-spacewalk-102/",
        "notes": "Official U.S. Spacewalk 102 archive with ISS EVA coverage.",
    }


def pixabay_credit(filename: str, image_id: int) -> dict:
    return {
        "type": "Pixabay stock image",
        "filename": filename,
        "source": "Pixabay",
        "creator": f"Verified creator {image_id}",
        "license": "Pixabay Content License; verify current licence and item page before publication",
        "source_url": f"https://pixabay.com/photos/iss-spacewalk-{image_id}/",
        "notes": "Pixabay API tags: ISS, astronaut, spacewalk.",
    }


class VisualFallbackPolicyTests(unittest.TestCase):
    def setUp(self):
        self.source_names = [f"nasa_image_scene_{i:02}_shot_01.jpg" for i in range(1, 10)]
        self.fallback_names = [f"original_scene_{i:02}_shot_01.jpg" for i in range(1, 6)]
        self.names = self.source_names + self.fallback_names
        self.credits = (
            [nasa_credit(name) for name in self.source_names]
            + [reconstruction_credit(name) for name in self.fallback_names]
        )


    def test_generated_iss_reconstruction_uses_the_exact_approved_disclosure(self):
        with tempfile.TemporaryDirectory() as directory:
            assets = Path(directory) / "assets"
            with patch("render_video.ASSETS", assets), patch(
                "render_video._CURRENT_TOPIC", TOPIC
            ), patch("render_video.CREDITS", []) as credits:
                visual = create_fallback_visual(
                    {
                        "search_query": "ISS astronaut spacewalk external fluid line pump module",
                        "visual_prompt": "Illustrative ISS astronaut EVA at external pump service point",
                        "narration": "The astronaut works on the external cooling pump connection.",
                    },
                    2,
                    1,
                )
                self.assertTrue(visual.is_file())
                self.assertEqual(len(credits), 1)
                self.assertTrue(
                    is_approved_iss_reconstruction(visual.name, TOPIC, credits)
                )
                note = credits[0]["notes"].lower()
                for required in (
                    "iss extravehicular-activity reconstruction",
                    "station truss",
                    "solar arrays",
                    "external fluid-line service point",
                    "illustrative reconstruction",
                    "not archival footage",
                    "not a nasa photograph",
                ):
                    self.assertIn(required, note)

    def test_allows_five_disclosed_iss_reconstructions_with_nine_attributed_sources(self):
        result = validate_visual_asset_policy(self.names, TOPIC, self.credits)
        self.assertIsNotNone(result)
        self.assertTrue(result.startswith("ISS visual fallback policy PASS:"))

    def test_allows_reconstruction_for_iss_pump_repair_topic_without_spacewalk_keyword(self):
        topic = "International Space Station thermal cooling pump repairs"
        with tempfile.TemporaryDirectory() as directory:
            assets = Path(directory) / "assets"
            with patch("render_video.ASSETS", assets), patch(
                "render_video._CURRENT_TOPIC", topic
            ), patch("render_video.CREDITS", []) as credits:
                visual = create_fallback_visual(
                    {
                        "search_query": "ISS external thermal cooling pump repair",
                        "visual_prompt": "Illustrative ISS external pump repair reconstruction",
                        "narration": "The crew services the station's external cooling pump.",
                    },
                    1,
                    2,
                )
                self.assertTrue(visual.is_file())
                self.assertTrue(
                    is_approved_iss_reconstruction(visual.name, topic, credits)
                )

    def test_rejects_original_fallback_for_non_iss_topic(self):
        result = validate_visual_asset_policy(
            self.names, "NASA Webb telescope discovers a distant galaxy", self.credits
        )
        self.assertIn("only a topic-specific, approved ISS reconstruction", result)

    def test_rejects_generic_infographic_credit_even_for_iss_topic(self):
        credits = list(self.credits)
        credits[-1] = {
            **credits[-1],
            "type": "Original programmatic science infographic",
            "notes": "Generic science visual.",
        }
        result = validate_visual_asset_policy(self.names, TOPIC, credits)
        self.assertIn("Unapproved or undisclosed original visual fallback", result)

    def test_rejects_missing_or_duplicate_reconstruction_credit(self):
        credits = [item for item in self.credits if item["filename"] != self.fallback_names[0]]
        credits.append(reconstruction_credit(self.fallback_names[0]))
        credits.append(reconstruction_credit(self.fallback_names[0]))
        result = validate_visual_asset_policy(self.names, TOPIC, credits)
        self.assertIn("Unapproved or undisclosed original visual fallback", result)

    def test_rejects_more_than_five_reconstructions_in_fourteen_visuals(self):
        source_names = self.source_names[:8]
        fallback_names = self.fallback_names + ["original_scene_06_shot_01.jpg"]
        names = source_names + fallback_names
        credits = (
            [nasa_credit(name) for name in source_names]
            + [reconstruction_credit(name) for name in fallback_names]
        )
        self.assertEqual(len(names), 14)
        result = validate_visual_asset_policy(names, TOPIC, credits)
        self.assertIn("at most 5 of 14 visual beats", result)

    def test_rejects_less_than_nine_attributed_source_visuals(self):
        credits = [item for item in self.credits if item["filename"] != self.source_names[-1]]
        result = validate_visual_asset_policy(self.names, TOPIC, credits)
        self.assertIn("at least 9 independently attributed", result)

    def test_unlicensed_pixabay_asset_does_not_count_as_attributed_source(self):
        credits = [
            {
                "type": "Pixabay stock image",
                "filename": self.source_names[-1],
                "source": "Pixabay",
                "creator": "unknown",
                "license": "Pixabay content license",
                "source_url": "https://pixabay.com/",
                "notes": "Pixabay result.",
            } if item["filename"] == self.source_names[-1] else dict(item)
            for item in self.credits
        ]
        result = validate_visual_asset_policy(self.names, TOPIC, credits)
        self.assertIn("at least 9 independently attributed", result)

    def test_adaptive_eight_visual_edit_scales_source_threshold_and_counts_verified_pixabay(self):
        nasa_names = self.source_names[:4]
        pixabay_names = ["pixabay_image_scene_01_shot_02.jpg", "pixabay_image_scene_02_shot_02.jpg"]
        fallback_names = self.fallback_names[:2]
        names = nasa_names + pixabay_names + fallback_names
        credits = (
            [nasa_credit(name) for name in nasa_names]
            + [pixabay_credit(name, index + 101) for index, name in enumerate(pixabay_names)]
            + [reconstruction_credit(name) for name in fallback_names]
        )
        self.assertEqual(len(names), 8)
        result = validate_visual_asset_policy(names, TOPIC, credits)
        self.assertTrue(result.startswith("ISS visual fallback policy PASS:"), result)
        self.assertIn("6 attributed source visual(s)", result)

    def test_adaptive_eight_visual_edit_rejects_only_five_verified_sources(self):
        nasa_names = self.source_names[:4]
        pixabay_names = ["pixabay_image_scene_01_shot_02.jpg"]
        fallback_names = self.fallback_names[:3]
        names = nasa_names + pixabay_names + fallback_names
        credits = (
            [nasa_credit(name) for name in nasa_names]
            + [pixabay_credit(pixabay_names[0], 201)]
            + [reconstruction_credit(name) for name in fallback_names]
        )
        result = validate_visual_asset_policy(names, TOPIC, credits)
        self.assertIn("at least 6 independently attributed", result)

    def test_invalid_pixabay_item_page_does_not_count_as_source_visual(self):
        nasa_names = self.source_names[:4]
        pixabay_names = ["pixabay_image_scene_01_shot_02.jpg", "pixabay_image_scene_02_shot_02.jpg"]
        fallback_names = self.fallback_names[:2]
        credits = (
            [nasa_credit(name) for name in nasa_names]
            + [pixabay_credit(name, index + 301) for index, name in enumerate(pixabay_names)]
            + [reconstruction_credit(name) for name in fallback_names]
        )
        credits[4]["source_url"] = "https://pixabay.com/"
        result = validate_visual_asset_policy(
            nasa_names + pixabay_names + fallback_names, TOPIC, credits
        )
        self.assertIn("at least 6 independently attributed", result)

    def test_no_original_fallback_needs_no_emergency_exception(self):
        result = validate_visual_asset_policy(
            self.source_names, "NASA Webb telescope discovers a distant galaxy",
            [nasa_credit(name) for name in self.source_names],
        )
        self.assertIsNone(result)



    def test_official_nasa_plus_video_counts_as_an_attributed_nasa_source(self):
        nasa_images = self.source_names[:5]
        nasa_plus_names = [f"nasa_plus_spacewalk_scene_{i:02}_shot_01.mp4" for i in range(1, 5)]
        names = nasa_images + nasa_plus_names + self.fallback_names
        credits = (
            [nasa_credit(name) for name in nasa_images]
            + [nasa_plus_credit(name) for name in nasa_plus_names]
            + [reconstruction_credit(name) for name in self.fallback_names]
        )
        result = validate_visual_asset_policy(names, TOPIC, credits)
        self.assertIsNotNone(result)
        self.assertTrue(result.startswith("ISS visual fallback policy PASS:"))
        self.assertIn("9 attributed source visual(s)", result)

    def test_unofficial_nasa_plus_url_does_not_count_as_an_attributed_source(self):
        nasa_images = self.source_names[:5]
        nasa_plus_names = [f"nasa_plus_spacewalk_scene_{i:02}_shot_01.mp4" for i in range(1, 5)]
        names = nasa_images + nasa_plus_names + self.fallback_names
        credits = (
            [nasa_credit(name) for name in nasa_images]
            + [nasa_plus_credit(name) for name in nasa_plus_names]
            + [reconstruction_credit(name) for name in self.fallback_names]
        )
        credits[5]["source_url"] = "https://example.org/scheduled-video/u-s-spacewalk-102/"
        result = validate_visual_asset_policy(names, TOPIC, credits)
        self.assertIn("at least 9 independently attributed", result)

if __name__ == "__main__":
    unittest.main()
