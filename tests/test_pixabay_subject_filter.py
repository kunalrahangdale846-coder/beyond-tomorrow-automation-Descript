import unittest

from render_video import (
    pixabay_creator_is_allowed,
    pixabay_subject_match_score,
)


class PixabaySubjectFilterTests(unittest.TestCase):
    def test_generic_welding_tags_do_not_match_semiconductor_search(self):
        score = pixabay_subject_match_score(
            "semiconductor wafer fabrication manufacturing cleanroom",
            "welder, welding, steel, metal, sparks, factory, manufacturing, worker",
        )
        self.assertEqual(score, 0)

    def test_real_semiconductor_tags_match_specific_query(self):
        score = pixabay_subject_match_score(
            "high bandwidth memory semiconductor package close up",
            "cpu, processor, electronics, chip, microprocessor, semiconductor, silicon",
        )
        self.assertGreaterEqual(score, 1)

    def test_microchip_is_accepted_as_chip_equivalent(self):
        score = pixabay_subject_match_score(
            "HBM memory chip package",
            "microchip, integrated circuit, semiconductor",
        )
        self.assertGreaterEqual(score, 1)

    def test_creator_limit_is_two_assets_per_film(self):
        counts = {"same-creator": 2}
        self.assertFalse(pixabay_creator_is_allowed("same-creator", counts))
        self.assertTrue(pixabay_creator_is_allowed("different-creator", counts))
        self.assertFalse(pixabay_creator_is_allowed("", counts))


if __name__ == "__main__":
    unittest.main()
