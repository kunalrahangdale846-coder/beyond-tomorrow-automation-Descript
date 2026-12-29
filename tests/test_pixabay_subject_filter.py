import unittest

from render_video import pixabay_creator_is_allowed, pixabay_subject_match_score


class PixabaySubjectFilterTests(unittest.TestCase):
    def test_generic_welding_tags_do_not_match_semiconductor_search(self):
        score = pixabay_subject_match_score(
            "semiconductor wafer fabrication manufacturing cleanroom",
            "welder, welding, steel, metal, sparks, factory, manufacturing, worker",
        )
        self.assertEqual(score, 0)

    def test_related_processor_tags_match_hbm_semiconductor_visual(self):
        score = pixabay_subject_match_score(
            "high bandwidth memory semiconductor package close up",
            "cpu, processor, electronics, chip, microprocessor, silicon",
        )
        self.assertGreaterEqual(score, 1)

    def test_non_semiconductor_queries_keep_existing_generic_matching(self):
        self.assertEqual(
            pixabay_subject_match_score("spacewalk astronaut ISS pump", "spacewalk, astronaut, ISS, pump"),
            0,
        )

    def test_microchip_is_accepted_as_chip_equivalent(self):
        score = pixabay_subject_match_score("HBM memory chip package", "microchip, integrated circuit, semiconductor")
        self.assertGreaterEqual(score, 1)

    def test_creator_limit_is_two_assets_per_film(self):
        counts = {"same-creator": 2}
        self.assertFalse(pixabay_creator_is_allowed("same-creator", counts))
        self.assertTrue(pixabay_creator_is_allowed("different-creator", counts))
        self.assertFalse(pixabay_creator_is_allowed("", counts))

    def test_rejecting_a_provisional_clip_releases_its_creator_slot(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import render_video

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "pixabay_scene_01_shot_01.mp4"
            path.write_bytes(b"candidate-video")
            credit = {
                "type": "Pixabay stock video",
                "filename": path.name,
                "creator": "Same-Creator",
                "source_url": "https://pixabay.com/videos/id-123456/",
            }
            credits = [credit]
            credited = {(credit["type"], credit["filename"])}
            counts = {"same-creator": 2}
            with (
                patch.object(render_video, "CREDITS", credits),
                patch.object(render_video, "_CREDITED", credited),
                patch.object(render_video, "_PIXABAY_CREATOR_COUNTS", counts),
            ):
                render_video.discard_visual(path)
            self.assertFalse(path.exists())
            self.assertEqual(counts, {"same-creator": 1})
            self.assertTrue(render_video.pixabay_creator_is_allowed("same-creator", counts))


if __name__ == "__main__":
    unittest.main()
