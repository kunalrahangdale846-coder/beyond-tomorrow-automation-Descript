import unittest

from render_video import validate_visual_asset_policy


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
            "labelled 'ILLUSTRATIVE RECONSTRUCTION • NOT ARCHIVAL FOOTAGE'. This is not archival "
            "footage or a NASA photograph; it is original explanatory artwork used only after source "
            "and AI image providers fail."
        ),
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

    def test_allows_five_disclosed_iss_reconstructions_with_nine_attributed_sources(self):
        result = validate_visual_asset_policy(self.names, TOPIC, self.credits)
        self.assertIsNotNone(result)
        self.assertTrue(result.startswith("ISS visual fallback policy PASS:"))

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

    def test_rejects_more_than_five_reconstructions(self):
        extra_name = "original_scene_06_shot_01.jpg"
        names = self.names + [extra_name]
        credits = self.credits + [reconstruction_credit(extra_name)]
        result = validate_visual_asset_policy(names, TOPIC, credits)
        self.assertIn("at most 5 of 14 visual beats", result)

    def test_rejects_less_than_nine_attributed_source_visuals(self):
        credits = [item for item in self.credits if item["filename"] != self.source_names[-1]]
        result = validate_visual_asset_policy(self.names, TOPIC, credits)
        self.assertIn("at least 9 independently attributed", result)

    def test_unlicensed_pixabay_asset_does_not_count_as_attributed_source(self):
        credits = [dict(item) for item in self.credits]
        credits = [
            {
                "type": "Pixabay stock image",
                "filename": self.source_names[-1],
                "source": "Pixabay",
                "creator": "unknown",
                "license": "Pixabay content license",
                "source_url": "https://pixabay.com/",
                "notes": "Pixabay result.",
            } if item["filename"] == self.source_names[-1] else item
            for item in credits
        ]
        result = validate_visual_asset_policy(self.names, TOPIC, credits)
        self.assertIn("at least 9 independently attributed", result)

    def test_no_original_fallback_needs_no_emergency_exception(self):
        result = validate_visual_asset_policy(
            self.source_names, "NASA Webb telescope discovers a distant galaxy",
            [nasa_credit(name) for name in self.source_names],
        )
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
        result = validate_visual_asset_policy(
            self.source_names, "NASA Webb telescope discovers a distant galaxy",
            [nasa_credit(name) for name in self.source_names],
        )
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
