import copy
import errno
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build_options import model

REPO = Path(__file__).resolve().parents[2]
KEYMAPS = ["canary", "colemak_dh", "focal", "graphite", "qwerty"]


def prospector(**changes):
    options = model.default_options()
    options["setups"][0].update(changes)
    return options


class ValidateTests(unittest.TestCase):
    def assertRejected(self, options, where, *fragments, keymaps=KEYMAPS):
        with self.assertRaises(model.OptionsError) as caught:
            model.validate(options, keymaps)
        message = str(caught.exception)
        # The colon matters: "setups[0].sensor" alone also matches sensor_scl.
        self.assertTrue(message.startswith(where + ":"), message)
        for fragment in fragments:
            self.assertIn(fragment, message)

    def test_default_is_valid_and_unchanged(self):
        self.assertEqual(
            model.validate(model.default_options(), KEYMAPS), model.default_options()
        )

    def test_default_options_returns_a_fresh_copy(self):
        model.default_options()["setups"][0]["features"].clear()
        self.assertEqual(len(model.default_options()["setups"][0]["features"]), 3)

    def test_features_are_returned_in_canonical_order(self):
        options = model.default_options()
        options["setups"][0]["features"] = ["hidden_extra", "keyboard_knight"]
        self.assertEqual(
            model.validate(options, KEYMAPS)["setups"][0]["features"],
            ["keyboard_knight", "hidden_extra"],
        )

    def test_validate_does_not_mutate_its_input(self):
        options = model.default_options()
        options["setups"][0]["features"] = ["hidden_extra", "keyboard_knight"]
        before = copy.deepcopy(options)
        result = model.validate(options, KEYMAPS)
        self.assertEqual(options, before)
        result["setups"][0]["keymaps"].append("qwerty")
        self.assertEqual(options, before)

    def test_top_level_must_be_a_dict(self):
        self.assertRejected([], "options")
        self.assertRejected(None, "options")

    def test_top_level_rejects_an_unknown_key(self):
        options = model.default_options()
        options["extra"] = 1
        self.assertRejected(options, "options", "extra")

    def test_top_level_rejects_a_missing_key(self):
        options = model.default_options()
        del options["settings_reset"]
        self.assertRejected(options, "options", "settings_reset")

    def test_version_must_be_one(self):
        for version in (2, "1", 1.0, None):
            options = model.default_options()
            options["version"] = version
            with self.subTest(version=version):
                self.assertRejected(options, "version")

    def test_version_true_is_rejected(self):
        options = model.default_options()
        options["version"] = True
        self.assertRejected(options, "version")

    def test_settings_reset_must_be_a_bool(self):
        for value in (0, "false", None):
            options = model.default_options()
            options["settings_reset"] = value
            with self.subTest(value=value):
                self.assertRejected(options, "settings_reset")

    def test_setups_must_be_a_list_of_dicts(self):
        options = model.default_options()
        options["setups"] = {"kind": "bt"}
        self.assertRejected(options, "setups")
        options["setups"] = [model.default_setup("bt"), "bt"]
        self.assertRejected(options, "setups[1]")

    def test_nothing_to_build_is_rejected(self):
        options = {"version": 1, "settings_reset": False, "setups": []}
        self.assertRejected(options, "setups")

    def test_settings_reset_alone_is_valid(self):
        options = {"version": 1, "settings_reset": True, "setups": []}
        self.assertEqual(model.validate(options, KEYMAPS), options)

    def test_kind_must_be_known(self):
        options = model.default_options()
        options["setups"].append({"kind": "usb", "keymaps": ["qwerty"]})
        self.assertRejected(options, "setups[1].kind")
        options["setups"][1] = {"keymaps": ["qwerty"]}
        self.assertRejected(options, "setups[1].kind")
        options["setups"][1] = {"kind": ["bt"], "keymaps": ["qwerty"]}
        self.assertRejected(options, "setups[1].kind")

    def test_bt_and_dongle_setups_take_only_kind_and_keymaps(self):
        for kind in ("bt", "dongle"):
            options = model.default_options()
            options["setups"] = [{"kind": kind, "keymaps": ["qwerty"], "layout": None}]
            with self.subTest(kind=kind):
                self.assertRejected(options, "setups[0]", "layout")
                options["setups"] = [{"kind": kind}]
                self.assertRejected(options, "setups[0]", "keymaps")

    def test_prospector_setups_take_exactly_the_default_keys(self):
        options = model.default_options()
        del options["setups"][0]["texture"]
        self.assertRejected(options, "setups[0]", "texture")
        self.assertRejected(prospector(colour="red"), "setups[0]", "colour")

    def test_keymaps_must_be_a_non_empty_list_of_unique_known_names(self):
        for keymaps in (
            [],
            "qwerty",
            None,
            ["qwerty", "qwerty"],
            ["dvorak"],
            ["qwerty", 3],
            [["qwerty"]],
        ):
            with self.subTest(keymaps=keymaps):
                self.assertRejected(prospector(keymaps=keymaps), "setups[0].keymaps")

    def test_keymaps_are_checked_against_the_given_names(self):
        self.assertRejected(
            model.default_options(),
            "setups[0].keymaps",
            "colemak_dh",
            keymaps=["qwerty"],
        )

    def test_keymap_names_use_only_letters_digits_underscore_and_dash(self):
        for name in ("bad name", "a;b", "a/b", "a.b", "$(id)", "qwerty\n", "é", ""):
            with self.subTest(name=name):
                self.assertRejected(
                    prospector(keymaps=[name]),
                    "setups[0].keymaps",
                    "letters",
                    keymaps=[name],
                )
        options = prospector(keymaps=["My-keymap_2"])
        self.assertEqual(model.validate(options, ["My-keymap_2"]), options)

    def test_keymap_names_do_not_start_with_a_dash(self):
        for name in ("-rf", "-", "--help"):
            with self.subTest(name=name):
                self.assertRejected(
                    prospector(keymaps=[name]),
                    "setups[0].keymaps",
                    "start with -",
                    keymaps=[name],
                )
        options = prospector(keymaps=["_a-", "2-b"])
        self.assertEqual(model.validate(options, ["_a-", "2-b"]), options)

    def test_dongle_board_must_be_known(self):
        for board in ("pico", None, 1):
            with self.subTest(board=board):
                self.assertRejected(
                    prospector(dongle_board=board), "setups[0].dongle_board"
                )

    def test_sensor_must_be_known(self):
        for sensor in ("bh1750", None, True):
            with self.subTest(sensor=sensor):
                self.assertRejected(prospector(sensor=sensor), "setups[0].sensor")

    def test_sensor_scl_must_match_the_sensor(self):
        self.assertRejected(prospector(sensor_scl="d15"), "setups[0].sensor_scl")
        for scl in (None, "d3", 15):
            with self.subTest(scl=scl):
                self.assertRejected(
                    prospector(sensor="apds9960", sensor_scl=scl),
                    "setups[0].sensor_scl",
                )
        for scl in model.SENSOR_SCL:
            options = prospector(sensor="apds9960", sensor_scl=scl)
            self.assertEqual(model.validate(options, KEYMAPS), options)

    def test_sensor_scl_must_be_null_for_xiao_ble(self):
        for sensor in model.SENSORS:
            for scl in model.SENSOR_SCL:
                with self.subTest(sensor=sensor, scl=scl):
                    self.assertRejected(
                        prospector(
                            dongle_board="xiao_ble", sensor=sensor, sensor_scl=scl
                        ),
                        "setups[0].sensor_scl",
                        "must be null for xiao_ble "
                        "(the SCL pin choice is for nice_nano only)",
                    )
            options = prospector(dongle_board="xiao_ble", sensor=sensor)
            self.assertEqual(model.validate(options, KEYMAPS), options)

    def test_layout_must_be_known(self):
        for layout in ("grid", None):
            with self.subTest(layout=layout):
                self.assertRejected(
                    prospector(layout=layout, theme=None), "setups[0].layout"
                )

    def test_theme_must_belong_to_the_layout(self):
        for layout, theme in (
            ("operator", "blue"),
            ("operator", 1),
            ("radii", "synthwave"),
            ("classic", "ember"),
            ("field", "blue"),
        ):
            with self.subTest(layout=layout, theme=theme):
                self.assertRejected(
                    prospector(layout=layout, theme=theme), "setups[0].theme"
                )
        for layout, themes in (
            ("operator", model.OPERATOR_THEMES),
            ("radii", model.RADII_THEMES),
            ("classic", ()),
            ("field", ()),
        ):
            for theme in (None, *themes):
                options = prospector(layout=layout, theme=theme)
                self.assertEqual(model.validate(options, KEYMAPS), options)

    def test_texture_is_only_for_the_operator_layout(self):
        self.assertRejected(prospector(texture="stripes"), "setups[0].texture")
        self.assertRejected(
            prospector(layout="radii", theme="blue", texture="dots"),
            "setups[0].texture",
        )
        for texture in model.TEXTURES:
            options = prospector(texture=texture)
            self.assertEqual(model.validate(options, KEYMAPS), options)

    def test_features_must_be_unique_known_names(self):
        for features in (
            "diagnostics",
            None,
            ["diagnostics", "diagnostics"],
            ["rgb"],
            ["diagnostics", 1],
            [["diagnostics"]],
        ):
            with self.subTest(features=features):
                self.assertRejected(prospector(features=features), "setups[0].features")

    def test_hidden_extra_requires_keyboard_knight(self):
        self.assertRejected(
            prospector(features=["diagnostics", "hidden_extra"]),
            "setups[0].features",
            "keyboard_knight",
        )
        options = prospector(features=[])
        self.assertEqual(model.validate(options, KEYMAPS), options)

    def test_two_setups_with_the_same_name_are_rejected(self):
        options = model.default_options()
        options["setups"].append(model.default_setup("bt"))
        options["setups"].append(model.default_setup("prospector"))
        self.assertRejected(options, "setups[2]", "dongle_prospector_nano_no_sensor")
        options["setups"][2] = {"kind": "bt", "keymaps": ["canary"]}
        self.assertRejected(options, "setups[2]", "bt")

    def test_setups_with_different_names_are_accepted(self):
        options = model.default_options()
        options["setups"].append(model.default_setup("bt"))
        options["setups"].append(model.default_setup("dongle"))
        xiao = model.default_setup("prospector")
        xiao["dongle_board"] = "xiao_ble"
        options["setups"].append(xiao)
        self.assertEqual(model.validate(options, KEYMAPS), options)


class HelperTests(unittest.TestCase):
    def test_setup_names(self):
        self.assertEqual(model.setup_name(model.default_setup("bt")), "bt")
        self.assertEqual(
            model.setup_name(model.default_setup("dongle")), "dongle_standard_nano"
        )
        for board, sensor, name in (
            ("nice_nano", "none", "dongle_prospector_nano_no_sensor"),
            ("nice_nano", "apds9960", "dongle_prospector_nano_sensor"),
            ("xiao_ble", "none", "dongle_prospector_xiao_no_sensor"),
            ("xiao_ble", "apds9960", "dongle_prospector_xiao_sensor"),
        ):
            setup = model.default_setup("prospector")
            setup.update(dongle_board=board, sensor=sensor)
            self.assertEqual(model.setup_name(setup), name)

    def test_default_setup_of_each_kind_is_valid(self):
        for kind in model.KINDS:
            setup = model.default_setup(kind)
            options = {"version": 1, "settings_reset": False, "setups": [setup]}
            with self.subTest(kind=kind):
                self.assertEqual(setup["kind"], kind)
                self.assertEqual(setup["keymaps"], ["qwerty"])
                self.assertEqual(model.validate(options, KEYMAPS), options)

    def test_default_setup_rejects_an_unknown_kind(self):
        with self.assertRaises(model.OptionsError):
            model.default_setup("usb")

    def test_available_keymaps_reads_the_repository(self):
        self.assertEqual(model.available_keymaps(REPO), KEYMAPS)

    def test_available_keymaps_skips_names_that_are_not_plain_words(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "config/keymaps"
            folder.mkdir(parents=True)
            for stem in ("qwerty", "My-keymap_2", "bad name", "a;b", "a.b", "é", "-rf"):
                (folder / f"{stem}.keymap").touch()
            (folder / "notes.txt").touch()
            self.assertEqual(
                model.available_keymaps(Path(root)), ["My-keymap_2", "qwerty"]
            )


class FileTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.path = self.directory / "build-options.json"

    def assertLoadRejected(self, path, *fragments):
        with self.assertRaises(model.OptionsError) as caught:
            model.load(path, KEYMAPS)
        message = str(caught.exception)
        for fragment in fragments:
            self.assertIn(fragment, message)
        self.assertNotIn(str(self.directory), message)

    def test_save_then_load_round_trips(self):
        options = model.default_options()
        options["setups"].append(model.default_setup("bt"))
        model.save(self.path, options)
        self.assertEqual(model.load(self.path, KEYMAPS), options)
        self.assertEqual(
            self.path.read_text(encoding="utf-8"), json.dumps(options, indent=2) + "\n"
        )
        self.assertEqual(os.listdir(self.directory), [self.path.name])

    def test_options_text_is_exactly_what_save_writes(self):
        options = model.default_options()
        options["setups"][0]["features"] = ["hidden_extra", "keyboard_knight"]
        model.save(self.path, options)
        written = self.path.read_text(encoding="utf-8")
        self.assertEqual(model.options_text(options), written)
        self.assertIn('"keyboard_knight",\n        "hidden_extra"', written)
        for invalid in (prospector(layout="grid"), prospector(keymaps=None), None):
            with self.subTest(options=invalid), self.assertRaises(model.OptionsError):
                model.options_text(invalid)

    def test_save_replaces_an_existing_file(self):
        model.save(self.path, model.default_options())
        options = {"version": 1, "settings_reset": True, "setups": []}
        model.save(self.path, options)
        self.assertEqual(model.load(self.path, KEYMAPS), options)
        self.assertEqual(os.listdir(self.directory), [self.path.name])

    def test_save_rejects_invalid_options_and_keeps_the_file(self):
        model.save(self.path, model.default_options())
        before = self.path.read_bytes()
        for options in (prospector(layout="grid"), prospector(keymaps=None), None):
            with self.subTest(options=options):
                with self.assertRaises(model.OptionsError):
                    model.save(self.path, options)
                self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(os.listdir(self.directory), [self.path.name])

    def test_save_keeps_the_mode_of_an_existing_file(self):
        model.save(self.path, model.default_options())
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o644)
        self.path.chmod(0o600)
        model.save(self.path, model.default_options())
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_save_reports_a_missing_directory_without_leaking_it(self):
        path = self.directory / "missing" / self.path.name
        with self.assertRaises(model.OptionsError) as caught:
            model.save(path, model.default_options())
        self.assertIn(path.name, str(caught.exception))
        self.assertNotIn(str(self.directory), str(caught.exception))

    def test_save_reports_a_failed_symlink_check_without_leaking_the_directory(self):
        # Python 3.12 raises here for an unsearchable parent; later versions do not.
        denied = PermissionError(errno.EACCES, "Permission denied", str(self.path))
        with mock.patch.object(Path, "is_symlink", side_effect=denied):
            with self.assertRaises(model.OptionsError) as caught:
                model.save(self.path, model.default_options())
        self.assertIn(self.path.name, str(caught.exception))
        self.assertNotIn(str(self.directory), str(caught.exception))

    @unittest.skipIf(os.geteuid() == 0, "root can search any directory")
    def test_save_reports_an_unsearchable_directory_without_leaking_it(self):
        locked = self.directory / "locked"
        locked.mkdir()
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o700)
        path = locked / self.path.name
        with self.assertRaises(model.OptionsError) as caught:
            model.save(path, model.default_options())
        self.assertIn(path.name, str(caught.exception))
        self.assertNotIn(str(self.directory), str(caught.exception))

    def test_save_refuses_a_symlink(self):
        target = self.directory / "target.json"
        target.write_text("untouched", encoding="utf-8")
        self.path.symlink_to(target)
        with self.assertRaises(model.OptionsError) as caught:
            model.save(self.path, model.default_options())
        self.assertIn(self.path.name, str(caught.exception))
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(target.read_text(encoding="utf-8"), "untouched")

    def test_load_rejects_symlink(self):
        target = self.directory / "target.json"
        model.save(target, model.default_options())
        self.path.symlink_to(target)
        self.assertLoadRejected(self.path, self.path.name)

    def test_load_rejects_oversized_file(self):
        text = json.dumps(model.default_options())
        self.path.write_text(
            text + " " * (model.MAX_BYTES - len(text)), encoding="utf-8"
        )
        self.assertEqual(model.load(self.path, KEYMAPS), model.default_options())
        self.path.write_text(
            text + " " * (model.MAX_BYTES + 1 - len(text)), encoding="utf-8"
        )
        self.assertLoadRejected(self.path, self.path.name)

    def test_load_rejects_duplicate_key(self):
        self.path.write_text(
            '{"version": 1, "version": 1, "settings_reset": true, "setups": []}',
            encoding="utf-8",
        )
        self.assertLoadRejected(self.path, self.path.name, "version")

    def test_load_rejects_invalid_json_without_leaking_the_directory(self):
        self.path.write_text('{"version": 1,', encoding="utf-8")
        self.assertLoadRejected(self.path, self.path.name)

    def test_load_rejects_deeply_nested_json(self):
        self.path.write_text("[" * 50000, encoding="utf-8")
        self.assertLoadRejected(self.path, self.path.name)

    def test_load_rejects_a_number_too_long_to_parse(self):
        # Python refuses to parse integers past this many digits; pin the limit
        # so the test does not depend on how the interpreter was started.
        self.addCleanup(sys.set_int_max_str_digits, sys.get_int_max_str_digits())
        sys.set_int_max_str_digits(4300)
        self.path.write_text(
            '{"version": 1%s, "settings_reset": true, "setups": []}' % ("0" * 5000),
            encoding="utf-8",
        )
        self.assertLoadRejected(self.path, self.path.name)

    def next_descriptor(self):
        """The number the next opened file would get; it rises if one leaked."""
        descriptor = os.open(self.directory, os.O_RDONLY)
        os.close(descriptor)
        return descriptor

    def test_load_rejects_a_directory_and_closes_it(self):
        self.path.mkdir()
        before = self.next_descriptor()
        self.assertLoadRejected(self.path, self.path.name)
        self.assertEqual(self.next_descriptor(), before)

    def test_load_refuses_a_named_pipe_without_waiting(self):
        try:
            os.mkfifo(self.path)
        except (AttributeError, OSError) as error:
            self.skipTest(f"cannot make a named pipe here: {error}")
        before = self.next_descriptor()
        caught = []

        def attempt():
            try:
                model.load(self.path, KEYMAPS)
            except Exception as error:
                caught.append(error)

        thread = threading.Thread(target=attempt, daemon=True)
        thread.start()
        thread.join(2)
        waited = thread.is_alive()
        if waited:
            # Opening the other end lets the stuck reader finish.
            os.close(os.open(self.path, os.O_WRONLY | os.O_NONBLOCK))
            thread.join(2)
        self.assertFalse(waited, "load waited for a writer on the named pipe")
        (error,) = caught
        self.assertIsInstance(error, model.OptionsError)
        self.assertIn(self.path.name, str(error))
        self.assertNotIn(str(self.directory), str(error))
        self.assertEqual(self.next_descriptor(), before)

    def test_load_rejects_a_missing_file_without_leaking_the_directory(self):
        self.assertLoadRejected(self.path, self.path.name)

    def test_load_rejects_text_that_is_not_utf8(self):
        self.path.write_bytes(b'{"version": 1, "note": "\xff"}')
        self.assertLoadRejected(self.path, self.path.name)

    def test_load_validates_the_content(self):
        self.path.write_text(json.dumps(prospector(layout="grid")), encoding="utf-8")
        self.assertLoadRejected(self.path, "setups[0].layout:")


if __name__ == "__main__":
    unittest.main()
