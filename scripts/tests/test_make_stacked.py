import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from make_stacked import resolve


class ResolveTest(unittest.TestCase):
    def test_home_row_mods_read_the_same_on_every_letter(self):
        self.assertEqual(resolve({"t": "N", "h": "LALT"}, {}), "N Alt")
        self.assertEqual(resolve({"t": "S", "h": "Alt"}, {}), "S Alt")

    def test_other_holds_keep_their_label(self):
        self.assertEqual(resolve({"t": "R", "h": "Num"}, {}), "R Num")


if __name__ == "__main__":
    unittest.main()
