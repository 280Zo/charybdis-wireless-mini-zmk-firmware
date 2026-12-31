"""Scroll key directions and trackball input processors."""

from pathlib import Path
import re
import unittest

CONFIG = Path(__file__).resolve().parents[2] / "config"


class PointingTests(unittest.TestCase):
    def test_nav_scroll_keys_go_left_down_up_right(self):
        keymaps = sorted((CONFIG / "keymaps").glob("*.keymap"))
        self.assertEqual(len(keymaps), 5)
        for keymap in keymaps:
            with self.subTest(keymap=keymap.stem):
                keys = re.findall(r"&msc (\w+)", keymap.read_text())
                # A positive scroll value is up, so MOVE_UP scrolls down.
                self.assertEqual(keys, ["MOVE_LEFT", "MOVE_UP", "MOVE_DOWN", "MOVE_RIGHT"])

    def test_every_trackball_mode_starts_with_the_sleep_filter(self):
        source = (CONFIG / "trackball/charybdis_pointer.dtsi").read_text()
        chains = re.findall(r"input-processors\s*=\s*<\s*&(\w+)", source)
        self.assertEqual(chains, ["zip_usb_awake"] * 3)


if __name__ == "__main__":
    unittest.main()
