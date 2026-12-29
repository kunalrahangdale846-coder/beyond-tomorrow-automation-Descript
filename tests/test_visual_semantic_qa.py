import unittest

from visual_semantic_qa import validate_visual_semantic_delivery


def shot(asset, query):
    return {"asset": "assets/" + asset, "search_query": query}


def credit(filename, creator, video_id, tags):
    return {
        "type": "Pixabay stock video",
        "filename": filename,
        "creator": creator,
        "source_url": f"https://pixabay.com/videos/id-{video_id}/",
        "notes": f"Pixabay API tags: {tags}. Selected rendition: large; dimensions: 1920x1080; duration: 10s.",
    }


class VisualSemanticQATests(unittest.TestCase):
    def test_unrelated_welding_footage_is_rejected(self):
        timeline = [{"scene_no": 1, "shots": [shot(
            "welding.mp4", "HBM memory stack beside AI accelerator chip package"
        )]}]
        credits = [credit(
            "welding.mp4", "welder", "135849",
            "welder, welding, steel, metal, sparks, factory, manufacturing, worker"
        )]
        report = validate_visual_semantic_delivery(timeline, credits)
        self.assertFalse(report["passed"])
        self.assertIn("do not match", report["errors"][0])

    def test_relevant_semiconductor_clip_passes(self):
        timeline = [{"scene_no": 1, "shots": [shot(
            "chip.mp4", "high bandwidth memory semiconductor package close up"
        )]}]
        credits = [credit(
            "chip.mp4", "chipmaker", "27593",
            "cpu, processor, electronics, chip, microprocessor, semiconductor, silicon"
        )]
        report = validate_visual_semantic_delivery(timeline, credits)
        self.assertTrue(report["passed"], report["errors"])

    def test_reused_pixabay_video_id_is_rejected(self):
        timeline = [{"scene_no": 1, "shots": [
            shot("one.mp4", "semiconductor chip package"),
            shot("two.mp4", "semiconductor chip package"),
        ]}]
        credits = [
            credit("one.mp4", "creator-a", "47214", "semiconductor, chip, circuit"),
            credit("two.mp4", "creator-b", "47214", "semiconductor, chip, circuit"),
        ]
        report = validate_visual_semantic_delivery(timeline, credits)
        self.assertFalse(report["passed"])
        self.assertTrue(report["duplicate_source_ids"])

    def test_creator_overuse_is_rejected(self):
        timeline = [{"scene_no": 1, "shots": [
            shot(f"{i}.mp4", "semiconductor chip package") for i in range(3)
        ]}]
        credits = [
            credit(f"{i}.mp4", "same-creator", str(1000+i), "semiconductor, chip, circuit")
            for i in range(3)
        ]
        report = validate_visual_semantic_delivery(timeline, credits)
        self.assertFalse(report["passed"])
        self.assertIn("same-creator", report["creator_overuse"])


if __name__ == "__main__":
    unittest.main()
