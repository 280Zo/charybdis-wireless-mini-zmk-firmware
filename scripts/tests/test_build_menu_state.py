import copy
import itertools
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build_options import menu_state, model

KEYMAPS = ["canary", "colemak_dh", "focal", "graphite", "qwerty"]
NAMES = [
    "Prospector, nice!nano",
    "Prospector, nice!nano + sensor",
    "Prospector, XIAO",
    "Prospector, XIAO + sensor",
    "Standard dongle",
    "Bluetooth, no dongle",
    "Settings reset",
]
ONE_KEYMAP = "Keep at least one keymap."
ONE_SET = "Keep at least one set, or there is nothing to build."
LEAVE = "Leave without saving your changes? [y/N]"
THEMES = {"operator": model.OPERATOR_THEMES, "radii": model.RADII_THEMES}


def prospector(**changes):
    return {**model.default_options()["setups"][0], **changes}


def options_with(*setups, settings_reset=False):
    return {
        **model.default_options(),
        "settings_reset": settings_reset,
        "setups": list(setups),
    }


def every_set():
    return options_with(
        {"kind": "bt", "keymaps": ["qwerty", "canary"]},
        {"kind": "dongle", "keymaps": ["focal"]},
        prospector(layout="classic", theme=None),
        prospector(
            sensor="apds9960",
            sensor_scl="d21",
            theme="sea_shells",
            texture="fine_grid",
            keymaps=list(reversed(KEYMAPS)),
        ),
        prospector(dongle_board="xiao_ble", layout="radii", theme="purple"),
        prospector(dongle_board="xiao_ble", sensor="apds9960", features=[]),
        settings_reset=True,
    )


def menu_for(options=None, keymaps=KEYMAPS):
    options = model.default_options() if options is None else options
    return menu_state.Menu(model.validate(options, keymaps), keymaps)


def press(menu, *keys):
    """Press the keys; the last answer is what the caller looks at."""
    answer = None
    for key in keys:
        answer = menu.press(key)
    return answer


def labels(menu):
    return [row.label for row in menu.rows()]


def shown(menu):
    """The right side as text, one row each: its tick or its value."""
    return {
        row.label: row.value if row.box is None else row.box for row in menu.rows()
    }


class StartTests(unittest.TestCase):
    def test_the_seven_sets_are_always_listed_in_the_same_order(self):
        for options in (model.default_options(), every_set()):
            menu = menu_for(options)
            self.assertEqual([one.name for one in menu.sets], NAMES)

    def test_default_options_open_as_the_approved_first_screen(self):
        menu = menu_for()
        self.assertEqual([one.on for one in menu.sets], [True] + [False] * 6)
        self.assertEqual((menu.pane, menu.left, menu.right), (0, 0, 0))
        self.assertEqual((menu.message, menu.dirty), ("", False))
        self.assertEqual(menu.images(), 3)
        self.assertEqual(
            shown(menu),
            {
                "colemak_dh": True,
                "qwerty": False,
                "canary": False,
                "focal": False,
                "graphite": False,
                "Layout": "Operator",
                "Theme": "Synthwave",
                "Texture": "None",
                "Diagnostics page": True,
                "Keyboard Knight": True,
                "Hidden extra": True,
            },
        )
        heads = [(row.head, row.label) for row in menu.rows() if row.head]
        self.assertEqual(
            heads,
            [
                ("Keymaps", "colemak_dh"),
                ("Screen", "Layout"),
                ("Extras", "Diagnostics page"),
            ],
        )

    def test_a_set_that_is_off_starts_from_the_same_choices(self):
        menu = menu_for()
        for index in (1, 2, 3):
            press(menu, "down")
            expected = {"colemak_dh": True, "Layout": "Operator", "Theme": "Synthwave"}
            self.assertEqual({k: shown(menu)[k] for k in expected}, expected)
        press(menu, "up", "up")
        self.assertEqual(shown(menu)["Sensor wire"], "D15 (default)")
        for index in (4, 5):
            menu.left = index
            self.assertEqual(labels(menu), menu.keymaps)
            self.assertEqual(shown(menu)["colemak_dh"], True)

    def test_keymaps_list_the_two_usual_ones_first(self):
        self.assertEqual(
            menu_for().keymaps, ["colemak_dh", "qwerty", "canary", "focal", "graphite"]
        )
        menu = menu_for(
            options_with({"kind": "bt", "keymaps": ["zeta"]}), ["zeta", "alpha"]
        )
        self.assertEqual(menu.keymaps, ["alpha", "zeta"])
        menu.left = 4
        self.assertEqual(shown(menu), {"alpha": True, "zeta": False})

    def test_saved_options_show_on_the_sets_they_belong_to(self):
        menu = menu_for(every_set())
        self.assertEqual([one.on for one in menu.sets], [True] * 7)
        self.assertEqual(shown(menu)["Layout"], "Classic")
        self.assertNotIn("Theme", shown(menu))
        press(menu, "down")
        expected = {
            "Theme": "Sea Shells",
            "Texture": "Fine grid",
            "Sensor wire": "D21",
            "canary": True,
        }
        self.assertEqual({k: shown(menu)[k] for k in expected}, expected)
        press(menu, "down")
        self.assertEqual((shown(menu)["Layout"], shown(menu)["Theme"]), ("Radii", "Purple"))
        press(menu, "down")
        self.assertEqual(
            [shown(menu)[k] for k in ("Diagnostics page", "Keyboard Knight")],
            [False, False],
        )
        self.assertNotIn("Sensor wire", shown(menu))
        press(menu, "down")
        self.assertEqual(shown(menu)["focal"], True)
        press(menu, "down")
        self.assertEqual((shown(menu)["qwerty"], shown(menu)["canary"]), (True, True))
        press(menu, "down")
        self.assertEqual(menu.rows(), [])

    def test_the_theme_row_names_the_theme_whose_colors_to_show(self):
        menu = menu_for()
        swatches = {row.label: row.swatch for row in menu.rows()}
        self.assertEqual(swatches.pop("Theme"), "synthwave")
        self.assertEqual(set(swatches.values()), {None})


class UntouchedTests(unittest.TestCase):
    def test_options_come_back_exactly_as_they_were_loaded(self):
        full = every_set()
        for order in itertools.permutations(range(6)):
            options = {**full, "setups": [full["setups"][i] for i in order]}
            loaded = model.validate(options, KEYMAPS)
            menu = menu_state.Menu(loaded, KEYMAPS)
            self.assertEqual(json.dumps(menu.options()), json.dumps(loaded))

    def test_keys_in_another_order_stay_in_that_order(self):
        setup = dict(reversed(list(prospector(layout="field", theme=None).items())))
        loaded = model.validate(
            {"setups": [setup], "settings_reset": True, "version": 1}, KEYMAPS
        )
        menu = menu_state.Menu(loaded, KEYMAPS)
        self.assertEqual(json.dumps(menu.options()), json.dumps(loaded))
        press(menu, "down", "down", "up", "up", "tab", "down", "esc")
        self.assertEqual(json.dumps(menu.options()), json.dumps(loaded))
        self.assertFalse(menu.dirty)

    def test_the_options_handed_in_are_never_changed(self):
        loaded = model.validate(every_set(), KEYMAPS)
        before = copy.deepcopy(loaded)
        menu = menu_state.Menu(loaded, KEYMAPS)
        press(menu, "tab", "space", "down", "space", "esc", "space")
        menu.options()["setups"].clear()
        self.assertEqual(loaded, before)


class MoveTests(unittest.TestCase):
    def test_up_and_down_wrap_on_the_left(self):
        menu = menu_for()
        press(menu, "up")
        self.assertEqual(menu.left, 6)
        press(menu, "down")
        self.assertEqual(menu.left, 0)
        press(menu, "down", "down")
        self.assertEqual(menu.left, 2)
        self.assertFalse(menu.dirty)

    def test_right_enter_and_tab_open_the_options(self):
        for key in ("right", "enter", "tab"):
            menu = menu_for()
            press(menu, key)
            self.assertEqual((menu.pane, menu.right), (1, 0), key)
            self.assertEqual([one.on for one in menu.sets], [True] + [False] * 6)

    def test_esc_tab_and_left_on_a_tick_row_return_to_the_sets(self):
        for key in ("esc", "tab", "left"):
            menu = menu_for()
            press(menu, "right", "down", key)
            self.assertEqual((menu.pane, menu.right), (0, 1), key)
        menu = menu_for()
        press(menu, "esc")
        self.assertEqual(menu.pane, 0)

    def test_up_and_down_wrap_in_the_options(self):
        menu = menu_for()
        press(menu, "tab", "up")
        self.assertEqual(menu.rows()[menu.right].label, "Hidden extra")
        press(menu, "down")
        self.assertEqual(menu.right, 0)
        self.assertEqual(menu.left, 0)

    def test_moving_to_another_set_starts_its_options_from_the_top(self):
        menu = menu_for()
        press(menu, "tab", "down", "down", "esc", "down")
        self.assertEqual((menu.left, menu.right), (1, 0))

    def test_settings_reset_has_no_options_to_open(self):
        for key in ("right", "enter", "tab"):
            menu = menu_for()
            press(menu, "up", key)
            self.assertEqual((menu.pane, menu.left), (0, 6), key)
            self.assertFalse(menu.sets[6].on, key)

    def test_keys_the_menu_does_not_know_change_nothing(self):
        menu = menu_for()
        before = (menu.pane, menu.left, menu.right, menu.dirty, menu.options())
        for key in ("x", "other", "1", "?", "y", "n"):
            self.assertIsNone(menu.press(key))
        after = (menu.pane, menu.left, menu.right, menu.dirty, menu.options())
        self.assertEqual(after, before)


class SetTests(unittest.TestCase):
    def test_space_turns_a_set_on_and_off(self):
        menu = menu_for()
        press(menu, "down", "space")
        self.assertEqual([one.on for one in menu.sets[:3]], [True, True, False])
        self.assertTrue(menu.dirty)
        self.assertEqual(menu.images(), 6)
        press(menu, "space")
        self.assertEqual([one.on for one in menu.sets[:3]], [True, False, False])
        self.assertEqual(menu.images(), 3)

    def test_enter_on_the_left_never_turns_a_set_off(self):
        menu = menu_for()
        press(menu, "enter")
        self.assertTrue(menu.sets[0].on)
        self.assertFalse(menu.dirty)

    def test_the_last_set_cannot_be_turned_off(self):
        menu = menu_for()
        press(menu, "space")
        self.assertTrue(menu.sets[0].on)
        self.assertEqual((menu.message, menu.dirty), (ONE_SET, False))
        press(menu, "up", "space", "down", "space")
        self.assertEqual([one.on for one in menu.sets], [False] * 6 + [True])
        self.assertEqual(menu.images(), 1)
        press(menu, "up", "space")
        self.assertTrue(menu.sets[6].on)
        self.assertEqual(menu.message, ONE_SET)

    def test_any_key_clears_the_message(self):
        for key in ("down", "x", "esc", "tab"):
            menu = menu_for()
            press(menu, "space")
            self.assertEqual(menu.message, ONE_SET)
            press(menu, key)
            self.assertEqual(menu.message, "", key)

    def test_a_set_keeps_its_options_while_it_is_off(self):
        menu = menu_for(every_set())
        before = menu.options()
        press(menu, "down", "space")
        self.assertEqual(len(menu.options()["setups"]), 5)
        self.assertEqual(shown(menu)["Theme"], "Sea Shells")
        press(menu, "space")
        self.assertEqual(menu.options(), before)

    def test_sets_turned_on_go_after_the_saved_ones_in_screen_order(self):
        menu = menu_for(options_with({"kind": "bt", "keymaps": ["focal"]}, prospector()))
        press(menu, "up", "up", "up", "space", "up", "up", "space")
        self.assertEqual(
            [model.setup_name(setup) for setup in menu.options()["setups"]],
            [
                "bt",
                "dongle_prospector_nano_no_sensor",
                "dongle_prospector_xiao_no_sensor",
                "dongle_standard_nano",
            ],
        )
        self.assertEqual(
            menu.options()["setups"][2],
            prospector(dongle_board="xiao_ble"),
        )
        self.assertEqual(
            menu.options()["setups"][3], {"kind": "dongle", "keymaps": ["colemak_dh"]}
        )
        model.validate(menu.options(), KEYMAPS)

    def test_the_sensor_sets_save_the_sensor_and_its_wire(self):
        menu = menu_for()
        press(menu, "space", "down", "space", "down", "down", "space", "up", "up", "up")
        press(menu, "space")
        self.assertEqual(
            menu.options()["setups"],
            [
                prospector(sensor="apds9960", sensor_scl="d15"),
                prospector(dongle_board="xiao_ble", sensor="apds9960"),
            ],
        )
        model.validate(menu.options(), KEYMAPS)

    def test_settings_reset_is_saved_as_its_own_switch(self):
        menu = menu_for()
        press(menu, "up", "space")
        self.assertIs(menu.options()["settings_reset"], True)
        self.assertEqual(menu.options()["setups"], [prospector()])
        self.assertEqual(menu.images(), 4)

    def test_without_keymap_files_only_settings_reset_can_be_on(self):
        menu = menu_for(options_with(settings_reset=True), [])
        self.assertEqual([one.on for one in menu.sets], [False] * 6 + [True])
        press(menu, "space")
        self.assertFalse(menu.sets[0].on)
        self.assertIn("config/keymaps", menu.message)
        self.assertLessEqual(len(menu.message), 76)
        press(menu, "tab", "space")
        self.assertEqual(menu.rows()[menu.right].label, "Layout")
        self.assertFalse(menu.sets[0].on)
        self.assertIn("config/keymaps", menu.message)
        self.assertFalse(menu.dirty)
        self.assertEqual(menu.options(), options_with(settings_reset=True))


class OptionTests(unittest.TestCase):
    def open(self, options=None, at=None, left=0):
        menu = menu_for(options)
        press(menu, *["down"] * left, "tab")
        if at:
            menu.right = labels(menu).index(at)
        return menu

    def test_space_and_enter_tick_a_keymap(self):
        for key in ("space", "enter"):
            menu = self.open(at="qwerty")
            press(menu, key)
            self.assertEqual(menu.options()["setups"][0]["keymaps"], ["colemak_dh", "qwerty"])
            self.assertEqual((menu.images(), menu.dirty), (6, True))
            press(menu, key)
            self.assertEqual(menu.options()["setups"][0]["keymaps"], ["colemak_dh"])

    def test_right_does_nothing_on_a_tick_row(self):
        menu = self.open(at="qwerty")
        press(menu, "right")
        self.assertEqual((shown(menu)["qwerty"], menu.dirty, menu.pane), (False, False, 1))

    def test_the_last_keymap_cannot_be_unticked(self):
        menu = self.open(at="colemak_dh")
        press(menu, "space")
        self.assertEqual(shown(menu)["colemak_dh"], True)
        self.assertEqual((menu.message, menu.dirty), (ONE_KEYMAP, False))

    def test_the_last_keymap_of_a_set_that_is_off_stays_and_the_set_stays_off(self):
        menu = self.open(left=1)
        press(menu, "space")
        self.assertEqual((menu.message, menu.dirty), (ONE_KEYMAP, False))
        self.assertFalse(menu.sets[1].on)

    def test_changing_an_option_turns_its_set_on(self):
        for at, key in (("qwerty", "space"), ("Layout", "right"), ("Theme", "left")):
            menu = self.open(left=2, at=at)
            self.assertFalse(menu.sets[2].on)
            press(menu, key)
            self.assertTrue(menu.sets[2].on, at)
            self.assertTrue(menu.dirty)
            self.assertEqual(len(menu.options()["setups"]), 2)
        for at in ("Diagnostics page", "Hidden extra"):
            menu = self.open(left=3, at=at)
            press(menu, "enter")
            self.assertTrue(menu.sets[3].on, at)

    def test_layouts_step_in_the_approved_order_and_wrap(self):
        menu = self.open(at="Layout")
        seen = []
        for _ in range(4):
            press(menu, "right")
            seen.append(shown(menu)["Layout"])
        self.assertEqual(seen, ["Classic", "Field", "Radii", "Operator"])
        press(menu, "left")
        self.assertEqual(shown(menu)["Layout"], "Radii")
        self.assertEqual(
            sorted(menu_state.LAYOUTS), sorted(model.LAYOUTS), "every layout is offered"
        )

    def test_space_and_enter_step_a_value_forward(self):
        for key in ("space", "enter"):
            menu = self.open(at="Layout")
            press(menu, key)
            self.assertEqual((shown(menu)["Layout"], menu.pane), ("Classic", 1))

    def test_rows_that_do_not_apply_are_not_shown(self):
        menu = self.open(left=1, at="Layout")
        screen = ["Layout", "Theme", "Texture", "Sensor wire"]
        extras = ["Diagnostics page", "Keyboard Knight", "Hidden extra"]
        expected = {
            "Operator": screen,
            "Classic": ["Layout", "Sensor wire"],
            "Field": ["Layout", "Sensor wire"],
            "Radii": ["Layout", "Theme", "Sensor wire"],
        }
        for _ in range(4):
            self.assertEqual(
                labels(menu), menu.keymaps + expected[shown(menu)["Layout"]] + extras
            )
            press(menu, "right")
        for left in (0, 2, 3):
            menu = self.open(left=left)
            self.assertNotIn("Sensor wire", labels(menu))

    def test_themes_are_the_ones_of_the_layout(self):
        menu = self.open(at="Theme")
        seen = [shown(menu)["Theme"]]
        for _ in range(5):
            press(menu, "right")
            seen.append(shown(menu)["Theme"])
        self.assertEqual(
            seen, ["Synthwave", "Sea Shells", "GitHub", "Default", "Ember", "Glacier"]
        )
        self.assertEqual(menu.options()["setups"][0]["theme"], "glacier")
        press(menu, "up", "left", "down")
        self.assertEqual(shown(menu)["Layout"], "Radii")
        seen = [shown(menu)["Theme"]]
        for _ in range(4):
            press(menu, "left")
            seen.append(shown(menu)["Theme"])
        self.assertEqual(seen, ["Default", "Purple", "Red", "Green", "Blue"])
        self.assertEqual(menu.options()["setups"][0]["theme"], "blue")

    def test_theme_is_kept_through_layouts_without_themes_and_reset_by_radii(self):
        menu = self.open(at="Layout")
        press(menu, "right")
        self.assertEqual(menu.options()["setups"][0]["theme"], None)
        press(menu, "left")
        self.assertEqual(shown(menu)["Theme"], "Synthwave")
        self.assertEqual(menu.options()["setups"][0]["theme"], "synthwave")
        press(menu, "left")
        self.assertEqual((shown(menu)["Layout"], shown(menu)["Theme"]), ("Radii", "Default"))
        press(menu, "right")
        self.assertEqual(shown(menu)["Theme"], "Default")

    def test_the_default_theme_has_no_colors_to_show(self):
        menu = self.open(at="Theme")
        press(menu, "right", "right", "right")
        row = menu.rows()[menu.right]
        self.assertEqual((row.value, row.swatch), ("Default", None))
        press(menu, "right")
        self.assertEqual(menu.rows()[menu.right].swatch, "ember")
        press(menu, "up", "left", "down")
        press(menu, "right")
        row = menu.rows()[menu.right]
        self.assertEqual((row.value, row.swatch), ("Blue", None))

    def test_textures_step_and_are_saved_for_operator_only(self):
        menu = self.open(at="Texture")
        seen = []
        for _ in range(4):
            press(menu, "right")
            seen.append((shown(menu)["Texture"], menu.options()["setups"][0]["texture"]))
        self.assertEqual(
            seen,
            [("Dots", "dots"), ("Fine grid", "fine_grid"), ("Hatch", "hatch"), ("None", None)],
        )
        press(menu, "left", "up", "up", "right")
        self.assertEqual(shown(menu)["Layout"], "Classic")
        self.assertEqual(menu.options()["setups"][0]["texture"], None)
        press(menu, "left")
        self.assertEqual(shown(menu)["Texture"], "Hatch")

    def test_sensor_wire_steps_between_the_two_pins(self):
        menu = self.open(left=1, at="Sensor wire")
        press(menu, "right")
        self.assertEqual(shown(menu)["Sensor wire"], "D21")
        self.assertEqual(menu.options()["setups"][1]["sensor_scl"], "d21")
        press(menu, "right")
        self.assertEqual(shown(menu)["Sensor wire"], "D15 (default)")
        self.assertEqual(menu.options()["setups"][1]["sensor_scl"], "d15")

    def test_hidden_extra_and_keyboard_knight_stay_together(self):
        menu = self.open(at="Keyboard Knight")
        press(menu, "space")
        self.assertEqual(menu.options()["setups"][0]["features"], ["diagnostics"])
        press(menu, "down", "space")
        self.assertEqual(
            menu.options()["setups"][0]["features"],
            ["diagnostics", "keyboard_knight", "hidden_extra"],
        )
        press(menu, "space")
        self.assertEqual(
            menu.options()["setups"][0]["features"], ["diagnostics", "keyboard_knight"]
        )
        press(menu, "up", "up", "space")
        self.assertEqual(menu.options()["setups"][0]["features"], ["keyboard_knight"])

    def test_the_cursor_stays_on_a_row_when_rows_below_it_go_away(self):
        menu = self.open(at="Layout")
        press(menu, "right")
        self.assertEqual(menu.rows()[menu.right].label, "Layout")
        menu.right = len(menu.rows()) + 3
        press(menu, "x")
        self.assertEqual(menu.rows()[menu.right].label, "Hidden extra")


class ReachTests(unittest.TestCase):
    """Every choice the options file allows can be reached with the keys."""

    VALUES = (
        ("Layout", "layout"),
        ("Theme", "theme"),
        ("Texture", "texture"),
        ("Sensor wire", "sensor_scl"),
    )
    TICKS = ("Diagnostics page", "Keyboard Knight", "Hidden extra")

    def valid(self, board, sensor):
        wired = board == "nice_nano" and sensor != "none"
        found = []
        for layout in model.LAYOUTS:
            for theme, texture, scl, count in itertools.product(
                (None, *THEMES.get(layout, ())),
                (None, *model.TEXTURES) if layout == "operator" else (None,),
                model.SENSOR_SCL if wired else (None,),
                range(len(model.FEATURES) + 1),
            ):
                for features in itertools.combinations(model.FEATURES, count):
                    setup = prospector(
                        keymaps=["qwerty"],
                        dongle_board=board,
                        sensor=sensor,
                        sensor_scl=scl,
                        layout=layout,
                        theme=theme,
                        texture=texture,
                        features=list(features),
                    )
                    try:
                        model.validate(options_with(setup), ["qwerty"])
                    except model.OptionsError:
                        continue
                    found.append(setup)
        return found

    def move_to(self, menu, label):
        for _ in menu.rows():
            if menu.rows()[menu.right].label == label:
                return
            press(menu, "down")
        self.fail(f"no row {label}")

    def reach(self, index, target):
        """Press keys as a user would, top row to bottom row, and say what is set."""
        bluetooth = {"kind": "bt", "keymaps": ["qwerty"]}
        menu = menu_for(options_with(bluetooth), ["qwerty"])
        press(menu, *["down"] * index, "space", "tab")

        def chosen():
            return model.validate(menu.options(), ["qwerty"])["setups"][1]

        for label, field in self.VALUES:
            if label not in labels(menu):
                continue
            self.move_to(menu, label)
            for _ in range(8):
                if chosen()[field] == target[field]:
                    break
                press(menu, "right")
        for feature, label in zip(model.FEATURES, self.TICKS):
            self.move_to(menu, label)
            if (feature in chosen()["features"]) != (feature in target["features"]):
                press(menu, "space")
        return chosen()

    def test_every_valid_prospector_choice_can_be_reached(self):
        sets = itertools.product(model.DONGLE_BOARDS, model.SENSORS)
        for index, (board, sensor) in enumerate(sets):
            with self.subTest(board=board, sensor=sensor):
                targets = self.valid(board, sensor)
                self.assertGreater(len(targets), 100)
                for target in targets:
                    self.assertEqual(self.reach(index, target), target)


class CountTests(unittest.TestCase):
    def test_images_are_counted_as_the_build_makes_them(self):
        menu = menu_for(every_set())
        # Two halves for Bluetooth, two halves and a dongle otherwise.
        self.assertEqual(menu.images(), 2 * 2 + 3 * 1 + 3 * 1 + 3 * 5 + 3 * 1 + 3 * 1 + 1)
        press(menu, "down", "space")
        self.assertEqual(menu.images(), 2 * 2 + 3 * 1 + 3 * 1 + 3 * 1 + 3 * 1 + 1)


class AnswerTests(unittest.TestCase):
    def test_s_b_and_q_are_handed_to_the_caller(self):
        for key, action in (("s", "save"), ("S", "save"), ("b", "build"), ("B", "build")):
            menu = menu_for()
            self.assertEqual(menu.press(key), action)
        for key in ("q", "Q"):
            self.assertEqual(menu_for().press(key), "quit")

    def test_s_and_b_work_from_the_options_too(self):
        menu = menu_for()
        press(menu, "tab", "space")
        self.assertEqual(menu.press("s"), "save")
        self.assertEqual(menu.press("b"), "build")
        self.assertEqual(menu.pane, 1)

    def test_q_with_changes_asks_on_the_message_line(self):
        for answer in ("y", "Y"):
            menu = menu_for()
            press(menu, "up", "space")
            self.assertIsNone(menu.press("q"))
            self.assertEqual(menu.message, LEAVE)
            self.assertEqual(menu.press(answer), "quit")

    def test_any_other_answer_stays_and_does_nothing_else(self):
        for answer in ("n", "N", "enter", "esc", "space", "down", "q", "s", "other"):
            menu = menu_for()
            press(menu, "up", "space")
            before = (menu.left, menu.pane, menu.options())
            press(menu, "q")
            self.assertIsNone(menu.press(answer), answer)
            self.assertEqual((menu.left, menu.pane, menu.options()), before, answer)
            self.assertEqual((menu.message, menu.dirty), ("", True), answer)
            self.assertEqual(menu.press("down"), None)
            self.assertEqual(menu.left, 0, "the keys work again")

    def test_the_caller_can_ask_a_question_of_its_own(self):
        menu = menu_for()
        menu.ask("Overwrite it? [y/N]", "save anyway", "Nothing was written.")
        self.assertEqual(menu.message, "Overwrite it? [y/N]")
        self.assertIsNone(menu.press("s"))
        self.assertEqual(menu.message, "Nothing was written.")
        menu.ask("Overwrite it? [y/N]", "save anyway", "Nothing was written.")
        self.assertEqual(menu.press("y"), "save anyway")
        self.assertEqual(menu.message, "")

    def test_saved_says_so_and_clears_the_unsaved_mark(self):
        menu = menu_for()
        press(menu, "up", "space")
        menu.saved()
        self.assertEqual(menu.message, "Saved. The next build makes 4 images.")
        self.assertFalse(menu.dirty)
        self.assertEqual(menu.press("q"), "quit")
        press(menu, "up", "up", "up", "up", "up", "up", "space")
        menu.saved()
        self.assertEqual(menu.message, "Saved. The next build makes 1 image.")

    def test_say_puts_a_text_on_the_message_line_until_the_next_key(self):
        menu = menu_for()
        menu.say("build.yaml: cannot save (Permission denied); nothing written")
        self.assertIn("cannot save", menu.message)
        press(menu, "down")
        self.assertEqual(menu.message, "")


if __name__ == "__main__":
    unittest.main()
