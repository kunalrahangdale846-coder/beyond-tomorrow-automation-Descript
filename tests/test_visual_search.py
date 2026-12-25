import unittest

from render_video import pixabay_tag_match_score, visual_query_variants


class VisualSearchTests(unittest.TestCase):
    def test_black_hole_search_expands_to_cinematic_subject_terms(self):
        variants = visual_query_variants({
            "search_query": "Black hole accretion disk and event horizon"
        })
        joined = " | ".join(variants).lower()
        self.assertIn("black hole", joined)
        self.assertIn("accretion disk", joined)
        self.assertIn("gravitational lensing", joined)
        self.assertIn("event horizon", joined)

    def test_pixabay_fused_blackhole_tag_matches_two_word_search(self):
        score = pixabay_tag_match_score(
            "black hole accretion disk",
            "blackhole, accretion, disk, deep space",
        )
        self.assertGreaterEqual(score, 4)

    def test_unrelated_pixabay_tags_do_not_match_black_hole_search(self):
        score = pixabay_tag_match_score(
            "black hole accretion disk",
            "forest, landscape, mountain, sunset",
        )
        self.assertLess(score, 2)


if __name__ == "__main__":
    unittest.main()
