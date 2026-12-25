from contextlib import redirect_stderr, redirect_stdout
import datetime
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_matrix

ROOT = Path(__file__).resolve().parents[2]
HAVE_YAML = importlib.util.find_spec("yaml") is not None
HAND_WRITTEN_COMMIT = "6ad5813"

PROSPECTOR_CONF_FILES = [
    "dongle_prospector/dongle_prospector_common.conf",
    "dongle_prospector_layouts/dongle_prospector_layout_operator.conf",
    "dongle_prospector_operator_themes/dongle_prospector_operator_theme_synthwave.conf",
    "dongle_prospector_features/dongle_prospector_feature_diagnostics.conf",
    "dongle_prospector_features/dongle_prospector_feature_keyboard_knight.conf",
    "dongle_prospector_features/dongle_prospector_feature_hidden_extra.conf",
    "dongle_prospector/dongle_prospector_no_sensor.conf",
]
PROSPECTOR_OVERLAY_FILES = ["dongle_prospector/dongle_prospector_no_sensor.overlay"]

DEFAULT_YAML = """\
board: [ nice_nano//zmk ]

include:

  - name: dongle_prospector_nano_no_sensor
    board: nice_nano//zmk
    keymap:
      - colemak_dh
    builds:
      - shield: charybdis_left_dongle
      - shield: charybdis_right_dongle
      - shield: "charybdis_dongle prospector_adapter"
        extra_conf_files:
          - dongle_prospector/dongle_prospector_common.conf
          - dongle_prospector_layouts/dongle_prospector_layout_operator.conf
          - dongle_prospector_operator_themes/dongle_prospector_operator_theme_synthwave.conf
          - dongle_prospector_features/dongle_prospector_feature_diagnostics.conf
          - dongle_prospector_features/dongle_prospector_feature_keyboard_knight.conf
          - dongle_prospector_features/dongle_prospector_feature_hidden_extra.conf
          - dongle_prospector/dongle_prospector_no_sensor.conf
        extra_dtc_overlay_files:
          - dongle_prospector/dongle_prospector_no_sensor.overlay
"""


def default_config():
    return {
        "board": ["nice_nano//zmk"],
        "include": [
            {
                "name": "dongle_prospector_nano_no_sensor",
                "board": "nice_nano//zmk",
                "keymap": ["colemak_dh"],
                "builds": [
                    {"shield": "charybdis_left_dongle"},
                    {"shield": "charybdis_right_dongle"},
                    {
                        "shield": "charybdis_dongle prospector_adapter",
                        "extra_conf_files": list(PROSPECTOR_CONF_FILES),
                        "extra_dtc_overlay_files": list(PROSPECTOR_OVERLAY_FILES),
                    },
                ],
            }
        ],
    }


def group(shield, keymap="colemak_dh", **changes):
    result = {
        "board": "nice_nano//zmk",
        "shield": shield,
        "target": shield.split(" ")[0],
        "keymap": keymap,
        "snippet": None,
        "name": "dongle_prospector_nano_no_sensor",
        "format": "uf2",
        "extra_conf_files": "",
        "extra_dtc_overlay_files": "",
    }
    result.update(changes)
    return result


DEFAULT_GROUPS = [
    group("charybdis_left_dongle"),
    group("charybdis_right_dongle"),
    group(
        "charybdis_dongle prospector_adapter",
        target="charybdis_dongle",
        extra_conf_files=";".join(PROSPECTOR_CONF_FILES),
        extra_dtc_overlay_files=";".join(PROSPECTOR_OVERLAY_FILES),
    ),
]


def one_entry(**entry):
    return {"include": [entry]}


def buildable(**changes):
    entry = {
        "name": "bt",
        "board": "nice_nano//zmk",
        "shield": "charybdis_left_bt",
        "keymap": "qwerty",
    }
    entry.update(changes)
    return one_entry(**entry)


class ExpandTests(unittest.TestCase):
    def test_default_entry_expands_to_the_three_agreed_builds(self):
        groups = build_matrix.expand(default_config())

        self.assertEqual(groups, DEFAULT_GROUPS)
        self.assertEqual(list(groups[0]), list(DEFAULT_GROUPS[0]))
        self.assertEqual(
            groups[2]["extra_conf_files"],
            "dongle_prospector/dongle_prospector_common.conf;"
            "dongle_prospector_layouts/dongle_prospector_layout_operator.conf;"
            "dongle_prospector_operator_themes/dongle_prospector_operator_theme_synthwave.conf;"
            "dongle_prospector_features/dongle_prospector_feature_diagnostics.conf;"
            "dongle_prospector_features/dongle_prospector_feature_keyboard_knight.conf;"
            "dongle_prospector_features/dongle_prospector_feature_hidden_extra.conf;"
            "dongle_prospector/dongle_prospector_no_sensor.conf",
        )

    @unittest.skipUnless(HAVE_YAML, "needs PyYAML")
    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_hand_written_build_yaml_expands_to_the_three_agreed_builds(self):
        import yaml

        shown = subprocess.run(
            ["git", "show", f"{HAND_WRITTEN_COMMIT}:build.yaml"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        if shown.returncode != 0:
            self.skipTest(f"commit {HAND_WRITTEN_COMMIT} is not reachable")

        self.assertEqual(build_matrix.expand(yaml.safe_load(shown.stdout)), DEFAULT_GROUPS)

    def test_old_style_shield_list_entry(self):
        groups = build_matrix.expand(
            one_entry(
                name="bt",
                board="nice_nano//zmk",
                shield=["charybdis_left_bt", "charybdis_right_bt"],
                keymap=["qwerty", "canary"],
            )
        )

        self.assertEqual(
            groups,
            [
                group("charybdis_left_bt", "qwerty", name="bt"),
                group("charybdis_left_bt", "canary", name="bt"),
                group("charybdis_right_bt", "qwerty", name="bt"),
                group("charybdis_right_bt", "canary", name="bt"),
            ],
        )

    def test_settings_reset_builds_without_a_keymap(self):
        groups = build_matrix.expand(
            one_entry(name="settings_reset", board="nice_nano//zmk", shield="settings_reset")
        )

        self.assertEqual(
            groups, [group("settings_reset", None, name="settings_reset")]
        )

    def test_entry_without_keymap_and_not_settings_reset_is_skipped(self):
        config = one_entry(name="bt", board="nice_nano//zmk", shield="charybdis_left_bt")

        self.assertEqual(build_matrix.expand(config), [])

    def test_build_item_board_overrides_entry_board(self):
        groups = build_matrix.expand(
            one_entry(
                name="dongle_prospector_xiao_no_sensor",
                board="xiao_ble//zmk",
                keymap=["qwerty"],
                builds=[
                    {"shield": "charybdis_left_dongle", "board": "nice_nano//zmk"},
                    {"shield": "charybdis_right_dongle", "board": "nice_nano//zmk"},
                    {"shield": "charybdis_dongle prospector_adapter"},
                ],
            )
        )

        self.assertEqual(
            [(g["target"], g["board"]) for g in groups],
            [
                ("charybdis_left_dongle", "nice_nano//zmk"),
                ("charybdis_right_dongle", "nice_nano//zmk"),
                ("charybdis_dongle", "xiao_ble//zmk"),
            ],
        )

    def test_entry_level_extra_files_apply_when_build_has_none(self):
        groups = build_matrix.expand(
            one_entry(
                name="bt",
                board="nice_nano//zmk",
                keymap="qwerty",
                extra_conf_files=["shared/a.conf", "shared/b.conf"],
                extra_dtc_overlay_files="shared/a.overlay",
                builds=[
                    {"shield": "charybdis_left_bt"},
                    {
                        "shield": "charybdis_right_bt",
                        "extra_conf_files": "own/c.conf",
                        "extra_dtc_overlay_files": [],
                    },
                ],
            )
        )

        self.assertEqual(
            [(g["extra_conf_files"], g["extra_dtc_overlay_files"]) for g in groups],
            [("shared/a.conf;shared/b.conf", "shared/a.overlay"), ("own/c.conf", "")],
        )

    def test_shields_key_is_read_when_shield_is_absent(self):
        groups = build_matrix.expand(
            one_entry(name="bt", board="nice_nano//zmk", shields=["a", "b"], keymap="qwerty")
        )

        self.assertEqual([g["shield"] for g in groups], ["a", "b"])

    def test_shield_wins_over_shields(self):
        on_entry = build_matrix.expand(buildable(shield="a", shields=["b", "c"]))
        on_build = build_matrix.expand(
            buildable(builds=[{"shield": "a", "shields": ["b", "c"]}])
        )

        self.assertEqual([g["shield"] for g in on_entry], ["a"])
        self.assertEqual([g["shield"] for g in on_build], ["a"])

    def test_empty_builds_list_falls_back_to_the_entry_shields(self):
        groups = build_matrix.expand(buildable(builds=[]))

        self.assertEqual(groups, [group("charybdis_left_bt", "qwerty", name="bt")])

    def test_snippet_and_format_come_from_the_entry(self):
        groups = build_matrix.expand(buildable(snippet="zmk-usb-logging", format="bin"))

        self.assertEqual(
            [(g["snippet"], g["format"]) for g in groups], [("zmk-usb-logging", "bin")]
        )

    def test_name_and_format_on_a_build_item_are_ignored(self):
        groups = build_matrix.expand(
            buildable(builds=[{"shield": "a", "name": "other", "format": "bin"}])
        )

        self.assertEqual(groups, [group("a", "qwerty", name="bt")])

    def test_missing_name_is_built_from_board_shield_and_keymap(self):
        groups = build_matrix.expand(
            one_entry(board="nice_nano", shield="charybdis_left_bt", keymap="qwerty")
        )

        self.assertEqual(
            [g["name"] for g in groups], ["nice_nano-charybdis_left_bt-qwerty"]
        )

    def test_unusable_default_name_says_to_add_a_name(self):
        config = one_entry(board="nice_nano//zmk", shield="left", keymap="qwerty")

        with self.assertRaisesRegex(ValueError, r"^name: ") as caught:
            build_matrix.expand(config)

        message = str(caught.exception)
        self.assertIn("has no name", message)
        self.assertIn("'nice_nano//zmk-left-qwerty'", message)
        self.assertIn("add a name: line", message)
        self.assertTrue(message.endswith(" (include entry 1)"), message)

    def test_a_refused_name_that_was_written_out_is_not_called_missing(self):
        with self.assertRaisesRegex(ValueError, r"^name: 'a/b' ") as caught:
            build_matrix.expand(buildable(name="a/b"))

        self.assertNotIn("has no name", str(caught.exception))

    def test_shell_metacharacters_are_refused(self):
        cases = [
            ("shield", buildable(shield="x; rm -rf /")),
            ("keymap", buildable(keymap="$(id)")),
            ("name", buildable(name="a`b`")),
            ("extra_conf_files", buildable(extra_conf_files=["a b.conf"])),
            ("extra_conf_files", buildable(extra_conf_files=["a;b.conf"])),
            ("extra_conf_files", buildable(extra_conf_files=["../x.conf"])),
            ("extra_conf_files", buildable(extra_conf_files=["x/../y.conf"])),
            ("extra_conf_files", buildable(extra_conf_files=["/etc/x"])),
            ("extra_conf_files", buildable(extra_conf_files=["a/.."])),
            ("extra_dtc_overlay_files", buildable(extra_dtc_overlay_files=["a/.."])),
            ("extra_dtc_overlay_files", buildable(extra_dtc_overlay_files=["a b.overlay"])),
            ("extra_dtc_overlay_files", buildable(extra_dtc_overlay_files=["../x.overlay"])),
            ("extra_dtc_overlay_files", buildable(extra_dtc_overlay_files=["/etc/x"])),
            ("board", buildable(board="nice_nano; id")),
            ("snippet", buildable(snippet="a b")),
            ("format", buildable(format="uf2\nx")),
            ("shield", buildable(shield="a\x1fb")),
            ("shield", buildable(shield="a  b")),
            ("keymap", buildable(keymap="qwerty\n")),
            (
                "extra_conf_files",
                buildable(builds=[{"shield": "a", "extra_conf_files": ["$HOME.conf"]}]),
            ),
        ]
        for key, config in cases:
            with self.subTest(key=key, entry=config["include"][0]):
                with self.assertRaisesRegex(ValueError, rf"^{key}\b"):
                    build_matrix.expand(config)

    def test_names_cannot_leave_the_output_folder(self):
        cases = [
            ("name", buildable(name="../../x")),
            ("name", buildable(name="a/b")),
            ("name", buildable(name="..")),
            ("keymap", buildable(keymap="..")),
            ("keymap", buildable(keymap="a.b")),
            ("keymap", buildable(keymap="a/b")),
        ]
        for key, config in cases:
            with self.subTest(key=key, entry=config["include"][0]):
                with self.assertRaisesRegex(ValueError, rf"^{key}\b"):
                    build_matrix.expand(config)

    def test_values_cannot_start_with_a_dash(self):
        cases = [
            ("keymap", buildable(keymap="-rf")),
            ("name", buildable(name="-x")),
            ("board", buildable(board="-b")),
            ("shield", buildable(shield="a -b")),
            ("shield", buildable(shield="-a")),
            ("format", buildable(format="-f")),
            ("snippet", buildable(snippet="-s")),
            ("extra_conf_files", buildable(extra_conf_files=["-x.conf"])),
            ("extra_dtc_overlay_files", buildable(extra_dtc_overlay_files=["-x.overlay"])),
        ]
        for key, config in cases:
            with self.subTest(key=key, entry=config["include"][0]):
                with self.assertRaisesRegex(ValueError, rf"^{key}\b"):
                    build_matrix.expand(config)

    def test_values_cannot_start_with_a_dot_a_slash_or_an_at_sign(self):
        cases = [
            ("extra_conf_files", buildable(extra_conf_files=["./a.conf"])),
            ("extra_conf_files", buildable(extra_conf_files=[".a.conf"])),
            ("extra_dtc_overlay_files", buildable(extra_dtc_overlay_files=["./a.overlay"])),
            ("extra_dtc_overlay_files", buildable(extra_dtc_overlay_files=[".a.overlay"])),
            ("board", buildable(board="@x")),
            ("board", buildable(board="/x")),
            ("board", buildable(board=".x")),
            ("name", buildable(name=".x")),
            ("keymap", buildable(keymap="/x")),
            ("format", buildable(format="@f")),
            ("snippet", buildable(snippet=".s")),
            ("shield", buildable(shield="a .b")),
            ("shield", buildable(shield="@a")),
        ]
        for key, config in cases:
            with self.subTest(key=key, entry=config["include"][0]):
                with self.assertRaisesRegex(ValueError, rf"^{key}\b"):
                    build_matrix.expand(config)

    def test_board_cannot_hold_a_parent_folder_part(self):
        cases = [
            buildable(board="a/../b//zmk"),
            buildable(board="a/.."),
            buildable(builds=[{"shield": "a", "board": "a/../b//zmk"}]),
        ]
        for config in cases:
            with self.subTest(entry=config["include"][0]):
                with self.assertRaisesRegex(ValueError, r"^board: .*'\.\.'"):
                    build_matrix.expand(config)

    def test_dots_inside_a_board_part_are_accepted(self):
        groups = build_matrix.expand(buildable(board="a..b/c.d//zmk"))

        self.assertEqual([g["board"] for g in groups], ["a..b/c.d//zmk"])

    def test_empty_extra_file_names_are_refused(self):
        for key in ("extra_conf_files", "extra_dtc_overlay_files"):
            cases = [
                buildable(**{key: ""}),
                buildable(**{key: ["a.conf", ""]}),
                buildable(builds=[{"shield": "a", key: ""}]),
                buildable(builds=[{"shield": "a", key: ["a.conf", ""]}]),
            ]
            for config in cases:
                with self.subTest(key=key, entry=config["include"][0]):
                    with self.assertRaisesRegex(ValueError, rf"^{key}: "):
                        build_matrix.expand(config)

    def test_missing_or_empty_extra_file_list_means_no_files(self):
        groups = build_matrix.expand(
            buildable(
                extra_conf_files=[],
                builds=[{"shield": "a", "extra_dtc_overlay_files": []}, {"shield": "b"}],
            )
        )

        self.assertEqual(
            [(g["extra_conf_files"], g["extra_dtc_overlay_files"]) for g in groups],
            [("", ""), ("", "")],
        )

    def test_a_snippet_of_two_words_is_refused(self):
        with self.assertRaisesRegex(ValueError, r"^snippet: "):
            build_matrix.expand(buildable(snippet="studio-rpc-usb-uart zmk-usb-logging"))

    def test_dashes_inside_values_are_accepted(self):
        groups = build_matrix.expand(
            buildable(
                name="a-b", shield="left-half extra-shield", keymap="colemak-dh",
                extra_conf_files="sub-dir/a-b.conf",
            )
        )

        self.assertEqual(
            [(g["name"], g["shield"], g["keymap"], g["extra_conf_files"]) for g in groups],
            [("a-b", "left-half extra-shield", "colemak-dh", "sub-dir/a-b.conf")],
        )

    def test_board_revision_is_accepted(self):
        groups = build_matrix.expand(buildable(board="nice_nano@2.0.0//zmk"))

        self.assertEqual([g["board"] for g in groups], ["nice_nano@2.0.0//zmk"])

    def test_non_string_values_are_refused(self):
        cases = [
            ("board", buildable(board=5)),
            ("shield", buildable(shield=["a", 3])),
            ("name", buildable(name=None)),
            ("format", buildable(format=None)),
            ("snippet", buildable(snippet=["a"])),
            ("extra_conf_files", buildable(extra_conf_files=["a.conf", 7])),
            ("extra_dtc_overlay_files", buildable(extra_dtc_overlay_files={"a": 1})),
        ]
        for key, config in cases:
            with self.subTest(key=key, entry=config["include"][0]):
                with self.assertRaisesRegex(ValueError, rf"^{key}\b"):
                    build_matrix.expand(config)

    def test_keymaps_that_yaml_did_not_read_as_text_are_refused(self):
        # Unquoted no, null, yes, 010 and 2026-12-25 in a YAML keymap list.
        for value in (False, None, True, 8, datetime.date(2026, 12, 25)):
            cases = [
                buildable(keymap=[value]),
                buildable(keymap=["qwerty", value]),
                buildable(builds=[{"shield": "charybdis_left_bt", "keymap": [value]}]),
            ]
            if value is not None:
                cases.append(buildable(keymap=value))
            for config in cases:
                with self.subTest(value=value, entry=config["include"][0]):
                    with self.assertRaisesRegex(
                        ValueError,
                        r"^keymap: .* is not text; put it in quotes \(include entry 1\)$",
                    ) as caught:
                        build_matrix.expand(config)
                    self.assertIn(repr(value), str(caught.exception))

    def test_values_yaml_misread_are_told_to_use_quotes(self):
        cases = [
            ("board", buildable(board=5)),
            ("shield", buildable(shield=["a", 3])),
            ("name", buildable(name=None)),
            ("format", buildable(format=1.5)),
            ("snippet", buildable(snippet=True)),
            ("extra_conf_files", buildable(extra_conf_files=["a.conf", 7])),
            ("extra_dtc_overlay_files", buildable(extra_dtc_overlay_files=False)),
            ("keymap", buildable(keymap=datetime.datetime(2026, 12, 25, 10, 30))),
        ]
        for key, config in cases:
            with self.subTest(key=key, entry=config["include"][0]):
                with self.assertRaisesRegex(
                    ValueError, rf"^{key}: .* is not text; put it in quotes \(include entry 1\)$"
                ):
                    build_matrix.expand(config)

    def test_lists_and_mappings_are_told_to_be_text(self):
        cases = [
            ("board", buildable(board=[["nice_nano"]])),
            ("shield", buildable(shield=[{"a": 1}])),
            ("name", buildable(name=["bt"])),
            ("format", buildable(format={"a": 1})),
            ("snippet", buildable(snippet=["a"])),
            ("keymap", buildable(keymap=[["qwerty"]])),
            ("extra_conf_files", buildable(extra_conf_files=[["a.conf"]])),
            ("extra_dtc_overlay_files", buildable(extra_dtc_overlay_files={"a": 1})),
        ]
        for key, config in cases:
            with self.subTest(key=key, entry=config["include"][0]):
                with self.assertRaisesRegex(
                    ValueError, rf"^{key}: .* must be text \(include entry 1\)$"
                ) as caught:
                    build_matrix.expand(config)
                self.assertNotIn("quotes", str(caught.exception))

    def test_errors_say_which_include_entry(self):
        good = buildable()["include"][0]
        cases = [
            ("keymap", {**good, "keymap": ["qwerty", False]}),
            ("shield", {**good, "shield": "x; id"}),
            ("board", {**good, "board": "a/../b"}),
            ("extra_conf_files", {**good, "extra_conf_files": ["x/../y.conf"]}),
            ("builds", {**good, "builds": "charybdis_left_bt"}),
            ("builds", {**good, "builds": ["charybdis_left_bt"]}),
            ("name", {"board": "nice_nano//zmk", "shield": "left", "keymap": "qwerty"}),
            ("include", "bt"),
        ]
        for key, bad in cases:
            with self.subTest(key=key, entry=bad):
                with self.assertRaisesRegex(ValueError, rf"^{key}: .* \(include entry 2\)$"):
                    build_matrix.expand({"include": [good, bad]})

        with self.assertRaises(ValueError) as caught:
            build_matrix.expand({"include": [good, {**good, "keymap": [False]}]})
        self.assertEqual(
            str(caught.exception),
            "keymap: False is not text; put it in quotes (include entry 2)",
        )

    def test_errors_about_the_whole_file_name_no_entry(self):
        for config in (None, {"include": None}, {"include": {"name": "bt"}}):
            with self.subTest(config=config):
                with self.assertRaises(ValueError) as caught:
                    build_matrix.expand(config)
                self.assertNotIn("include entry", str(caught.exception))

    def test_empty_keymap_text_is_refused(self):
        with self.assertRaisesRegex(ValueError, r"^keymap\b"):
            build_matrix.expand(buildable(keymap=""))

    def test_keymap_without_a_value_counts_as_missing(self):
        reset = one_entry(
            name="settings_reset", board="nice_nano//zmk", shield="settings_reset", keymap=None
        )

        self.assertEqual(
            build_matrix.expand(reset), [group("settings_reset", None, name="settings_reset")]
        )
        self.assertEqual(build_matrix.expand(buildable(keymap=None)), [])

    def test_empty_keymap_list_builds_nothing(self):
        reset = one_entry(
            name="settings_reset", board="nice_nano//zmk", shield="settings_reset", keymap=[]
        )

        self.assertEqual(build_matrix.expand(reset), [])

    def test_non_dict_config_is_refused(self):
        cases = [
            None,
            [],
            "include",
            {"include": None},
            {"include": "bt"},
            {"include": {"name": "bt"}},
            {"include": ["bt"]},
            buildable(builds="charybdis_left_bt"),
            buildable(builds=["charybdis_left_bt"]),
            buildable(builds={"shield": "charybdis_left_bt"}),
        ]
        for config in cases:
            with self.subTest(config=config):
                with self.assertRaises(ValueError):
                    build_matrix.expand(config)

    def test_config_without_include_has_no_builds(self):
        self.assertEqual(build_matrix.expand({"board": ["nice_nano//zmk"]}), [])


class ReleaseGroupTests(unittest.TestCase):
    def test_release_groups_are_unique_name_keymap_pairs(self):
        groups = build_matrix.expand(
            {
                "include": [
                    {"name": "settings_reset", "board": "nice_nano//zmk", "shield": "settings_reset"},
                    {
                        "name": "bt",
                        "board": "nice_nano//zmk",
                        "shield": ["charybdis_left_bt", "charybdis_right_bt"],
                        "keymap": ["qwerty", "canary"],
                    },
                ]
            }
        )

        self.assertEqual(
            build_matrix.release_groups(groups),
            [
                {
                    "name": "settings_reset",
                    "keymap": None,
                    "pattern": "charybdis-settings_reset-*",
                },
                {"name": "bt", "keymap": "qwerty", "pattern": "charybdis-bt-*-qwerty"},
                {"name": "bt", "keymap": "canary", "pattern": "charybdis-bt-*-canary"},
            ],
        )


class FormatLinesTests(unittest.TestCase):
    def test_format_lines_fields_and_separator(self):
        groups = DEFAULT_GROUPS + [group("settings_reset", None, name="settings_reset")]

        lines = build_matrix.format_lines(groups)

        self.assertTrue(lines.endswith("\n"))
        rows = [line.split("\x1f") for line in lines.splitlines()]
        self.assertEqual(
            rows,
            [
                [
                    "dongle_prospector_nano_no_sensor",
                    "nice_nano//zmk",
                    "charybdis_left_dongle",
                    "charybdis_left_dongle",
                    "colemak_dh",
                    "",
                    "",
                ],
                [
                    "dongle_prospector_nano_no_sensor",
                    "nice_nano//zmk",
                    "charybdis_right_dongle",
                    "charybdis_right_dongle",
                    "colemak_dh",
                    "",
                    "",
                ],
                [
                    "dongle_prospector_nano_no_sensor",
                    "nice_nano//zmk",
                    "charybdis_dongle prospector_adapter",
                    "charybdis_dongle",
                    "colemak_dh",
                    ";".join(PROSPECTOR_CONF_FILES),
                    ";".join(PROSPECTOR_OVERLAY_FILES),
                ],
                ["settings_reset", "nice_nano//zmk", "settings_reset", "settings_reset", "", "", ""],
            ],
        )
        self.assertEqual(lines.count("\n"), 4)
        self.assertEqual(build_matrix.format_lines([]), "")

    @unittest.skipUnless(shutil.which("bash"), "needs bash")
    def test_bash_read_gets_every_field_back(self):
        groups = [
            group("settings_reset", None, name="settings_reset"),
            group("charybdis_left_dongle"),
            DEFAULT_GROUPS[2],
        ]
        script = (
            "while IFS=$'\\x1f' read -r a b c d e f g; do\n"
            "  printf '%s|%s|%s|%s|%s|%s|%s\\n' \"$a\" \"$b\" \"$c\" \"$d\" \"$e\" \"$f\" \"$g\"\n"
            "done\n"
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "read_lines.sh"
            path.write_text(script, encoding="utf-8")
            done = subprocess.run(
                ["bash", str(path)],
                input=build_matrix.format_lines(groups),
                capture_output=True,
                text=True,
            )

        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(
            [line.split("|") for line in done.stdout.splitlines()],
            [
                ["settings_reset", "nice_nano//zmk", "settings_reset", "settings_reset", "", "", ""],
                [
                    "dongle_prospector_nano_no_sensor",
                    "nice_nano//zmk",
                    "charybdis_left_dongle",
                    "charybdis_left_dongle",
                    "colemak_dh",
                    "",
                    "",
                ],
                [
                    "dongle_prospector_nano_no_sensor",
                    "nice_nano//zmk",
                    "charybdis_dongle prospector_adapter",
                    "charybdis_dongle",
                    "colemak_dh",
                    ";".join(PROSPECTOR_CONF_FILES),
                    ";".join(PROSPECTOR_OVERLAY_FILES),
                ],
            ],
        )


class MainTests(unittest.TestCase):
    def run_main(self, argv, environ=None):
        stdout, stderr = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, environ or {}):
            if environ is None:
                os.environ.pop("GITHUB_OUTPUT", None)
            with redirect_stdout(stdout), redirect_stderr(stderr):
                status = build_matrix.main(argv)
        return status, stdout.getvalue(), stderr.getvalue()

    def test_default_file_is_build_yaml_at_the_repository_root(self):
        self.assertEqual(build_matrix.DEFAULT_FILE, ROOT / "build.yaml")

    @unittest.skipUnless(HAVE_YAML, "needs PyYAML")
    def test_main_lines_reads_a_yaml_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "build.yaml"
            path.write_text(DEFAULT_YAML, encoding="utf-8")

            status, stdout, stderr = self.run_main(["--file", str(path), "--format", "lines"])

        self.assertEqual((status, stderr), (0, ""))
        self.assertEqual(stdout, build_matrix.format_lines(DEFAULT_GROUPS))
        self.assertEqual(len(stdout.splitlines()), 3)

    @unittest.skipUnless(HAVE_YAML, "needs PyYAML")
    def test_main_reports_a_missing_or_malformed_file(self):
        with tempfile.TemporaryDirectory() as folder:
            missing = Path(folder) / "missing.yaml"
            malformed = Path(folder) / "malformed.yaml"
            malformed.write_text("include: [unclosed\n", encoding="utf-8")

            for path in (missing, malformed):
                with self.subTest(path=path.name):
                    status, stdout, stderr = self.run_main(
                        ["--file", str(path), "--format", "lines"]
                    )

                    self.assertEqual((status, stdout), (1, ""))
                    self.assertTrue(stderr.startswith("build_matrix: "), stderr)
                    self.assertNotIn("Traceback", stderr)

    @unittest.skipUnless(HAVE_YAML, "needs PyYAML")
    def test_main_refuses_an_unquoted_keymap_yaml_reads_as_false(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "build.yaml"
            path.write_text(
                DEFAULT_YAML.replace("- colemak_dh", "- no"), encoding="utf-8"
            )

            status, stdout, stderr = self.run_main(["--file", str(path), "--format", "lines"])

        self.assertEqual((status, stdout), (1, ""))
        self.assertEqual(
            stderr,
            "build_matrix: keymap: False is not text; put it in quotes (include entry 1)\n",
        )

    def test_main_explains_a_missing_pyyaml(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "build.yaml"
            path.write_text(DEFAULT_YAML, encoding="utf-8")
            with mock.patch.dict(sys.modules, {"yaml": None}):
                status, stdout, stderr = self.run_main(
                    ["--file", str(path), "--format", "lines"]
                )

        self.assertEqual((status, stdout), (1, ""))
        self.assertTrue(stderr.startswith("build_matrix: PyYAML is needed to read "), stderr)
        self.assertIn(str(path), stderr)
        self.assertIn("the local build and the GitHub build run inside an image", stderr)
        self.assertNotIn("Traceback", stderr)

    def test_main_json_prints_groups_and_release_groups(self):
        with mock.patch.object(build_matrix, "load_config", return_value=default_config()):
            status, stdout, _ = self.run_main(["--format", "json"])

        self.assertEqual(status, 0)
        self.assertEqual(
            json.loads(stdout),
            {
                "groups": DEFAULT_GROUPS,
                "release_groups": [
                    {
                        "name": "dongle_prospector_nano_no_sensor",
                        "keymap": "colemak_dh",
                        "pattern": "charybdis-dongle_prospector_nano_no_sensor-*-colemak_dh",
                    }
                ],
            },
        )
        self.assertIn('\n  "groups": [\n', stdout)

    def test_main_reports_a_refused_value_and_returns_1(self):
        config = buildable(shield="x; rm -rf /")
        with mock.patch.object(build_matrix, "load_config", return_value=config):
            status, stdout, stderr = self.run_main(["--format", "lines"])

        self.assertEqual((status, stdout), (1, ""))
        self.assertTrue(stderr.startswith("build_matrix: shield"), stderr)

    def test_main_github_appends_compact_json_outputs(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "github_output"
            output.write_text("earlier=1\n", encoding="utf-8")
            with mock.patch.object(build_matrix, "load_config", return_value=default_config()):
                status, stdout, _ = self.run_main(
                    ["--format", "github"], {"GITHUB_OUTPUT": str(output)}
                )
            written = output.read_text(encoding="utf-8").splitlines()

        release = build_matrix.release_groups(DEFAULT_GROUPS)
        self.assertEqual(status, 0)
        self.assertEqual(
            written,
            [
                "earlier=1",
                "groups=" + json.dumps(DEFAULT_GROUPS, separators=(",", ":")),
                "release-groups=" + json.dumps(release, separators=(",", ":")),
            ],
        )
        self.assertEqual(
            stdout,
            "Build Matrix:\n"
            + json.dumps(DEFAULT_GROUPS, indent=2)
            + "\nRelease Groups:\n"
            + json.dumps(release, indent=2)
            + "\n",
        )

    def test_main_github_without_env_returns_2(self):
        with mock.patch.object(build_matrix, "load_config", return_value=default_config()):
            status, stdout, stderr = self.run_main(["--format", "github"])

        self.assertEqual((status, stdout), (2, ""))
        self.assertIn("GITHUB_OUTPUT", stderr)

    def test_main_github_with_an_empty_env_value_returns_2(self):
        with mock.patch.object(build_matrix, "load_config", return_value=default_config()):
            status, stdout, stderr = self.run_main(
                ["--format", "github"], {"GITHUB_OUTPUT": ""}
            )

        self.assertEqual((status, stdout), (2, ""))
        self.assertIn("GITHUB_OUTPUT", stderr)


if __name__ == "__main__":
    unittest.main()
