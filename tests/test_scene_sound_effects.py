import unittest

from render_video import build_scene_sfx_source


class SceneSoundEffectTests(unittest.TestCase):
    def test_sound_effect_is_stereo_48khz_and_short(self):
        source = build_scene_sfx_source(3)
        self.assertIn("|", source)
        self.assertIn(":s=48000:d=1.250", source)
        self.assertIn("564", source)
        self.assertIn("1199", source)

    def test_each_scene_has_a_distinct_synth_profile(self):
        sources = {build_scene_sfx_source(scene) for scene in range(1, 8)}
        self.assertEqual(len(sources), 7)

    def test_invalid_scene_number_is_rejected(self):
        with self.assertRaises(ValueError):
            build_scene_sfx_source(0)


if __name__ == "__main__":
    unittest.main()
