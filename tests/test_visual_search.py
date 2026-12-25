import unittest

from render_video import (
    normalize_visual_qa_verdict,
    openverse_tag_match_score,
    pixabay_tag_match_score,
    visual_query_variants,
)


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


    def test_openverse_scores_direct_black_hole_metadata(self):
        score = openverse_tag_match_score(
            "M87 black hole event horizon",
            {
                "title": "Event Horizon Telescope image of M87",
                "tags": [{"name": "black hole"}, {"name": "accretion disk"}],
            },
        )
        self.assertGreaterEqual(score, 3)

    def test_visual_qa_accepts_a_list_containing_one_verdict(self):
        verdict = normalize_visual_qa_verdict(
            '[{"relevant": true, "score": 0.94, "visual_quality": 0.88, "depicted": "black hole"}]'
        )
        self.assertTrue(verdict["relevant"])
        self.assertEqual(verdict["score"], 0.94)
        self.assertEqual(verdict["visual_quality"], 0.88)

    def test_visual_qa_list_fails_closed_if_any_frame_is_irrelevant(self):
        verdict = normalize_visual_qa_verdict([
            {"relevant": True, "score": 0.91, "visual_quality": 0.9},
            {"relevant": False, "score": 0.20, "visual_quality": 0.8},
        ])
        self.assertFalse(verdict["relevant"])
        self.assertEqual(verdict["score"], 0.20)

if __name__ == "__main__":
    unittest.main()
