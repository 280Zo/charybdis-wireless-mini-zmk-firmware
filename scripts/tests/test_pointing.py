"""Scroll key directions and trackball input processors."""

from pathlib import Path
import re
import unittest

CONFIG = Path(__file__).resolve().parents[2] / "config"


class PointingTests(unittest.TestCase):
    def test_nav_scroll_keys_and_left_ctrl(self):
        keymaps = sorted((CONFIG / "keymaps").glob("*.keymap"))
        self.assertEqual(len(keymaps), 5)
        for keymap in keymaps:
            with self.subTest(keymap=keymap.stem):
                nav = re.search(r"\bNAV \{.*?bindings = <(.*?)>;", keymap.read_text(), re.S)[1]
                keys = [" ".join(key.split()) for key in re.split(r"\n|(?=&)", nav.strip()) if key.strip()]
                # A positive scroll value is up, so MOVE_UP scrolls down.
                self.assertEqual(
                    keys[1:6],
                    ["&msc MOVE_LEFT", "&msc MOVE_UP", "&none", "&msc MOVE_DOWN", "&msc MOVE_RIGHT"],
                )
                self.assertLess(keys.index("&kp LCTRL"), keys.index("&mkp MB5"))

    def test_every_trackball_mode_starts_with_the_sleep_filter(self):
        source = (CONFIG / "trackball/charybdis_pointer.dtsi").read_text()
        chains = re.findall(r"input-processors\s*=\s*<\s*&(\w+)", source)
        self.assertEqual(chains, ["zip_usb_awake"] * 3)


if __name__ == "__main__":
    unittest.main()
