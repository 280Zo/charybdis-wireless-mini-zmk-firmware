from pathlib import Path
import re
import unittest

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


if __name__ == "__main__":
    unittest.main()
