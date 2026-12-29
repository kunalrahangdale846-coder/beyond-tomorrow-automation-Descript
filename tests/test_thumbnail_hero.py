import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import render_video


class ThumbnailHeroTests(unittest.TestCase):
    def test_hbm_thumbnail_uses_the_approved_photo_instead_of_forcing_vector_art(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hero = root / "pixabay_hbm_hero.jpg"
            Image.new("RGB", (1200, 800), (230, 35, 28)).save(hero, quality=95)
            credit = {
                "filename": hero.name,
                "type": "Pixabay stock image",
                "source": "Pixabay",
                "creator": "VerifiedContributor",
                "license": "Pixabay Content License",
                "source_url": "https://pixabay.com/photos/semiconductor-chip-12345/",
                "notes": "Verified item-level source credit.",
            }
            with patch("render_video.OUT", root / "output"), patch("render_video.CREDITS", [credit]):
                thumbnail = render_video.create_thumbnail(
                    {
                        "selected_topic": "Mass production of HBM4E memory for AI systems",
                        "title": "HBM4E changes AI memory",
                        "scenes": [{"caption": "THE MEMORY BOTTLENECK"}],
                    },
                    hero,
                )
            with Image.open(thumbnail) as image:
                self.assertEqual(image.size, (1280, 720))
                red, green, blue = image.convert("RGB").getpixel((1160, 360))
            self.assertGreater(red, green + 70)
            self.assertGreater(red, blue + 70)


if __name__ == "__main__":
    unittest.main()
