from contextlib import redirect_stdout
import io
from pathlib import Path
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

try:
    from PIL import Image

    import assemble_keymap_animation as animation
except ImportError:
    Image = None

BACKGROUND = "#282828"


@unittest.skipIf(Image is None, "Pillow is not installed")
class AssembleTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.frames = self.folder / "frames"
        self.frames.mkdir()

    def add_frames(self, *key_positions):
        """Write one frame per position, with a red key that far from the left."""
        for index, left in enumerate(key_positions):
            frame = Image.new("RGB", (300, 240), BACKGROUND)
            if left is not None:
                frame.paste("#ff0000", (left, 90, left + 40, 130))
            frame.save(self.frames / f"{index:04}.png")

    def assemble(self):
        output = self.folder / "out.png"
        with redirect_stdout(io.StringIO()):
            animation.assemble(self.frames, output)
        return output

    def test_it_plays_once_and_ends_on_the_last_frame(self):
        self.add_frames(None, 60, 60, 200)
        with Image.open(self.assemble()) as picture:
            self.assertEqual(picture.info["loop"], 1)
            # The still picture for other programs, then the three distinct frames.
            self.assertEqual(picture.n_frames, 4)
            self.assertTrue(picture.info["default_image"])
            self.assertEqual(picture.convert("RGB").getpixel((220, 110)), (255, 0, 0))
            durations = []
            for index in range(1, picture.n_frames):
                picture.seek(index)
                durations.append(picture.info["duration"])
            self.assertEqual(durations, [50, 100, 50])
            self.assertEqual(picture.convert("RGB").getpixel((220, 110)), (255, 0, 0))

    def test_only_the_corners_are_transparent(self):
        self.add_frames(None, 120)
        with Image.open(self.assemble()) as picture:
            picture = picture.convert("RGBA")
        right, bottom = picture.width - 1, picture.height - 1
        for corner in ((0, 0), (right, 0), (0, bottom), (right, bottom)):
            with self.subTest(corner=corner):
                self.assertEqual(picture.getpixel(corner)[3], 0)
        for inside in ((150, 0), (0, 120), (60, 60)):
            with self.subTest(inside=inside):
                self.assertEqual(picture.getpixel(inside), (0x28, 0x28, 0x28, 255))

    def test_flat_colors_come_out_exact(self):
        colors = ["#1D2021", "#A1AAB1", "#8797A4", "#FE8019"]
        self.add_frames(None, 120)
        with Image.open(self.frames / "0001.png") as frame:
            frame = frame.convert("RGB")
        for index, color in enumerate(colors):
            frame.paste(color, (60 + 40 * index, 60, 90 + 40 * index, 80))
        # Small green text among many similar greens, which compete for the limited colors.
        for x in range(280):
            for y in range(60):
                frame.putpixel((x + 10, y + 170), (120 + x // 3, 130 + x // 3, y))
        frame.paste("#B8BB26", (20, 140, 26, 146))
        frame.save(self.frames / "0002.png")
        with Image.open(self.assemble()) as picture:
            picture = picture.convert("RGB")
        places = {color: (75 + 40 * index, 70) for index, color in enumerate(colors)}
        for color, place in {**places, "#B8BB26": (23, 143)}.items():
            with self.subTest(color=color):
                self.assertEqual("#%02X%02X%02X" % picture.getpixel(place), color)

    def test_a_folder_without_an_animation_is_refused(self):
        with self.assertRaises(SystemExit):
            self.assemble()
        self.add_frames(120, 120)
        with self.assertRaises(SystemExit):
            self.assemble()

    def test_both_scripts_use_the_same_frame_time(self):
        script = (ROOT / "scripts/keymap_animation.js").read_text(encoding="utf-8")
        (frame_ms,) = re.findall(r"^const FRAME_MS = (\d+);$", script, re.M)
        self.assertEqual(int(frame_ms), animation.FRAME_MS)


if __name__ == "__main__":
    unittest.main()
