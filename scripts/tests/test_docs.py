from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build_options import model

ROOT = Path(__file__).resolve().parents[2]
README = (ROOT / "README.md").read_text(encoding="utf-8")


class ReadmeFactTests(unittest.TestCase):
    def test_every_pinned_revision_is_named_and_linked(self):
        west = (ROOT / "config/west.yml").read_text(encoding="utf-8")
        revisions = re.findall(r"^\s+revision: ([0-9a-f]{40})$", west, re.M)
        self.assertEqual(len(revisions), 4)
        for revision in revisions:
            with self.subTest(revision=revision):
                self.assertIn(f"[`{revision[:7]}`](https://github.com/", README)
                self.assertIn(f"/commit/{revision})", README)

    def test_the_pinned_trackball_driver_is_named(self):
        self.assertIn("https://github.com/280Zo/zmk-pmw3610-driver)", README)

    def test_the_layer_table_matches_every_keymap(self):
        table = re.findall(r"^\| (\d) \| \*\*(\w+)\*\*", README, re.M)
        self.assertEqual([int(number) for number, _ in table], list(range(len(table))))
        keymaps = sorted((ROOT / "config/keymaps").glob("*.keymap"))
        self.assertTrue(keymaps)
        for path in keymaps:
            with self.subTest(keymap=path.name):
                text = path.read_text(encoding="utf-8")
                layers = re.findall(r"^\s+(\w+) \{\n\s+display-name = ", text, re.M)
                self.assertEqual([name for _, name in table], layers)

    def test_every_option_value_is_documented(self):
        values = (
            model.KINDS
            + model.DONGLE_BOARDS
            + model.SENSORS
            + model.LAYOUTS
            + model.OPERATOR_THEMES
            + model.RADII_THEMES
            + model.TEXTURES
            + model.FEATURES
        )
        for value in values:
            with self.subTest(value=value):
                self.assertIn(f"`{value}`", README)

    def test_the_sensor_wire_is_the_modules_and_not_an_option(self):
        local = (ROOT / "local-build/README.md").read_text(encoding="utf-8")
        for gone in ("sensor_scl", "sensor wire", "D15", "D21", "scl_d21"):
            with self.subTest(gone=gone):
                self.assertNotIn(gone, README)
                self.assertNotIn(gone, local)

    def test_the_example_entries_are_the_generated_ones(self):
        release = (ROOT / "release-build.yaml").read_text(encoding="utf-8")
        # The examples list two of the keymaps to stay short.
        release = re.sub(
            r"(    keymap:\n)(?:      - \w+\n)+", r"\1      - qwerty\n      - colemak_dh\n", release
        )
        examples = re.findall(r"^```yaml\n(.*?)^```$", README, re.M | re.S)
        self.assertEqual(len(examples), 3)
        for example in examples:
            with self.subTest(entry=example.splitlines()[0]):
                self.assertIn("\n" + example, release)

    def test_every_release_keymap_is_listed(self):
        listed = re.findall(r"^\| `(\w+)` \| ", README.split("| Keymap | Layout |")[1].split("\n\n")[0], re.M)
        released = model.load(ROOT / "release-options.json", model.available_keymaps(ROOT))
        for setup in released["setups"]:
            self.assertEqual(setup["keymaps"], listed)
        self.assertEqual(sorted(listed), sorted(model.available_keymaps(ROOT)))


class LinkTests(unittest.TestCase):
    def test_every_local_link_and_image_exists(self):
        for name in ("README.md", "local-build/README.md"):
            page = ROOT / name
            text = page.read_text(encoding="utf-8")
            targets = re.findall(r"\]\(([^)\s]+)\)", text)
            targets += re.findall(r'(?:src|srcset|href)="([^"]+)"', text)
            for target in targets:
                if target.startswith(("https://", "http://")):
                    continue
                with self.subTest(page=name, target=target):
                    path, _, anchor = target.partition("#")
                    linked = page.parent / path if path else page
                    self.assertTrue(linked.exists())
                    if anchor:
                        words = re.findall(
                            r"^#+ (.+)$", linked.read_text(encoding="utf-8"), re.M
                        )
                        anchors = [
                            re.sub(r"[^\w -]", "", word.lower()).replace(" ", "-")
                            for word in words
                        ]
                        self.assertIn(anchor, anchors)


if __name__ == "__main__":
    unittest.main()
