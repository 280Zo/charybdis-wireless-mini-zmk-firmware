from pathlib import Path
import re
import string
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import keymap_converter as converter
from layouts import LAYOUT_MAPS

KEYMAPS = Path(__file__).resolve().parents[2] / "config/keymaps"
PUNCTUATION = {
    "&mm_cm_sc": ",",
    "&mm_pr_col": ".",
    "&mm_qm_ex": "/",
    "&mm_bs_del": "BSPC",
    "SQT": "'",
    "APOS": "'",
    "MINUS": "-",
    "SEMICOLON": ";",
    "BACKSPACE": "BSPC",
}
# The ten main keys of each row, then the left thumb key, as their creators publish them.
# The last three of the bottom row are this keymap's own where a layout has no letter there.
PUBLISHED = {
    "qwerty": ("qwertyuiop", "asdfghjkl;", "zxcvbnm,./", "BSPC"),
    "colemak_dh": ("qwfpbjluy'", "arstgmneio", "zxcdvkh,./", "BSPC"),
    "rsthd": ("jcyfkzl,uq", "rsthdmnaio", "/vgpbxw.'-", "e"),
    "hands_down": ("vwgmjq./z'", "snthk,aeic", "fpdlx-uoyb", "r"),
    "graphite": ("bldwz'fouj", "nrtsgyhaei", "qxmcvkp,./", "BSPC"),
    "gallium_colstag": ("bldcvjyou,", "nrtsgphaei", "xqmwzkf'/.", "BSPC"),
    "canary_ortho": ("wlypbzfou'", "crstgmneia", "qjvdkxh/,.", "BSPC"),
    "sturdy": ("vmlcpxfouj", "strdy.naei", "zkqgwbh'/,", "BSPC"),
}


def base_rows(text):
    block = converter.BASE_PATTERN.search(text).group(2)
    rows = [re.findall(r"&\w+(?: +[A-Z0-9]\w*)*", line) for line in block.splitlines()]
    return [[binding.split()[-1] for binding in row] for row in rows if row]


def shown(name):
    return PUNCTUATION.get(name, name.lower())


class LayoutTests(unittest.TestCase):
    def read(self, name):
        return (KEYMAPS / f"{name}.keymap").read_text(encoding="utf-8")

    def test_every_keymap_has_its_published_layout(self):
        self.assertEqual({path.stem for path in KEYMAPS.glob("*.keymap")}, set(PUBLISHED))
        for name, (*rows, thumb) in PUBLISHED.items():
            with self.subTest(keymap=name):
                *main, thumbs = base_rows(self.read(name))
                self.assertEqual([len(row) for row in main], [12, 12, 12])
                self.assertEqual(["".join(map(shown, row[1:11])) for row in main], rows)
                self.assertEqual(shown(thumbs[2]), thumb)

    def test_every_keymap_types_each_letter_once_and_can_delete(self):
        for name in PUBLISHED:
            with self.subTest(keymap=name):
                keys = [key for row in base_rows(self.read(name)) for key in row]
                letters = sorted(key for key in keys if len(key) == 1)
                self.assertEqual(letters, list(string.ascii_uppercase))
                self.assertEqual(len({"BACKSPACE", "&mm_bs_del"} & set(keys)), 1)

    def test_every_keymap_is_the_converted_qwerty_keymap(self):
        _, aliases = converter.build_layout_metadata()
        maps = converter.build_canonical_maps(aliases)
        for source in PUBLISHED:
            for target in PUBLISHED:
                with self.subTest(source=source, target=target):
                    path = converter.find_conversion_path(source, target, maps)
                    self.assertEqual(
                        converter.apply_conversion_path(self.read(source), path), self.read(target)
                    )

    def test_no_two_keys_become_the_same(self):
        for pair, mapping in LAYOUT_MAPS.items():
            with self.subTest(map=pair):
                self.assertEqual(len(set(mapping.values())), len(mapping))

    def test_a_home_row_mod_cannot_become_punctuation(self):
        keymap = "BASE {\nbindings = <\n&ht_left LCTRL F &kp G\n>;\n"
        with self.assertRaises(ValueError):
            converter.convert_keymap_contents(keymap, {"F": "&mm_cm_sc"})


if __name__ == "__main__":
    unittest.main()
