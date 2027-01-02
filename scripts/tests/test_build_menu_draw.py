import copy
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build_options import menu_draw, menu_state, model

REPO = Path(__file__).resolve().parents[2]
KEYMAPS = ["canary", "colemak_dh", "focal", "graphite", "qwerty"]
SGR = re.compile(r"\x1b\[([0-9;]*)m")
BLACK, TEXT, DIM = "#000000", "#dcd6ec", "#8d85ab"
TITLE, SOFT, HEAD, GREEN = "#ff2a6d", "#a79fc4", "#ffd319", "#4ade80"
BAR, FOCUS = "#241b3d", "#05d9e8"
SWATCHES = {
    "synthwave": ("#ff2a6d", "#05d9e8", "#ffd319", "#4ade80"),
    "sea_shells": ("#d15123", "#fdd39f", "#fca02f", "#50a3b5"),
}
FOOT = (
    " ↑↓ move  Space on/off {} Tab switch side S save B save and build Q quit"
)
SMALL = "The menu needs a window of at least 80 by 11."


def prospector(**changes):
    return {**model.default_options()["setups"][0], **changes}


def every_set():
    return {
        **model.default_options(),
        "settings_reset": True,
        "setups": [
            {"kind": "bt", "keymaps": ["qwerty", "canary"]},
            {"kind": "dongle", "keymaps": ["focal"]},
            prospector(layout="classic", theme=None),
            prospector(
                sensor="apds9960",
                theme="sea_shells",
                texture="fine_grid",
                keymaps=list(KEYMAPS),
            ),
            prospector(dongle_board="xiao_ble", layout="radii", theme="purple"),
            prospector(dongle_board="xiao_ble", sensor="apds9960"),
        ],
    }


def menu_for(options=None, keymaps=KEYMAPS):
    options = model.default_options() if options is None else options
    return menu_state.Menu(model.validate(options, keymaps), keymaps)


def press(menu, *keys):
    for key in keys:
        menu.press(key)
    return menu


def cells(line):
    """The line as (character, text color, background, other attributes)."""
    found, fore, back, others, at = [], None, None, frozenset(), 0
    for match in SGR.finditer(line):
        found += [(char, fore, back, others) for char in line[at : match.start()]]
        at = match.end()
        codes = [int(code or 0) for code in match[1].split(";")]
        while codes:
            code = codes.pop(0)
            if code == 0:
                fore, back, others = None, None, frozenset()
            elif code in (38, 48):
                if codes.pop(0) == 2:
                    color = "#%02x%02x%02x" % tuple(codes[:3])
                    del codes[:3]
                else:
                    color = codes.pop(0)
                fore, back = (color, back) if code == 38 else (fore, color)
            else:
                others |= {code}
    found += [(char, fore, back, others) for char in line[at:]]
    return found


def plain(line):
    text = SGR.sub("", line)
    assert "\x1b" not in text, repr(text)
    return text


def text(frame):
    return [plain(line).rstrip() for line in frame]


def both(left, right):
    """A row of the two sides as an 80-column window shows it."""
    return ("  " + left).ljust(38) + right


def top(status, width=80):
    return "  Charybdis firmware" + status.rjust(width - 4 - len("Charybdis firmware"))


FIRST = [
    "",
    top("3 images to build"),
    "",
    both("What to build", "Keymaps"),
    both("[x] Prospector, nice!nano", "[x] colemak_dh"),
    both("[ ] Prospector, nice!nano + sensor", "[ ] qwerty"),
    both("[ ] Prospector, XIAO", "[ ] canary"),
    both("[ ] Prospector, XIAO + sensor", "[ ] focal"),
    both("[ ] Standard dongle", "[ ] graphite"),
    "  [ ] Bluetooth, no dongle",
    both("[ ] Settings reset", "Screen"),
    both("", "Layout           < Operator >"),
    both("", "Theme            < Synthwave >"),
    both("", "Texture          < None >"),
    "",
    both("", "Extras"),
    both("", "[x] Diagnostics page"),
    both("", "[x] Keyboard Knight"),
    both("", "[x] Hidden extra"),
    "",
    "",
    "",
    FOOT.format("→ options"),
    "",
]


class FirstScreenTests(unittest.TestCase):
    def test_default_options_draw_the_approved_screen_in_80_by_24(self):
        frame = menu_draw.frame(menu_for(), 80, 24, "24bit", SWATCHES)
        self.assertEqual(text(frame), FIRST)

    def test_every_line_is_exactly_as_wide_as_the_window(self):
        for colors in ("24bit", "256", None):
            frame = menu_draw.frame(menu_for(), 80, 24, colors, SWATCHES)
            self.assertEqual(len(frame), 24)
            self.assertEqual({len(plain(line)) for line in frame}, {80}, colors)

    def test_drawing_changes_nothing_and_gives_the_same_frame_again(self):
        menu = press(menu_for(every_set()), "down", "tab", "down")
        before = copy.deepcopy(vars(menu))
        first = menu_draw.frame(menu, 80, 24, "24bit", SWATCHES)
        self.assertEqual(menu_draw.frame(menu, 80, 24, "24bit", SWATCHES), first)
        self.assertEqual(
            {k: v for k, v in vars(menu).items() if k != "sets"},
            {k: v for k, v in before.items() if k != "sets"},
        )
        self.assertEqual(
            [vars(one) for one in menu.sets], [vars(one) for one in before["sets"]]
        )

    def test_status_says_unsaved_and_counts_one_image_as_one(self):
        menu = press(menu_for(), "up", "space")
        frame = text(menu_draw.frame(menu, 80, 24, None))
        self.assertEqual(frame[1], top("Unsaved changes, 4 images to build"))
        press(menu, "down", "space")
        frame = text(menu_draw.frame(menu, 80, 24, None))
        self.assertEqual(frame[1], top("Unsaved changes, 1 image to build"))

    def test_the_key_line_follows_the_side_in_use(self):
        menu = press(menu_for(), "tab")
        self.assertEqual(
            text(menu_draw.frame(menu, 80, 24, None))[22], FOOT.format("←→ change")
        )

    def test_settings_reset_says_it_has_no_options(self):
        menu = press(menu_for(), "up")
        frame = text(menu_draw.frame(menu, 80, 24, "24bit"))
        self.assertEqual(frame[3], both("What to build", "Settings reset"))
        self.assertEqual(
            frame[4],
            both("[x] Prospector, nice!nano", "Clears saved Bluetooth pairings."),
        )
        self.assertEqual(
            frame[5], both("[ ] Prospector, nice!nano + sensor", "No options.")
        )
        self.assertEqual(frame[6], "  [ ] Prospector, XIAO")

    def test_a_sensor_set_has_the_options_of_the_others_and_no_wire_to_choose(self):
        for downs in (1, 3):
            menu = press(menu_for(), *["down"] * downs)
            frame = text(menu_draw.frame(menu, 80, 24, None))
            self.assertEqual(
                [line[38:] for line in frame], [line[38:] for line in FIRST], downs
            )
            self.assertNotIn("wire", "\n".join(frame).lower())


class ColorTests(unittest.TestCase):
    def frame(self, menu, colors="24bit"):
        return [cells(line) for line in menu_draw.frame(menu, 80, 24, colors, SWATCHES)]

    def colors_of(self, row, start, length):
        return {(fore, back) for _, fore, back, _ in row[start : start + length]}

    def test_the_whole_window_is_painted(self):
        for menu in (menu_for(), press(menu_for(every_set()), "down", "tab")):
            for row in self.frame(menu):
                self.assertNotIn(None, {back for _, _, back, _ in row})

    def test_title_status_headings_message_and_keys_have_the_approved_colors(self):
        menu = press(menu_for(), "space")
        frame = self.frame(menu)
        self.assertEqual(self.colors_of(frame[1], 2, 18), {(TITLE, BLACK)})
        self.assertEqual({bold for *_, bold in frame[1][2:20]}, {frozenset({1})})
        self.assertEqual(self.colors_of(frame[1], 61, 17), {(SOFT, BLACK)})
        self.assertEqual(self.colors_of(frame[3], 2, 13), {(HEAD, BLACK)})
        self.assertEqual(self.colors_of(frame[3], 38, 7), {(HEAD, BLACK)})
        self.assertEqual(self.colors_of(frame[10], 38, 6), {(HEAD, BLACK)})
        self.assertEqual(self.colors_of(frame[21], 2, 20), {(GREEN, BLACK)})
        self.assertEqual(self.colors_of(frame[22], 1, 2), {(HEAD, BLACK)})
        self.assertEqual(self.colors_of(frame[22], 4, 4), {(SOFT, BLACK)})
        self.assertEqual(self.colors_of(frame[22], 10, 5), {(HEAD, BLACK)})
        self.assertEqual(self.colors_of(frame[22], 16, 6), {(SOFT, BLACK)})

    def test_the_highlighted_set_is_a_bright_bar_while_the_left_side_is_in_use(self):
        frame = self.frame(menu_for())
        self.assertEqual(self.colors_of(frame[4], 1, 36), {(BLACK, FOCUS)})
        self.assertEqual(self.colors_of(frame[4], 0, 1), {(TEXT, BLACK)})
        self.assertEqual(frame[4][37][2], BLACK)
        self.assertEqual(self.colors_of(frame[4], 38, 4), {(GREEN, BLACK)})
        self.assertEqual(self.colors_of(frame[4], 42, 10), {(TEXT, BLACK)})

    def test_sets_that_are_off_are_dimmed_ticks_included(self):
        frame = self.frame(menu_for())
        self.assertEqual(self.colors_of(frame[5], 2, 34), {(DIM, BLACK)})
        menu = press(menu_for(), "down")
        frame = self.frame(menu)
        self.assertEqual(self.colors_of(frame[4], 2, 4), {(GREEN, BLACK)})
        self.assertEqual(self.colors_of(frame[4], 6, 21), {(TEXT, BLACK)})
        for line in (4, 5, 11, 12, 13, 16):
            used = [cell for cell in frame[line][38:68] if cell[0] != " "]
            self.assertEqual({fore for _, fore, _, _ in used}, {DIM}, line)

    def test_the_highlighted_option_takes_the_bar_and_the_set_keeps_a_quiet_one(self):
        menu = press(menu_for(), "tab", "down")
        frame = self.frame(menu)
        self.assertEqual(self.colors_of(frame[4], 1, 36), {(GREEN, BAR), (TEXT, BAR)})
        self.assertEqual(self.colors_of(frame[4], 37, 42), {(GREEN, BLACK), (TEXT, BLACK)})
        self.assertEqual(self.colors_of(frame[5], 37, 42), {(BLACK, FOCUS)})
        self.assertEqual(frame[5][79][2], BLACK)
        self.assertEqual(frame[5][36][2], BLACK)

    def test_no_option_is_highlighted_while_the_left_side_is_in_use(self):
        # Up to where a theme's own colors begin, one of which is the bar's.
        for row in self.frame(press(menu_for(), "tab", "down", "esc")):
            self.assertNotIn(FOCUS, {back for _, _, back, _ in row[37:70]})

    def test_the_theme_row_shows_the_colors_it_was_given(self):
        frame = self.frame(menu_for())
        row = frame[12]
        self.assertEqual("".join(cell[0] for cell in row[38:80]).rstrip(), FIRST[12][38:])
        self.assertEqual([cell[2] for cell in row[68:70]], [BLACK, BLACK])
        self.assertEqual(
            [cell[2] for cell in row[70:78]],
            [color for color in SWATCHES["synthwave"] for _ in range(2)],
        )
        self.assertEqual(row[78][2], BLACK)

    def test_the_colors_stay_visible_under_the_bar_and_on_a_dimmed_set(self):
        menu = press(menu_for(), "tab", *["down"] * 6)
        row = self.frame(menu)[12]
        self.assertEqual(self.colors_of(row, 37, 33), {(BLACK, FOCUS)})
        self.assertEqual(
            [cell[2] for cell in row[70:78]],
            [color for color in SWATCHES["synthwave"] for _ in range(2)],
        )
        row = self.frame(press(menu_for(), "down"))[12]
        self.assertEqual([cell[2] for cell in row[70:78:2]], list(SWATCHES["synthwave"]))

    def test_the_longest_theme_name_and_its_colors_fit(self):
        menu = press(menu_for(every_set()), "down")
        row = self.frame(menu)[12]
        self.assertEqual(
            "".join(cell[0] for cell in row).rstrip(),
            both("", "Theme            < Sea Shells >"),
        )
        self.assertEqual([cell[2] for cell in row[71:79:2]], list(SWATCHES["sea_shells"]))
        self.assertEqual(row[79][2], BLACK)

    def test_a_theme_without_known_colors_shows_its_name_only(self):
        frames = [
            menu_draw.frame(menu_for(), 80, 24, "24bit"),
            menu_draw.frame(menu_for(), 80, 24, "24bit", {"ember": ("#ff9f43",) * 4}),
        ]
        for frame in frames:
            self.assertEqual(text(frame), FIRST)
            self.assertEqual({cell[2] for cell in cells(frame[12])}, {BLACK})

    def test_256_colors_are_the_nearest_ones(self):
        levels = (0, 95, 135, 175, 215, 255)
        table = {
            16 + 36 * r + 6 * g + b: (levels[r], levels[g], levels[b])
            for r in range(6)
            for g in range(6)
            for b in range(6)
        }
        table.update({232 + step: (8 + 10 * step,) * 3 for step in range(24)})

        def nearest(color):
            wanted = [int(color[i : i + 2], 16) for i in (1, 3, 5)]
            return min(
                table,
                key=lambda index: sum((a - b) ** 2 for a, b in zip(table[index], wanted)),
            )

        menu = press(menu_for(), "tab", *["down"] * 6)
        exact = self.frame(menu)
        coarse = self.frame(menu, "256")
        for line, (fine, rough) in enumerate(zip(exact, coarse)):
            self.assertEqual(len(fine), len(rough))
            for a, b in zip(fine, rough):
                self.assertEqual((a[0], a[3]), (b[0], b[3]))
                self.assertEqual((nearest(a[1]), nearest(a[2])), (b[1], b[2]), line)
        self.assertEqual(nearest(BLACK), 16)
        self.assertEqual(nearest(HEAD), 220)

    def test_without_color_there_is_no_color_and_the_rows_still_stand_out(self):
        menu = press(menu_for(), "tab", "down")
        with_color = self.frame(menu)
        frame = self.frame(menu, None)
        for colored, row in zip(with_color, frame):
            self.assertEqual([c[0] for c in row], [c[0] for c in colored])
            self.assertEqual({(fore, back) for _, fore, back, _ in row}, {(None, None)})
        reverse, bold, faint = frozenset({7}), frozenset({1}), frozenset({2})
        self.assertEqual({cell[3] for cell in frame[5][37:79]}, {reverse})
        self.assertEqual({cell[3] for cell in frame[5][:37]}, {faint, frozenset()})
        self.assertEqual({cell[3] for cell in frame[4][1:37]}, {bold})
        self.assertEqual({cell[3] for cell in frame[1][2:20]}, {bold})
        self.assertEqual({cell[3] for cell in frame[6][2:22]}, {faint})
        self.assertEqual({cell[3] for cell in frame[22][1:3]}, {bold})
        self.assertEqual({cell[3] for cell in frame[22][4:8]}, {frozenset()})
        frame = self.frame(menu_for(), None)
        self.assertEqual({cell[3] for cell in frame[4][1:37]}, {reverse})
        self.assertEqual({cell[3] for cell in frame[4][37:]}, {frozenset()})

    def test_which_colors_to_use_comes_from_the_environment(self):
        for environment, expected in (
            ({"COLORTERM": "truecolor"}, "24bit"),
            ({"COLORTERM": "24bit", "TERM": "xterm"}, "24bit"),
            ({"TERM": "xterm-256color"}, "256"),
            ({"COLORTERM": "yes"}, "256"),
            ({}, "256"),
            ({"NO_COLOR": "1", "COLORTERM": "truecolor"}, None),
            ({"NO_COLOR": ""}, None),
        ):
            self.assertEqual(menu_draw.colors(environment), expected, environment)


class MessageTests(unittest.TestCase):
    LONG = (
        "build-options.json was saved, but build.yaml was not (Input/output error);"
        " run python3 scripts/configure-build.py --from-file to write it"
    )

    def test_a_message_is_on_the_line_above_the_keys(self):
        menu = press(menu_for(), "space")
        frame = text(menu_draw.frame(menu, 80, 24, None))
        self.assertEqual(
            frame[21], "  Keep at least one set, or there is nothing to build."
        )
        self.assertEqual(frame[:21] + frame[22:], FIRST[:21] + FIRST[22:])

    def test_a_long_message_takes_the_empty_line_above_and_moves_nothing(self):
        menu = menu_for()
        menu.say(self.LONG)
        frame = text(menu_draw.frame(menu, 80, 24, None))
        self.assertEqual(" ".join(line.strip() for line in frame[20:22]), self.LONG)
        self.assertEqual(frame[:20] + frame[22:], FIRST[:20] + FIRST[22:])
        self.assertLessEqual(max(map(len, frame[20:22])), 78)

    def test_a_message_too_long_for_two_lines_ends_in_a_mark(self):
        menu = menu_for()
        menu.say("word " * 60)
        frame = text(menu_draw.frame(menu, 80, 24, None))
        self.assertTrue(frame[20].startswith("  word word"))
        self.assertTrue(frame[21].endswith("word…"), frame[21])
        self.assertEqual(frame[:20] + frame[22:], FIRST[:20] + FIRST[22:])

    def test_a_message_never_draws_what_a_file_put_in_it(self):
        menu = menu_for()
        menu.say("bad\x1b[2Jname\nsecond\tline")
        frame = menu_draw.frame(menu, 80, 24, "24bit")
        self.assertEqual(text(frame)[21], "  bad?[2Jname?second?line")


class FitTests(unittest.TestCase):
    """Nothing is cut off or left out, whatever is highlighted."""

    def screens(self, options=None, keymaps=KEYMAPS):
        """Every place the cursor can be, as (menu, where)."""
        for left in range(7):
            menu = press(menu_for(options, keymaps), *["down"] * left)
            yield copy.deepcopy(menu), (left, None)
            if not menu.rows():
                continue
            press(menu, "tab")
            for right in range(len(menu.rows())):
                yield copy.deepcopy(menu), (left, right)
                press(menu, "down")

    def shown_rows(self, menu):
        rows = []
        for row in menu.rows():
            mark = "< " + row.value + " >" if row.box is None else None
            rows.append((row.label, mark))
        return rows

    def assertShows(self, frame, menu, complete=True):
        lines = text(frame)
        joined = "\n".join(lines)
        for one in menu.sets:
            self.assertIn(("[x] " if one.on else "[ ] ") + one.name, joined)
        for line in lines:
            self.assertNotIn("…", line)
        if complete:
            self.assertNotIn("more", joined)
            for label, mark in self.shown_rows(menu):
                found = [line for line in lines if label in line[38:]]
                self.assertTrue(found, label)
                if mark:
                    self.assertIn(mark, found[0])

    def test_everything_fits_80_by_24_wherever_the_cursor_is(self):
        count = 0
        for options in (None, every_set()):
            for menu, where in self.screens(options):
                for colors in ("24bit", None):
                    frame = menu_draw.frame(menu, 80, 24, colors, SWATCHES)
                    self.assertEqual(len(frame), 24, where)
                    self.assertEqual({len(plain(line)) for line in frame}, {80}, where)
                    self.assertShows(frame, menu)
                    self.assertEqual(text(frame)[22][:9], " ↑↓ move ", where)
                count += 1
        self.assertGreater(count, 100)

    def test_the_sides_stay_where_they_are_from_set_to_set(self):
        for menu, where in self.screens(every_set()):
            frame = text(menu_draw.frame(menu, 80, 24, None))
            self.assertEqual(frame[1][:20], "  Charybdis firmware", where)
            self.assertEqual(frame[3][:15], "  What to build", where)
            self.assertEqual(frame[22][:9], " ↑↓ move ", where)
            self.assertEqual((frame[0], frame[2], frame[20], frame[23]), ("",) * 4)

    def test_a_wider_and_taller_window_shows_the_approved_82_columns(self):
        for columns, lines in ((82, 24), (120, 40), (200, 60)):
            for menu, where in self.screens(every_set()):
                frame = menu_draw.frame(menu, columns, lines, "24bit", SWATCHES)
                self.assertEqual(len(frame), lines)
                self.assertEqual({len(plain(line)) for line in frame}, {columns})
                self.assertShows(frame, menu)
                for row in frame:
                    self.assertNotIn(None, {back for _, _, back, _ in cells(row)})
                shown = text(frame)
                self.assertEqual(shown[3][:17], "  What to build  ", where)
                self.assertEqual(shown[3][40:42].strip() != "", True, where)
                self.assertLessEqual(max(map(len, shown)), 81)
                self.assertEqual(shown[24:], [""] * (lines - 24))
        frame = menu_draw.frame(menu_for(), 82, 24, "24bit", SWATCHES)
        self.assertEqual(text(frame)[1], top("3 images to build", 82))
        self.assertEqual(text(frame)[4][:42], "  [x] Prospector, nice!nano".ljust(40) + "[x")
        self.assertEqual(text(frame)[22], " " + FOOT.format("→ options"))
        bar = [cell[2] for cell in cells(frame[4])]
        self.assertEqual(bar[:40], [BLACK] + [FOCUS] * 38 + [BLACK])

    def test_81_columns_draw_as_80(self):
        frame = menu_draw.frame(menu_for(), 81, 24, None)
        self.assertEqual(text(frame), FIRST)
        self.assertEqual({len(plain(line)) for line in frame}, {81})

    def test_a_shorter_window_gives_up_its_empty_lines_first(self):
        menu = menu_for()
        expected = {
            23: FIRST[:23],
            22: FIRST[1:23],
            21: FIRST[1:20] + FIRST[21:23],
            20: [FIRST[1]] + FIRST[3:20] + FIRST[21:23],
        }
        for lines, shown in expected.items():
            frame = menu_draw.frame(menu, 80, lines, None)
            self.assertEqual(text(frame), shown, lines)
            self.assertEqual({len(plain(line)) for line in frame}, {80})

    def test_a_short_window_scrolls_the_right_side_with_the_cursor(self):
        for lines in range(11, 20):
            for menu, (left, right) in self.screens(every_set()):
                frame = menu_draw.frame(menu, 80, lines, "24bit", SWATCHES)
                where = (lines, left, right)
                self.assertEqual(len(frame), lines, where)
                self.assertEqual({len(plain(line)) for line in frame}, {80}, where)
                self.assertShows(frame, menu, complete=False)
                shown = text(frame)
                self.assertEqual(shown[0][:20], "  Charybdis firmware", where)
                self.assertEqual(shown[-1][:9], " ↑↓ move ", where)
                self.assertEqual(shown[1][:15], "  What to build", where)
                if right is None:
                    continue
                label = menu.rows()[right].label
                bars = [
                    plain(line)[38:]
                    for line in frame
                    if FOCUS in {cell[2] for cell in cells(line)[37:68]}
                ]
                self.assertEqual(len(bars), 1, where)
                self.assertIn(label, bars[0], where)

    def test_the_scrolled_side_says_where_there_is_more(self):
        menu = press(menu_for(), "down", "tab")
        frame = text(menu_draw.frame(menu, 80, 14, None))
        right = [line[38:] for line in frame[1:12]]
        self.assertEqual(right[:3], ["Keymaps", "[x] colemak_dh", "[ ] qwerty"])
        self.assertEqual(right[-1], "↓ more")
        self.assertNotIn("↑ more", right)
        press(menu, *["down"] * 8)
        frame = text(menu_draw.frame(menu, 80, 14, None))
        right = [line[38:] for line in frame[1:12]]
        self.assertEqual((right[0], right[-1]), ("↑ more", "↓ more"))
        self.assertIn("Texture          < None >", right)
        press(menu, "up", "up")
        up = text(menu_draw.frame(menu, 80, 14, None))
        self.assertIn("Layout           < Operator >", [line[38:] for line in up])
        press(menu, *["down"] * 4)
        frame = text(menu_draw.frame(menu, 80, 14, None))
        right = [line[38:] for line in frame[1:12]]
        self.assertEqual((right[0], right[-1]), ("↑ more", "[x] Hidden extra"))
        dimmed = cells(menu_draw.frame(menu, 80, 14, "24bit")[1])[38:44]
        self.assertEqual({(char_fore) for _, char_fore, _, _ in dimmed}, {DIM})

    def test_more_keymaps_than_fit_scroll_the_right_side_in_80_by_24(self):
        keymaps = [f"keymap_{number:02}" for number in range(14)]
        options = {
            **model.default_options(),
            "setups": [prospector(keymaps=keymaps[:3])],
        }
        count = 0
        for menu, (left, right) in self.screens(options, keymaps):
            frame = menu_draw.frame(menu, 80, 24, "24bit", SWATCHES)
            self.assertEqual({len(plain(line)) for line in frame}, {80})
            self.assertShows(frame, menu, complete=False)
            shown = text(frame)
            self.assertEqual(shown[0][:20], "  Charybdis firmware")
            self.assertEqual(shown[23][:9], " ↑↓ move ")
            if right is not None:
                self.assertIn(menu.rows()[right].label, "\n".join(shown))
            count += 1
        self.assertGreater(count, 100)

    def test_a_very_long_keymap_name_is_cut_with_a_mark(self):
        name = "k" * 70
        options = {**model.default_options(), "setups": [prospector(keymaps=[name])]}
        frame = menu_draw.frame(menu_for(options, [name]), 80, 24, None)
        self.assertEqual({len(plain(line)) for line in frame}, {80})
        self.assertEqual(text(frame)[4][38:], "[x] " + "k" * 36 + "…")

    def test_a_window_too_small_asks_for_a_larger_one(self):
        menu = press(menu_for(), "space")
        for columns, lines in ((79, 24), (80, 10), (40, 12), (200, 5), (20, 3), (5, 2)):
            for colors in ("24bit", None):
                frame = menu_draw.frame(menu, columns, lines, colors, SWATCHES)
                where = (columns, lines)
                self.assertEqual(len(frame), lines, where)
                self.assertEqual({len(plain(line)) for line in frame}, {columns}, where)
                said = " ".join(" ".join(text(frame)).split())
                self.assertTrue(SMALL.startswith(said[: len(SMALL)]), where)
                self.assertNotIn("What to build", said)
                self.assertFalse(menu_draw.fits(columns, lines))
        frame = text(menu_draw.frame(menu, 60, 12, None))
        self.assertEqual(
            frame[:3],
            [
                SMALL,
                "This one is 60 by 12. Make it larger, or press Ctrl-C to",
                "stop.",
            ],
        )
        self.assertEqual(text(menu_draw.frame(menu, 1, 1, None)), ["T"])
        self.assertEqual(menu_draw.frame(menu, 0, 0, None), [])

    def test_fits_is_the_same_rule_the_frame_uses(self):
        for columns, lines in ((80, 11), (80, 24), (300, 80)):
            self.assertTrue(menu_draw.fits(columns, lines))
            frame = text(menu_draw.frame(menu_for(), columns, lines, None))
            self.assertIn("What to build", "\n".join(frame))


class SwatchTests(unittest.TestCase):
    HEADER = """\
#define OPERATOR_THEME_REGISTRY_ENTRIES \\
    { .id = "ember", .palette = { \\
        .name = "Ember", \\
        .caps = 0xF5C35B, \\
        .wpm_text = 0xff9f43, \\
        .mod_row_active = 0xf4bd82, \\
        .battery_fill = 0xa3c77a, \\
    } }, \\
    { .id = "half", .palette = { \\
        .caps = 0xf5c35b, \\
        .wpm_text = 0xff9f43, \\
    } }, \\
    { .id = "odd", .palette = { \\
        .caps = 0xf5c35, \\
        .wpm_text = red, \\
        .mod_row_active = 0xf4bd82, \\
        .battery_fill = 0xa3c77a00, \\
    } }, \\
"""

    def test_colors_are_read_from_the_generated_theme_list(self):
        self.assertEqual(
            menu_draw.swatches(self.HEADER),
            {"ember": ("#ff9f43", "#f4bd82", "#f5c35b", "#a3c77a")},
        )

    def test_text_that_is_not_a_theme_list_gives_no_colors(self):
        for junk in ("", "not a header", '{ .id = "x" }', "\x00\x1b[31m", "{" * 5000):
            self.assertEqual(menu_draw.swatches(junk), {})

    def test_the_repository_theme_list_has_colors_for_every_operator_theme(self):
        header = REPO / "config/dongle_prospector_operator_themes"
        found = menu_draw.swatches(
            (header / "operator_themes.generated.h").read_text(encoding="utf-8")
        )
        self.assertEqual(sorted(found), sorted(["default", *model.OPERATOR_THEMES]))
        for colors in found.values():
            self.assertEqual(len(colors), 4)
            for color in colors:
                self.assertRegex(color, r"^#[0-9a-f]{6}$")


if __name__ == "__main__":
    unittest.main()
