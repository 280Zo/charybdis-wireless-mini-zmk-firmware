from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import pty
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build_options import menu, model
from build_options.render import render_build_yaml
from theme_editor.operator_theme_terminal import Terminal

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts/configure-build.py"
SPEC = importlib.util.spec_from_file_location("configure_build_public", SCRIPT)
ui = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = ui
SPEC.loader.exec_module(ui)

KEYMAPS = ["canary", "colemak_dh", "focal", "graphite", "qwerty"]
DEFAULT_SUMMARY = (
    "Prospector dongle (nice_nano, no sensor): operator, theme synthwave,"
    " features diagnostics, keyboard_knight, hidden_extra: colemak_dh"
)
CHECK_FAILED = (
    "build.yaml does not match build-options.json;"
    " run python3 scripts/configure-build.py --from-file\n"
)
NO_TERMINAL = "configure-build: no terminal; use --from-file, --check or --show\n"
OVERWRITE = "build.yaml was edited by hand. Overwrite it? [y/N]"
MAIN = "What to build"
SAVE = "Save and write build.yaml"
QUIT = "Quit without saving"
BACK = object()
DOWN = b"\x1b[B"


def prospector(**changes):
    return {**model.default_options()["setups"][0], **changes}


def options_with(*setups, settings_reset=False):
    return {**model.default_options(), "settings_reset": settings_reset, "setups": list(setups)}


class Scripted(Terminal):
    """Answers each menu with the one row that starts with the next scripted text."""

    def __init__(self, *answers):
        super().__init__(io.StringIO(), io.StringIO())
        self.answers = list(answers)
        self.menus = []

    def _next(self):
        answer = self.answers.pop(0)
        while callable(answer):
            answer()
            answer = self.answers.pop(0)
        return answer

    def choose(self, title, options):
        self.menus.append((title, list(options)))
        answer = self._next()
        if answer is BACK:
            return None
        matches = [i for i, option in enumerate(options) if option.startswith(answer)]
        if len(matches) != 1:
            raise AssertionError(f"{answer!r} does not pick one row of {title!r}: {options}")
        return matches[0]

    def prompt(self, label):
        print(label, end="", file=self.output)
        return self._next()

    def rows(self, title):
        """The rows of every menu shown under a title that starts with `title`."""
        return [rows for shown, rows in self.menus if shown.startswith(title)]


class TemporaryRepoTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        (self.root / "config/keymaps").mkdir(parents=True)
        for name in KEYMAPS:
            (self.root / f"config/keymaps/{name}.keymap").touch()
        self.options = self.root / "build-options.json"
        self.build_yaml = self.root / "build.yaml"
        patch = mock.patch.object(ui, "REPO_ROOT", self.root)
        patch.start()
        self.addCleanup(patch.stop)
        self.write(model.default_options())

    def write(self, options):
        """Both files, agreeing with each other."""
        self.options.write_text(json.dumps(options, indent=2) + "\n", encoding="utf-8")
        self.build_yaml.write_text(render_build_yaml(options), encoding="utf-8")

    def saved(self):
        return json.loads(self.options.read_text(encoding="utf-8"))

    def tree(self):
        return {
            str(path.relative_to(self.root)): (
                os.readlink(path) if path.is_symlink() else path.read_bytes()
            )
            for path in self.root.rglob("*")
            if path.is_symlink() or path.is_file()
        }

    def run_main(self, *args, terminal=None):
        out, err = io.StringIO(), io.StringIO()
        paths = ["--options", str(self.options), "--build-yaml", str(self.build_yaml)]
        with redirect_stdout(out), redirect_stderr(err):
            code = ui.main([*args, *paths], terminal=terminal)
        return code, out.getvalue(), err.getvalue()

    def run_menus(self, *answers):
        terminal = Scripted(*answers)
        code, out, err = self.run_main(terminal=terminal)
        self.assertEqual(terminal.answers, [], "the script was not used up")
        return code, terminal, out + terminal.output.getvalue(), err

    def assertFilesAgree(self):
        self.assertEqual(self.run_main("--check"), (0, mock.ANY, ""))


class MenuTests(unittest.TestCase):
    def test_choose_marks_the_current_row_and_returns_the_index(self):
        output = io.StringIO()
        terminal = Terminal(io.StringIO("2\n"), output)
        self.assertEqual(menu.choose("Theme", ["ember", "glacier", "github"], 2, terminal), 1)
        self.assertEqual(
            output.getvalue().splitlines()[:4],
            ["Theme", " 1. ember", " 2. glacier", " 3. github (current)"],
        )

    def test_choose_returns_none_when_the_user_backs_out(self):
        terminal = Terminal(io.StringIO("q\n"), io.StringIO())
        self.assertIsNone(menu.choose("Theme", ["ember", "glacier"], 0, terminal))

    def test_choose_cleans_text_that_came_from_a_file(self):
        terminal = Scripted("ok")
        menu.choose("Keymaps\x1b[2J", ["ok", "bad\x1b[31m\nname"], None, terminal)
        self.assertEqual(terminal.menus, [("Keymaps?[2J", ["ok", "bad?[31m?name"])])

    def test_choose_many_toggles_rows_until_done(self):
        output = io.StringIO()
        terminal = Terminal(io.StringIO("1\n3\n4\n"), output)
        self.assertEqual(menu.choose_many("Keymaps", ["a", "b", "c"], {0, 1}, terminal), {1, 2})
        lines = output.getvalue().splitlines()
        self.assertEqual(lines[1:5], [" 1. [x] a", " 2. [x] b", " 3. [ ] c", " 4. Done"])
        self.assertIn(" 1. [ ] a", lines[5:])
        self.assertIn(" 3. [x] c", lines[10:])

    def test_choose_many_returns_none_when_the_user_backs_out(self):
        terminal = Terminal(io.StringIO("1\nq\n"), io.StringIO())
        selected = {0}
        self.assertIsNone(menu.choose_many("Keymaps", ["a", "b"], selected, terminal))
        self.assertEqual(selected, {0})

    def test_choose_many_keeps_a_row_and_the_row_it_needs_together(self):
        terminal = Scripted("[ ] extra", "[x] base", "[ ] base", "Done")
        result = menu.choose_many("Features", ["base", "extra"], set(), terminal, needs={1: 0})
        self.assertEqual(result, {0})
        self.assertEqual(
            [rows[:2] for _, rows in terminal.menus],
            [
                ["[ ] base", "[ ] extra"],
                ["[x] base", "[x] extra"],
                ["[ ] base", "[ ] extra"],
                ["[x] base", "[ ] extra"],
            ],
        )


class CommandLineTests(TemporaryRepoTests):
    def test_from_file_writes_the_rendered_yaml(self):
        options = options_with(
            {"kind": "bt", "keymaps": ["qwerty", "canary"]},
            prospector(layout="radii", theme="blue"),
            settings_reset=True,
        )
        self.write(options)
        self.build_yaml.write_text("# edited by hand\n", encoding="utf-8")
        before = self.tree()
        self.assertEqual(self.run_main("--from-file"), (0, "Wrote build.yaml\n", ""))
        self.assertEqual(
            self.tree(), {**before, "build.yaml": render_build_yaml(options).encode()}
        )

    def test_from_file_creates_a_missing_build_yaml(self):
        self.build_yaml.unlink()
        self.assertEqual(self.run_main("--from-file")[0], 0)
        self.assertEqual(
            self.build_yaml.read_text(encoding="utf-8"),
            render_build_yaml(model.default_options()),
        )

    def test_from_file_needs_the_options_file(self):
        self.options.unlink()
        before = self.tree()
        code, out, err = self.run_main("--from-file")
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("configure-build: build-options.json: cannot read"), err)
        self.assertEqual(self.tree(), before)

    def test_check_passes_on_the_repository_files(self):
        files = [REPO / "build-options.json", REPO / "build.yaml"]
        before = [(path.read_bytes(), path.stat().st_mtime_ns) for path in files]
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.object(ui, "REPO_ROOT", REPO),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            self.assertEqual(ui.main(["--check"]), 0, err.getvalue())
        self.assertEqual(out.getvalue(), "build.yaml matches build-options.json\n")
        self.assertEqual(
            [(path.read_bytes(), path.stat().st_mtime_ns) for path in files], before
        )

    def test_check_fails_after_a_hand_edit(self):
        with self.build_yaml.open("a", encoding="utf-8") as stream:
            stream.write("# mine\n")
        before = self.tree()
        self.assertEqual(self.run_main("--check"), (1, "", CHECK_FAILED))
        self.assertEqual(self.tree(), before)

    def test_check_fails_when_build_yaml_is_missing(self):
        self.build_yaml.unlink()
        before = self.tree()
        self.assertEqual(self.run_main("--check"), (1, "", CHECK_FAILED))
        self.assertEqual(self.tree(), before)

    def test_show_prints_the_default_summary(self):
        before = self.tree()
        self.assertEqual(
            self.run_main("--show"),
            (0, DEFAULT_SUMMARY + "\nSettings reset firmware: off\n", ""),
        )
        self.assertEqual(self.tree(), before)

    def test_show_describes_every_kind_of_setup(self):
        self.write(
            options_with(
                {"kind": "bt", "keymaps": ["qwerty", "canary"]},
                {"kind": "dongle", "keymaps": ["focal"]},
                prospector(sensor="apds9960", sensor_scl="d21", texture="hatch", features=[]),
                prospector(dongle_board="xiao_ble", layout="radii", theme="red"),
                prospector(sensor="apds9960", dongle_board="xiao_ble", layout="field", theme=None),
                settings_reset=True,
            )
        )
        code, out, err = self.run_main("--show")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(
            out.splitlines(),
            [
                "Bluetooth split: qwerty, canary",
                "Dongle: focal",
                "Prospector dongle (nice_nano, sensor on D21): operator, theme synthwave,"
                " texture hatch, features none: colemak_dh",
                "Prospector dongle (xiao_ble, no sensor): radii, theme red,"
                " features diagnostics, keyboard_knight, hidden_extra: colemak_dh",
                "Prospector dongle (xiao_ble, sensor): field,"
                " features diagnostics, keyboard_knight, hidden_extra: colemak_dh",
                "Settings reset firmware: on",
            ],
        )

    def test_invalid_options_file_returns_2_and_writes_nothing(self):
        def changed(**changes):
            return {**model.default_options(), **changes}

        cases = {
            "wrong type": (changed(settings_reset="yes"), "settings_reset:"),
            "wrong version type": (changed(version="1"), "version:"),
            "unknown key": (changed(setups=[prospector(colour="red")]), "setups[0]:"),
            "unknown top key": (changed(extra=1), "options:"),
            "broken combination": (
                changed(setups=[prospector(layout="classic")]),
                "setups[0].theme:",
            ),
            "wiring on xiao": (
                changed(setups=[prospector(dongle_board="xiao_ble", sensor_scl="d15")]),
                "setups[0].sensor_scl:",
            ),
            "unknown keymap": (
                changed(setups=[{"kind": "bt", "keymaps": ["dvorak"]}]),
                "setups[0].keymaps:",
            ),
        }
        for name, (options, field) in cases.items():
            for mode in ("--from-file", "--check", "--show", None):
                with self.subTest(name, mode=mode):
                    self.options.write_text(json.dumps(options), encoding="utf-8")
                    self.build_yaml.write_text("# stale\n", encoding="utf-8")
                    before = self.tree()
                    if mode is None:
                        code, out, err = self.run_main(terminal=Scripted())
                    else:
                        code, out, err = self.run_main(mode)
                    self.assertEqual((code, out), (2, ""))
                    self.assertTrue(err.startswith(f"configure-build: {field}"), err)
                    self.assertEqual(err.count("\n"), 1)
                    self.assertEqual(self.tree(), before)

    def test_options_file_that_is_not_json_returns_2(self):
        self.options.write_text("{not json", encoding="utf-8")
        before = self.tree()
        code, out, err = self.run_main("--from-file")
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("configure-build: build-options.json: invalid JSON"))
        self.assertEqual(self.tree(), before)

    def test_modes_are_mutually_exclusive(self):
        for pair in (("--check", "--show"), ("--from-file", "--check"), ("--show", "--from-file")):
            with self.subTest(pair), self.assertRaises(SystemExit) as caught:
                self.run_main(*pair)
            self.assertEqual(caught.exception.code, 2)

    def test_interactive_without_a_terminal_returns_2(self):
        before = self.tree()
        with mock.patch.object(sys, "stdin", io.StringIO("4\n5\n")):
            self.assertEqual(self.run_main(), (2, "", NO_TERMINAL))
        self.assertEqual(self.tree(), before)

    def test_script_with_piped_input_stops_and_writes_nothing(self):
        before = self.tree()
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                str(SCRIPT),
                "--options",
                str(self.options),
                "--build-yaml",
                str(self.build_yaml),
            ],
            input="4\n5\n",
            capture_output=True,
            text=True,
            cwd=self.root,
            timeout=30,
        )
        self.assertEqual(
            (result.returncode, result.stdout, result.stderr), (2, "", NO_TERMINAL)
        )
        self.assertEqual(self.tree(), before)

    def test_script_runs_from_another_folder(self):
        result = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--show", "--options", str(self.options)],
            capture_output=True,
            text=True,
            cwd=self.root,
            timeout=30,
        )
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.stdout.splitlines()[0], DEFAULT_SUMMARY)


class InteractiveTests(TemporaryRepoTests):
    def press(self, steps):
        """Run the menus on a pty, typing each step's keys once its menu is drawn."""
        master, slave = pty.openpty()
        stream = os.fdopen(os.dup(slave), "r")
        self.addCleanup(stream.close)
        self.addCleanup(os.close, slave)
        self.addCleanup(os.close, master)

        class Output(io.StringIO):
            def isatty(self):
                return True

        output, result = Output(), []
        thread = threading.Thread(
            target=lambda: result.append(self.run_main(terminal=Terminal(stream, output))),
            daemon=True,
        )
        thread.start()
        seen = 0
        for title, keys in steps:
            # Each menu discards what was typed before it started, so wait for it.
            deadline = time.monotonic() + 5
            while title not in output.getvalue()[seen:]:
                self.assertLess(time.monotonic(), deadline, f"no menu {title!r}")
                time.sleep(0.005)
            seen = len(output.getvalue())
            os.write(master, keys)
        thread.join(5)
        self.assertFalse(thread.is_alive())
        return (*result[0], output.getvalue())

    def test_interactive_change_theme_and_save(self):
        code, out, err, screen = self.press(
            [
                (MAIN, b"\r"),
                ("Keymaps to build", DOWN * 5 + b"\r"),
                ("Dongle board", b"\r"),
                ("Light sensor", b"\r"),
                ("Screen layout", b"\r"),
                ("Theme", DOWN * 2 + b"\r"),
                ("Texture", b"\r"),
                ("Screen features", DOWN * 3 + b"\r"),
                (MAIN, DOWN * 4 + b"\r"),
            ]
        )
        self.assertEqual((code, out, err), (0, "", ""))
        self.assertTrue(screen.endswith("Wrote build-options.json\nWrote build.yaml\n"))
        expected = options_with(prospector(theme="glacier"))
        self.assertEqual(self.saved(), expected)
        self.assertEqual(self.build_yaml.read_text(encoding="utf-8"), render_build_yaml(expected))
        self.assertIn("operator_theme_glacier.conf", self.build_yaml.read_text(encoding="utf-8"))
        self.assertFilesAgree()

    def test_menus_show_the_current_choices(self):
        code, terminal, _, _ = self.run_menus(
            f"Edit: {DEFAULT_SUMMARY}",
            "Done",
            "nice_nano (current)",
            "No sensor (current)",
            "operator (current)",
            "synthwave (current)",
            "None (current)",
            "Done",
            QUIT,
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            terminal.menus[0],
            (
                MAIN,
                [
                    f"Edit: {DEFAULT_SUMMARY}",
                    "Add a setup",
                    "Remove a setup",
                    "Settings reset firmware: off",
                    SAVE,
                    QUIT,
                ],
            ),
        )
        self.assertEqual(
            [rows for _, rows in terminal.menus[1:-1]],
            [
                ["[ ] canary", "[x] colemak_dh", "[ ] focal", "[ ] graphite", "[ ] qwerty", "Done"],
                ["nice_nano (current)", "xiao_ble"],
                ["No sensor (current)", "APDS9960 sensor"],
                ["operator (current)", "classic", "radii", "field"],
                ["None", "ember", "glacier", "synthwave (current)", "sea_shells", "github"],
                ["None (current)", "dots", "fine_grid", "hatch"],
                [
                    "[x] diagnostics",
                    "[x] keyboard_knight",
                    "[x] hidden_extra (needs keyboard_knight)",
                    "Done",
                ],
            ],
        )

    def test_interactive_quit_writes_nothing(self):
        before = self.tree()
        for last in (QUIT, BACK):
            with self.subTest(last=last):
                code, _, out, err = self.run_menus("Settings reset firmware: off", last)
                self.assertEqual((code, err), (0, ""))
                self.assertIn("Nothing was saved.", out)
                self.assertEqual(self.tree(), before)

    def test_end_of_input_stops_without_writing(self):
        before = self.tree()
        output = io.StringIO()
        code, out, err = self.run_main(terminal=Terminal(io.StringIO("4\n"), output))
        self.assertEqual((code, out, err), (130, "", ""))
        self.assertIn(" 4. Settings reset firmware: on", output.getvalue())
        self.assertTrue(output.getvalue().endswith("Stopped. Nothing was saved.\n"))
        self.assertEqual(self.tree(), before)

    def test_settings_reset_toggles_and_is_saved(self):
        code, terminal, _, _ = self.run_menus(
            "Settings reset firmware: off", "Settings reset firmware: on",
            "Settings reset firmware: off", SAVE,
        )
        self.assertEqual(code, 0)
        self.assertIs(self.saved()["settings_reset"], True)
        self.assertFilesAgree()

    def test_switching_layout_clears_theme_and_texture(self):
        self.write(options_with(prospector(texture="dots")))
        code, terminal, _, _ = self.run_menus(
            "Edit:", "Done", "nice_nano", "No sensor", "classic", "Done", SAVE
        )
        self.assertEqual(code, 0)
        self.assertEqual(terminal.rows("Theme") + terminal.rows("Texture"), [])
        self.assertEqual(
            self.saved(), options_with(prospector(layout="classic", theme=None, texture=None))
        )
        self.assertFilesAgree()

    def test_switching_layout_offers_only_that_layouts_themes(self):
        self.write(options_with(prospector(texture="dots")))
        code, terminal, _, _ = self.run_menus(
            "Edit:", "Done", "nice_nano", "No sensor", "radii", "purple", "Done", SAVE
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            terminal.rows("Theme"), [["None (current)", "blue", "green", "red", "purple"]]
        )
        self.assertEqual(terminal.rows("Texture"), [])
        self.assertEqual(
            self.saved(), options_with(prospector(layout="radii", theme="purple", texture=None))
        )
        self.assertFilesAgree()

    def test_hidden_extra_and_keyboard_knight_stay_consistent(self):
        steps = ("Edit:", "Done", "nice_nano", "No sensor", "operator", "synthwave", "None")
        code, terminal, _, _ = self.run_menus(
            *steps,
            "[x] keyboard_knight",
            "[ ] hidden_extra",
            "[x] hidden_extra",
            "Done",
            SAVE,
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            [[row[:3] for row in rows[:3]] for rows in terminal.rows("Screen features")],
            [
                ["[x]", "[x]", "[x]"],
                ["[x]", "[ ]", "[ ]"],
                ["[x]", "[x]", "[x]"],
                ["[x]", "[x]", "[ ]"],
            ],
        )
        self.assertEqual(self.saved()["setups"][0]["features"], ["diagnostics", "keyboard_knight"])
        self.assertFilesAgree()

        code, _, _, _ = self.run_menus(
            *steps, "[x] diagnostics", "[ ] hidden_extra", "[x] keyboard_knight", "Done", SAVE
        )
        self.assertEqual(code, 0)
        self.assertEqual(self.saved()["setups"][0]["features"], [])
        self.assertFilesAgree()

    def test_add_setup_offers_only_free_kinds(self):
        code, terminal, _, _ = self.run_menus(
            "Add a setup", "Bluetooth split", "[x] qwerty", "[ ] canary", "[ ] qwerty", "Done",
            "Add a setup", "Dongle", "Done",
            "Add a setup", "Prospector dongle", "Done", "nice_nano (current)",
            "APDS9960 sensor", "D15", "operator", "synthwave", "None", "Done",
            SAVE,
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            terminal.rows("Add which kind"),
            [
                ["Bluetooth split", "Dongle", "Prospector dongle"],
                ["Dongle", "Prospector dongle"],
                ["Prospector dongle"],
            ],
        )
        # The first setup is a Prospector dongle on a nice_nano without a sensor.
        self.assertEqual(terminal.rows("Light sensor"), [["APDS9960 sensor"]])
        self.assertEqual(
            self.saved()["setups"],
            [
                prospector(),
                {"kind": "bt", "keymaps": ["qwerty", "canary"]},
                {"kind": "dongle", "keymaps": ["qwerty"]},
                prospector(keymaps=["qwerty"], sensor="apds9960", sensor_scl="d15"),
            ],
        )
        self.assertFilesAgree()

    def test_add_setup_says_when_every_kind_is_taken(self):
        self.write(
            options_with(
                {"kind": "bt", "keymaps": ["focal"]},
                {"kind": "dongle", "keymaps": ["focal"]},
                prospector(),
                prospector(sensor="apds9960", sensor_scl="d15"),
                prospector(dongle_board="xiao_ble"),
                prospector(dongle_board="xiao_ble", sensor="apds9960"),
            )
        )
        code, terminal, out, _ = self.run_menus("Add a setup", QUIT)
        self.assertEqual(code, 0)
        self.assertEqual(terminal.rows("Add which kind"), [])
        self.assertIn("Every kind of setup is already in the list.", out)

    def test_add_prospector_setup_starts_from_the_default_setup(self):
        self.write(options_with({"kind": "bt", "keymaps": ["focal"]}))
        code, terminal, _, _ = self.run_menus(
            "Add a setup", "Prospector dongle", "Done", "nice_nano (current)",
            "No sensor (current)", "operator (current)", "synthwave (current)",
            "None (current)", "Done", SAVE,
        )
        self.assertEqual(code, 0)
        self.assertEqual(terminal.rows("Add which kind"), [["Dongle", "Prospector dongle"]])
        self.assertEqual(
            self.saved()["setups"],
            [{"kind": "bt", "keymaps": ["focal"]}, model.default_setup("prospector")],
        )
        self.assertFilesAgree()

    def test_backing_out_of_adding_adds_nothing(self):
        before = model.default_options()
        code, _, _, _ = self.run_menus(
            "Add a setup", BACK, "Add a setup", "Dongle", BACK, SAVE
        )
        self.assertEqual(code, 0)
        self.assertEqual(self.saved(), before)

    def test_backing_out_of_a_question_keeps_the_setup(self):
        for answers in (
            (BACK,),
            ("[ ] qwerty", "Done", BACK),
            ("[ ] qwerty", "Done", "xiao_ble", "APDS9960 sensor", BACK),
            ("Done", "nice_nano", "No sensor", "radii", "blue", "[x] diagnostics", BACK),
        ):
            with self.subTest(answers=answers):
                code, _, _, _ = self.run_menus("Edit:", *answers, SAVE)
                self.assertEqual(code, 0)
                self.assertEqual(self.saved(), model.default_options())

    def test_keymaps_keep_their_order_and_need_at_least_one(self):
        self.write(options_with({"kind": "bt", "keymaps": ["qwerty", "canary"]}))
        code, terminal, _, _ = self.run_menus(
            "Edit: Bluetooth split: qwerty, canary",
            "[x] canary", "[x] qwerty", "Done",
            "[ ] qwerty", "[ ] focal", "[ ] canary", "Done",
            SAVE,
        )
        self.assertEqual(code, 0)
        self.assertIn("at least one", terminal.menus[4][0])
        self.assertEqual(
            self.saved()["setups"], [{"kind": "bt", "keymaps": ["qwerty", "canary", "focal"]}]
        )
        self.assertEqual(len(terminal.menus), 9, "a bt setup asks only for keymaps")
        self.assertFilesAgree()

    def test_remove_a_setup(self):
        self.write(options_with({"kind": "bt", "keymaps": ["focal"]}, prospector()))
        code, terminal, _, _ = self.run_menus(
            "Remove a setup", BACK, "Remove a setup", "Bluetooth split: focal", SAVE
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            terminal.rows("Remove which setup")[0], ["Bluetooth split: focal", DEFAULT_SUMMARY]
        )
        self.assertEqual(self.saved(), model.default_options())
        self.assertFilesAgree()

    def test_menus_never_leave_nothing_to_build(self):
        code, terminal, out, _ = self.run_menus(
            "Remove a setup", "Prospector dongle",
            "Settings reset firmware: off",
            "Remove a setup", "Prospector dongle",
            "Settings reset firmware: on",
            SAVE,
        )
        self.assertEqual(code, 0)
        self.assertEqual(out.count("nothing to build"), 2)
        self.assertEqual(
            terminal.menus[-1][1],
            ["Add a setup", "Settings reset firmware: on", SAVE, QUIT],
        )
        self.assertEqual(self.saved(), options_with(settings_reset=True))
        self.assertFilesAgree()

    def test_board_and_sensor_never_match_another_setup(self):
        self.write(options_with(prospector(), prospector(dongle_board="xiao_ble")))
        code, terminal, _, _ = self.run_menus(
            "Edit: Prospector dongle (nice_nano", "Done", "xiao_ble", "APDS9960 sensor",
            "operator", "synthwave", "None", "Done", SAVE,
        )
        self.assertEqual(code, 0)
        self.assertEqual(terminal.rows("Dongle board"), [["nice_nano (current)", "xiao_ble"]])
        self.assertEqual(terminal.rows("Light sensor"), [["APDS9960 sensor"]])
        self.assertIn("another setup", terminal.menus[3][0])
        self.assertEqual(
            [model.setup_name(setup) for setup in self.saved()["setups"]],
            ["dongle_prospector_xiao_sensor", "dongle_prospector_xiao_no_sensor"],
        )
        self.assertFilesAgree()

    def test_board_is_not_offered_when_another_setup_uses_all_of_it(self):
        self.write(
            options_with(
                prospector(),
                prospector(dongle_board="xiao_ble"),
                prospector(dongle_board="xiao_ble", sensor="apds9960"),
            )
        )
        code, terminal, _, _ = self.run_menus(
            "Edit: Prospector dongle (nice_nano", "Done", BACK, QUIT
        )
        self.assertEqual(code, 0)
        self.assertEqual(terminal.rows("Dongle board"), [["nice_nano (current)"]])

    def test_save_asks_before_overwriting_a_hand_edit(self):
        self.build_yaml.write_text("# edited by hand\n", encoding="utf-8")
        before = self.tree()
        for answer in ("n", "", "maybe"):
            with self.subTest(answer=answer):
                code, _, out, err = self.run_menus(
                    "Settings reset firmware: off", SAVE, answer, QUIT
                )
                self.assertEqual((code, err), (0, ""))
                self.assertIn(OVERWRITE, out)
                self.assertNotIn("Wrote", out)
                self.assertEqual(self.tree(), before)
        code, _, out, _ = self.run_menus("Settings reset firmware: off", SAVE, " Yes ")
        self.assertEqual(code, 0)
        self.assertIn("Wrote build-options.json\nWrote build.yaml\n", out)
        self.assertIs(self.saved()["settings_reset"], True)
        self.assertFilesAgree()

    def test_save_does_not_ask_when_build_yaml_is_as_generated(self):
        code, _, out, _ = self.run_menus("Settings reset firmware: off", SAVE)
        self.assertEqual(code, 0)
        self.assertNotIn(OVERWRITE, out)
        self.build_yaml.unlink()
        code, _, out, _ = self.run_menus("Settings reset firmware: on", SAVE)
        self.assertEqual(code, 0)
        self.assertNotIn(OVERWRITE, out)
        self.assertFilesAgree()

    def test_missing_options_file_starts_from_the_default(self):
        self.options.unlink()
        self.build_yaml.unlink()
        code, terminal, _, _ = self.run_menus(SAVE)
        self.assertEqual(code, 0)
        self.assertEqual(terminal.menus[0][1][0], f"Edit: {DEFAULT_SUMMARY}")
        self.assertEqual(self.saved(), model.default_options())
        self.assertFilesAgree()

    def test_save_refuses_symlink_targets(self):
        elsewhere = self.root / "elsewhere"

        def link(path):
            elsewhere.write_bytes(path.read_bytes())
            path.unlink()
            path.symlink_to(elsewhere)

        for path in (self.build_yaml, self.options):
            with self.subTest(path.name):
                self.write(model.default_options())
                contents = (self.options.read_bytes(), self.build_yaml.read_bytes())
                # The link appears while the menus are open, after the file was read.
                terminal = Scripted(
                    "Settings reset firmware: off", lambda: link(path), SAVE
                )
                code, out, err = self.run_main(terminal=terminal)
                self.assertEqual((code, out), (2, ""))
                self.assertEqual(
                    err, f"configure-build: {path.name}: is a symlink; nothing written\n"
                )
                self.assertTrue(path.is_symlink())
                self.assertEqual(
                    (self.options.read_bytes(), self.build_yaml.read_bytes()), contents
                )
                self.assertEqual(len(self.tree()), len(KEYMAPS) + 3)
                path.unlink()

    def test_save_checks_the_menu_result_before_writing(self):
        # The menus cannot produce this; whatever they return is checked anyway.
        unknown = options_with({"kind": "bt", "keymaps": ["dvorak"]})
        before = self.tree()
        with mock.patch.object(ui, "run_menus", return_value=unknown):
            code, out, err = self.run_main(terminal=Scripted())
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("configure-build: setups[0].keymaps:"), err)
        self.assertEqual(self.tree(), before)

    def test_save_refuses_a_build_yaml_that_is_not_a_file(self):
        self.build_yaml.unlink()
        self.build_yaml.mkdir()
        before = self.tree()
        code, out, err = self.run_main(
            terminal=Scripted("Settings reset firmware: off", SAVE)
        )
        self.assertEqual(
            (code, out, err),
            (2, "", "configure-build: build.yaml: is not a file; nothing written\n"),
        )
        self.assertEqual(self.tree(), before)

    def test_from_file_refuses_a_symlinked_build_yaml(self):
        elsewhere = self.root / "elsewhere"
        elsewhere.write_text("# not ours\n", encoding="utf-8")
        self.build_yaml.unlink()
        self.build_yaml.symlink_to(elsewhere)
        before = self.tree()
        self.assertEqual(
            self.run_main("--from-file"),
            (2, "", "configure-build: build.yaml: is a symlink; nothing written\n"),
        )
        self.assertEqual(self.tree(), before)

    def test_oddly_named_keymap_files_are_not_offered(self):
        for name in ("my keymap", "esc\x1b[31m", "-rf", "tab\there"):
            (self.root / f"config/keymaps/{name}.keymap").touch()
        code, terminal, out, _ = self.run_menus("Edit:", BACK, QUIT)
        self.assertEqual(code, 0)
        self.assertEqual(
            terminal.rows("Keymaps to build"),
            [["[ ] canary", "[x] colemak_dh", "[ ] focal", "[ ] graphite", "[ ] qwerty", "Done"]],
        )
        self.assertNotIn("\x1b", out)

    def test_xiao_board_skips_the_wiring_question(self):
        self.write(options_with(prospector(sensor="apds9960", sensor_scl="d21")))
        code, terminal, _, _ = self.run_menus(
            "Edit:", "Done", "xiao_ble", "APDS9960 sensor (current)", "operator", "synthwave",
            "None", "Done", SAVE,
        )
        self.assertEqual(code, 0)
        self.assertEqual(terminal.rows("Sensor wiring"), [])
        self.assertEqual(
            self.saved(),
            options_with(prospector(dongle_board="xiao_ble", sensor="apds9960", sensor_scl=None)),
        )
        self.assertIn("(xiao_ble, sensor)", self.run_main("--show")[1])
        self.assertFilesAgree()

    def test_nice_nano_sensor_asks_for_the_wiring_starting_from_d15(self):
        code, terminal, _, _ = self.run_menus(
            "Edit:", "Done", "nice_nano", "APDS9960 sensor", "D21", "operator", "synthwave",
            "None", "Done", SAVE,
        )
        self.assertEqual(code, 0)
        (rows,) = terminal.rows("Sensor wiring")
        self.assertEqual([row[:3] for row in rows], ["D15", "D21"])
        self.assertTrue(rows[0].endswith(" (current)"))
        self.assertEqual(self.saved()["setups"][0]["sensor_scl"], "d21")
        self.assertIn("(nice_nano, sensor on D21)", self.run_main("--show")[1])
        self.assertFilesAgree()

        code, terminal, _, _ = self.run_menus(
            "Edit:", "Done", "nice_nano", "No sensor", "operator", "synthwave", "None", "Done",
            SAVE,
        )
        self.assertEqual(code, 0)
        self.assertEqual(terminal.rows("Sensor wiring"), [])
        self.assertEqual(self.saved(), model.default_options())
        self.assertFilesAgree()


if __name__ == "__main__":
    unittest.main()
