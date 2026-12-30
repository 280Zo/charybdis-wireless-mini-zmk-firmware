from contextlib import redirect_stderr, redirect_stdout
import errno
import importlib.util
import io
import itertools
import json
import os
from pathlib import Path
import pty
import shlex
import shutil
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
DEFAULT_ROW = "Edit: Prospector dongle (nice_nano, no sensor): operator, synthwave"
CHECK_FAILED = (
    "build.yaml does not match build-options.json;"
    " run python3 scripts/configure-build.py --from-file\n"
)
CHECK_UNREADABLE = (
    "build.yaml cannot be read; treating it as not matching build-options.json\n"
)
RELEASE_COMMAND = (
    "python3 scripts/configure-build.py --options release-options.json"
    " --build-yaml release-build.yaml"
)
NO_TERMINAL = "configure-build: no terminal; use --from-file, --check or --show\n"
NO_KEYMAPS = (
    "No keymaps to choose from: config/keymaps has no file named like"
    " qwerty.keymap (letters, digits, _ and - only).\n"
)
OVERWRITE = "build.yaml was edited by hand. Overwrite it? [y/N]"
OVERWRITE_UNREADABLE = (
    "build.yaml cannot be read, so it may have been edited by hand. Overwrite it? [y/N]"
)
LEAVE = "Leave without saving your changes? [y/N]: "
LINK = "is a link to another file, and this tool will not write through a link; nothing written"
WROTE = "Wrote build-options.json\nWrote build.yaml\n"
MAIN = "What to build"
RESET_NO = "Also build the settings reset firmware: no"
RESET_YES = "Also build the settings reset firmware: yes"
SAVE = "Save and write build.yaml"
QUIT = "Quit without saving"
KEYMAP_ROWS = ["[ ] canary", "[x] colemak_dh", "[ ] focal", "[ ] graphite", "[ ] qwerty", "Done"]
FEATURE_ROWS = [
    "[x] Diagnostics page (diagnostics)",
    "[x] Keyboard Knight avatar page (keyboard_knight)",
    "[x] Hidden extra, needs Keyboard Knight (hidden_extra)",
    "Done",
]
BACK = object()
ENTER = object()
UP = b"\x1b[A"
DOWN = b"\x1b[B"


def prospector(**changes):
    return {**model.default_options()["setups"][0], **changes}


def options_with(*setups, settings_reset=False):
    return {**model.default_options(), "settings_reset": settings_reset, "setups": list(setups)}


def every_kind_of_setup():
    """Six setups, among them the one with the longest menu row."""
    return options_with(
        {"kind": "bt", "keymaps": ["qwerty", "canary"]},
        {"kind": "dongle", "keymaps": ["focal"]},
        prospector(layout="classic", theme=None),
        prospector(
            sensor="apds9960",
            sensor_scl="d21",
            theme="sea_shells",
            texture="fine_grid",
            keymaps=list(KEYMAPS),
        ),
        prospector(dongle_board="xiao_ble", layout="radii", theme="purple"),
        prospector(dongle_board="xiao_ble", sensor="apds9960"),
        settings_reset=True,
    )


class Scripted(Terminal):
    """Answers each menu with the one row that starts with the next scripted text."""

    def __init__(self, *answers):
        super().__init__(io.StringIO(), io.StringIO())
        self.answers = list(answers)
        self.menus = []
        self.starts = []

    def _next(self):
        answer = self.answers.pop(0)
        while callable(answer):
            answer()
            answer = self.answers.pop(0)
        return answer

    def choose(self, title, options, start=None):
        self.menus.append((title, list(options)))
        self.starts.append(start)
        answer = self._next()
        if answer is BACK:
            return None
        if answer is ENTER:
            # Like the real terminal: Enter takes the highlighted row.
            return 0 if start is None else start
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

    def lock(self, path, mode):
        """Take permissions away until the test ends, when the cleanup needs them."""
        before = path.stat().st_mode & 0o777
        path.chmod(mode)
        self.addCleanup(path.chmod, before)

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

    def press(self, steps):
        """Run the menus on a pty, typing each step's keys once its text is drawn."""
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
        window = os.terminal_size((80, 24))
        with mock.patch.object(shutil, "get_terminal_size", return_value=window):
            thread.start()
            seen = 0
            for text, keys in steps:
                # Each menu discards what was typed before it started, so wait for it.
                deadline = time.monotonic() + 5
                while text not in output.getvalue()[seen:]:
                    self.assertLess(time.monotonic(), deadline, f"no {text!r} on the screen")
                    time.sleep(0.005)
                seen = len(output.getvalue())
                os.write(master, keys)
            thread.join(5)
        self.assertFalse(thread.is_alive())
        return (*result[0], output.getvalue())

    def assertFilesAgree(self):
        self.assertEqual(self.run_main("--check"), (0, mock.ANY, ""))


class MenuTests(unittest.TestCase):
    def test_choose_marks_the_current_row_and_returns_the_index(self):
        output = io.StringIO()
        terminal = Terminal(io.StringIO("2\n"), output)
        self.assertEqual(menu.choose("Theme", ["ember", "glacier", "github"], 2, terminal), 1)
        self.assertEqual(
            output.getvalue(),
            "Theme\n 1. ember\n 2. glacier\n 3. github (current)\n"
            "Select number (Enter = 3, q = back/quit): ",
        )

    def test_choose_starts_on_the_current_row_so_enter_keeps_it(self):
        terminal = Terminal(io.StringIO("\n"), io.StringIO())
        self.assertEqual(menu.choose("Theme", ["ember", "glacier", "github"], 2, terminal), 2)
        terminal = Scripted(ENTER, ENTER)
        self.assertEqual(menu.choose("Theme", ["ember", "glacier"], 1, terminal), 1)
        self.assertEqual(menu.choose("Add", ["ember", "glacier"], None, terminal), 0)
        self.assertEqual(terminal.starts, [1, None])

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

    def test_choose_many_starts_on_done_so_enter_accepts_the_ticks(self):
        terminal = Terminal(io.StringIO("\n"), io.StringIO())
        self.assertEqual(menu.choose_many("Keymaps", ["a", "b", "c"], {0, 2}, terminal), {0, 2})
        terminal = Scripted(ENTER)
        self.assertEqual(menu.choose_many("Keymaps", ["a", "b"], set(), terminal), set())
        self.assertEqual(terminal.starts, [2])
        self.assertEqual(terminal.menus[0][1], ["[ ] a", "[ ] b", "Done"])

    def test_choose_many_stays_on_the_row_just_toggled(self):
        terminal = Scripted("[ ] b", ENTER, "[ ] c", "Done")
        self.assertEqual(menu.choose_many("Keymaps", ["a", "b", "c"], {0}, terminal), {0, 2})
        self.assertEqual(terminal.starts, [3, 1, 1, 2])
        self.assertEqual(
            [rows[:3] for _, rows in terminal.menus],
            [
                ["[x] a", "[ ] b", "[ ] c"],
                ["[x] a", "[x] b", "[ ] c"],
                ["[x] a", "[ ] b", "[ ] c"],
                ["[x] a", "[ ] b", "[x] c"],
            ],
        )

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


class MenuRowTests(unittest.TestCase):
    def test_rows_say_what_tells_the_setups_apart(self):
        for setup, row in (
            ({"kind": "bt", "keymaps": ["qwerty", "canary"]}, "Bluetooth split - 2 keymaps"),
            ({"kind": "dongle", "keymaps": ["focal"]}, "Dongle - 1 keymap"),
            (
                prospector(layout="field", theme=None, keymaps=list(KEYMAPS)),
                "Prospector dongle (nice_nano, no sensor): field - 5 keymaps",
            ),
            (
                prospector(dongle_board="xiao_ble", sensor="apds9960", texture="dots"),
                "Prospector dongle (xiao_ble, sensor): operator, synthwave - 1 keymap",
            ),
            (
                prospector(sensor="apds9960", sensor_scl="d15", theme="github"),
                "Prospector dongle (nice_nano, sensor on D15): operator, github",
            ),
            (prospector(), DEFAULT_ROW[len("Edit: ") :]),
        ):
            with self.subTest(row):
                self.assertEqual(ui.menu_row(setup), row)

    def test_every_valid_prospector_setup_has_a_row_that_fits(self):
        themes = {"operator": model.OPERATOR_THEMES, "radii": model.RADII_THEMES}
        longest = 0
        for board, sensor, layout, count in itertools.product(
            model.DONGLE_BOARDS, model.SENSORS, model.LAYOUTS, (1, 5, 250)
        ):
            wired = board == "nice_nano" and sensor != "none"
            for scl in model.SENSOR_SCL if wired else (None,):
                for theme in (None, *themes.get(layout, ())):
                    setup = prospector(
                        dongle_board=board,
                        sensor=sensor,
                        sensor_scl=scl,
                        layout=layout,
                        theme=theme,
                        keymaps=[f"keymap{number}" for number in range(count)],
                    )
                    model.validate(options_with(setup), setup["keymaps"])
                    # The menu draws a three-character cursor before each row.
                    drawn = " > Edit: " + ui.menu_row(setup)
                    self.assertLessEqual(len(drawn), 79, drawn)
                    longest = max(longest, len(drawn))
        self.assertEqual(longest, 79)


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

    @unittest.skipIf(os.geteuid() == 0, "root can read any file")
    def test_check_says_when_build_yaml_cannot_be_read(self):
        self.lock(self.build_yaml, 0)
        self.assertEqual(self.run_main("--check"), (1, "", CHECK_UNREADABLE))
        self.assertEqual(self.build_yaml.stat().st_mode & 0o777, 0)

    def test_check_does_not_wait_on_a_build_yaml_that_is_a_pipe(self):
        self.build_yaml.unlink()
        os.mkfifo(self.build_yaml)
        result = []
        thread = threading.Thread(
            target=lambda: result.append(self.run_main("--check")), daemon=True
        )
        thread.start()
        thread.join(5)
        self.assertEqual(result, [(1, "", CHECK_UNREADABLE)])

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

    def use_release_files(self):
        """Work on two files with other names than the default, agreeing."""
        self.options = self.options.rename(self.root / "release-options.json")
        self.build_yaml.unlink()
        self.build_yaml = self.root / "release-build.yaml"
        self.assertEqual(self.run_main("--from-file"), (0, "Wrote release-build.yaml\n", ""))

    def header(self):
        """The first two lines of the build list, and the command the second gives."""
        lines = self.build_yaml.read_text(encoding="utf-8").splitlines()
        prefix = "# To change what gets built, run:  "
        self.assertTrue(lines[1].startswith(prefix), lines[1])
        return lines[:2], lines[1][len(prefix) :]

    def test_other_files_are_named_in_the_header_and_in_the_suggested_command(self):
        self.use_release_files()
        lines, command = self.header()
        self.assertEqual(
            lines[0], "# Generated by scripts/configure-build.py from release-options.json."
        )
        self.assertEqual(command, RELEASE_COMMAND)
        self.assertEqual(
            self.build_yaml.read_text(encoding="utf-8").splitlines()[2:],
            render_build_yaml(model.default_options()).splitlines()[2:],
        )
        self.assertEqual(
            self.run_main("--check"),
            (0, "release-build.yaml matches release-options.json\n", ""),
        )
        with self.build_yaml.open("a", encoding="utf-8") as stream:
            stream.write("# mine\n")
        self.assertEqual(
            self.run_main("--check"),
            (
                1,
                "",
                "release-build.yaml does not match release-options.json;"
                f" run {RELEASE_COMMAND} --from-file\n",
            ),
        )
        self.assertEqual(self.run_main("--from-file")[0], 0)
        self.assertFilesAgree()

    @unittest.skipIf(os.geteuid() == 0, "root can read any file")
    def test_check_names_the_files_in_use_when_one_cannot_be_read(self):
        self.use_release_files()
        self.lock(self.build_yaml, 0)
        self.assertEqual(
            self.run_main("--check"),
            (
                1,
                "",
                "release-build.yaml cannot be read; treating it as not matching"
                " release-options.json\n",
            ),
        )

    def test_suggested_command_names_only_the_file_that_is_not_the_default(self):
        self.build_yaml = self.root / "lists" / "my list.yaml"
        self.build_yaml.parent.mkdir()
        self.assertEqual(self.run_main("--from-file"), (0, "Wrote lists/my list.yaml\n", ""))
        lines, command = self.header()
        self.assertEqual(
            lines[0], "# Generated by scripts/configure-build.py from build-options.json."
        )
        # Quoted for the shell, so that the command can be pasted as it is.
        self.assertEqual(
            shlex.split(command),
            ["python3", "scripts/configure-build.py", "--build-yaml", "lists/my list.yaml"],
        )
        self.assertFilesAgree()

    def test_a_file_outside_the_repository_is_named_as_it_was_typed(self):
        elsewhere = tempfile.TemporaryDirectory()
        self.addCleanup(elsewhere.cleanup)
        self.options = self.options.rename(Path(elsewhere.name) / "options.json")
        self.assertEqual(self.run_main("--from-file")[0], 0)
        lines, command = self.header()
        self.assertEqual(
            lines[0], f"# Generated by scripts/configure-build.py from {self.options}."
        )
        self.assertEqual(
            shlex.split(command),
            ["python3", "scripts/configure-build.py", "--options", str(self.options)],
        )
        self.assertFilesAgree()

    def test_a_file_name_with_a_line_break_cannot_end_the_header_comment(self):
        self.build_yaml = self.root / "a\nboard: [ x ]\n.yaml"
        self.assertEqual(self.run_main("--from-file")[0], 0)
        text = self.build_yaml.read_text(encoding="utf-8")
        header, found, _ = text.partition("\n\nboard: [ nice_nano//zmk ]\n")
        self.assertTrue(found)
        self.assertEqual(len(header.splitlines()), 4, header)
        for line in header.splitlines():
            self.assertTrue(line.startswith("# "), line)
        self.assertFilesAgree()

    def test_from_file_refuses_a_build_yaml_that_is_a_link(self):
        elsewhere = self.root / "elsewhere"
        elsewhere.write_text("# not ours\n", encoding="utf-8")
        self.build_yaml.unlink()
        self.build_yaml.symlink_to(elsewhere)
        before = self.tree()
        self.assertEqual(
            self.run_main("--from-file"),
            (2, "", f"configure-build: build.yaml: {LINK}\n"),
        )
        self.assertEqual(self.tree(), before)

    def test_a_linked_options_file_gets_the_same_sentence_in_every_mode(self):
        elsewhere = self.root / "elsewhere"
        elsewhere.write_bytes(self.options.read_bytes())
        self.options.unlink()
        self.options.symlink_to(elsewhere)
        before = self.tree()
        for mode in ("--from-file", "--check", "--show"):
            with self.subTest(mode):
                self.assertEqual(
                    self.run_main(mode),
                    (2, "", f"configure-build: build-options.json: {LINK}\n"),
                )
        self.assertEqual(self.tree(), before)

    def test_from_file_into_a_missing_folder_is_one_line_without_the_folder(self):
        self.build_yaml = self.root / "missing" / "build.yaml"
        before = self.tree()
        self.assertEqual(
            self.run_main("--from-file"),
            (
                2,
                "",
                "configure-build: build.yaml: cannot save (No such file or directory);"
                " nothing written\n",
            ),
        )
        self.assertEqual(self.tree(), before)

    def test_from_file_keeps_the_mode_of_build_yaml_and_a_new_one_gets_644(self):
        for mode in (0o600, 0o664):
            with self.subTest(oct(mode)):
                self.build_yaml.write_text("# edited by hand\n", encoding="utf-8")
                self.build_yaml.chmod(mode)
                self.assertEqual(self.run_main("--from-file")[0], 0)
                self.assertEqual(self.build_yaml.stat().st_mode & 0o777, mode)
                self.assertFilesAgree()
        self.build_yaml.unlink()
        self.assertEqual(self.run_main("--from-file")[0], 0)
        self.assertEqual(self.build_yaml.stat().st_mode & 0o777, 0o644)

    def test_a_target_that_cannot_be_looked_at_is_one_line_not_a_traceback(self):
        # Python 3.12 raises here for a folder that cannot be entered, where
        # pathlib's own checks in later versions answer False instead.
        real = os.lstat

        def lstat(path, *args, **kwargs):
            if Path(path).name in (self.options.name, self.build_yaml.name):
                raise PermissionError(errno.EACCES, "Permission denied", str(path))
            return real(path, *args, **kwargs)

        before = self.tree()
        for mode, name in (("--from-file", "build.yaml"), (None, "build-options.json")):
            with self.subTest(mode=mode), mock.patch.object(os, "lstat", side_effect=lstat):
                terminal = Scripted()
                arguments = [mode] if mode else []
                code, out, err = self.run_main(*arguments, terminal=terminal)
                self.assertEqual(
                    (code, out, err),
                    (
                        2,
                        "",
                        f"configure-build: {name}: cannot be reached"
                        " (Permission denied); nothing written\n",
                    ),
                )
                self.assertEqual(terminal.menus, [])
        self.assertEqual(self.tree(), before)

    @unittest.skipIf(os.geteuid() == 0, "root can enter any folder")
    def test_files_in_a_folder_that_cannot_be_entered(self):
        folder = self.root / "locked"
        folder.mkdir()
        contents = (self.options.read_bytes(), self.build_yaml.read_bytes())
        self.build_yaml = self.build_yaml.rename(folder / "build.yaml")
        self.lock(folder, 0)
        unreachable = "cannot be reached (Permission denied); nothing written\n"
        self.assertEqual(
            self.run_main("--from-file"),
            (2, "", f"configure-build: build.yaml: {unreachable}"),
        )
        self.assertEqual(
            self.run_main("--check"), (1, "", "locked/" + CHECK_UNREADABLE)
        )
        terminal = Scripted()
        self.assertEqual(
            self.run_main(terminal=terminal),
            (2, "", f"configure-build: build.yaml: {unreachable}"),
        )
        self.assertEqual(terminal.menus, [])

        folder.chmod(0o700)
        self.options = self.options.rename(folder / "build-options.json")
        folder.chmod(0)
        terminal = Scripted()
        self.assertEqual(
            self.run_main(terminal=terminal),
            (2, "", f"configure-build: build-options.json: {unreachable}"),
        )
        self.assertEqual(terminal.menus, [])
        self.assertEqual(
            self.run_main("--show"),
            (2, "", "configure-build: build-options.json: cannot read (Permission denied)\n"),
        )
        folder.chmod(0o700)
        self.assertEqual((self.options.read_bytes(), self.build_yaml.read_bytes()), contents)
        self.assertEqual(
            sorted(path.name for path in folder.iterdir()), ["build-options.json", "build.yaml"]
        )


class InteractiveTests(TemporaryRepoTests):
    def test_interactive_change_theme_and_save(self):
        code, out, err, screen = self.press(
            [
                (MAIN, b"\r"),
                ("Keymaps to build", b"\r"),
                ("Dongle board", b"\r"),
                ("Light sensor", b"\r"),
                ("Screen layout", b"\r"),
                ("Theme", UP + b"\r"),
                ("Texture", b"\r"),
                ("Screen features", b"\r"),
                (" > Edit: Prospector dongle (nice_nano, no sensor): operator, glacier", DOWN * 4),
                (" > " + SAVE, b"\r"),
            ]
        )
        self.assertEqual((code, out, err), (0, "", ""))
        self.assertTrue(screen.endswith(WROTE))
        expected = options_with(prospector(theme="glacier"))
        self.assertEqual(self.saved(), expected)
        self.assertEqual(self.build_yaml.read_text(encoding="utf-8"), render_build_yaml(expected))
        self.assertIn("operator_theme_glacier.conf", self.build_yaml.read_text(encoding="utf-8"))
        self.assertFilesAgree()

    def test_enter_at_every_question_then_save_changes_no_byte(self):
        wiring = [("Sensor wiring", b"\r")]
        for name, setup, extra in (
            ("default", prospector(), []),
            ("wired to D21", prospector(sensor="apds9960", sensor_scl="d21"), wiring),
            ("textured", prospector(dongle_board="xiao_ble", theme="github", texture="hatch"), []),
        ):
            with self.subTest(name):
                self.write(options_with(setup))
                before = self.tree()
                code, out, err, screen = self.press(
                    [
                        (MAIN, b"\r"),
                        ("Keymaps to build", b"\r"),
                        ("Dongle board", b"\r"),
                        ("Light sensor", b"\r"),
                        *extra,
                        ("Screen layout", b"\r"),
                        ("Theme", b"\r"),
                        ("Texture", b"\r"),
                        ("Screen features", b"\r"),
                        (MAIN, DOWN * 4 + b"\r"),
                    ]
                )
                self.assertEqual((code, out, err), (0, "", ""))
                self.assertTrue(screen.endswith(WROTE))
                self.assertEqual(self.tree(), before)

    def test_empty_lines_keep_every_choice_without_a_cursor_too(self):
        self.write(options_with(prospector(sensor="apds9960", sensor_scl="d21")))
        before = self.tree()
        output = io.StringIO()
        terminal = Terminal(io.StringIO("1\n" + "\n" * 8 + "5\n"), output)
        self.assertEqual(self.run_main(terminal=terminal), (0, "", ""))
        self.assertTrue(output.getvalue().endswith(WROTE))
        self.assertIn(" 2. Sensor SCL wire on D21", output.getvalue())
        self.assertEqual(self.tree(), before)

    def test_tick_list_cursor_stays_on_the_row_just_toggled(self):
        before = self.tree()
        code, out, err, screen = self.press(
            [
                (MAIN, b"\r"),
                (" > Done", UP + b"\r"),
                (" > [x] qwerty", b"\r"),
                (" > [ ] qwerty", DOWN + b"\r"),
                ("Dongle board", b"\r"),
                ("Light sensor", b"\r"),
                ("Screen layout", b"\r"),
                ("Theme", b"\r"),
                ("Texture", b"\r"),
                (" > Done", UP + b"\r"),
                (" > [ ] Hidden extra", b"\r"),
                (" > [x] Hidden extra", DOWN + b"\r"),
                (MAIN, DOWN * 4 + b"\r"),
            ]
        )
        self.assertEqual((code, out, err), (0, "", ""))
        self.assertTrue(screen.endswith(WROTE))
        self.assertEqual(self.tree(), before)

    def test_menus_show_the_current_choices(self):
        code, terminal, _, _ = self.run_menus(*[ENTER] * 8, QUIT)
        self.assertEqual(code, 0)
        self.assertEqual(
            terminal.menus[0],
            (MAIN, [DEFAULT_ROW, "Add a setup", "Remove a setup", RESET_NO, SAVE, QUIT]),
        )
        self.assertEqual(
            [rows for _, rows in terminal.menus[1:-1]],
            [
                KEYMAP_ROWS,
                ["nice!nano (nice_nano) (current)", "Seeed XIAO BLE (xiao_ble)"],
                ["No light sensor (current)", "APDS9960 light sensor"],
                [
                    "Operator (operator) (current)",
                    "Classic (classic)",
                    "Radii (radii)",
                    "Field (field)",
                ],
                ["No theme", "ember", "glacier", "synthwave (current)", "sea_shells", "github"],
                ["No texture (current)", "dots", "fine_grid", "hatch"],
                FEATURE_ROWS,
            ],
        )
        self.assertEqual(terminal.starts, [None, 5, 0, 0, 0, 3, 0, 3, None])
        self.assertEqual(terminal.menus[-1], terminal.menus[0])

    def test_wiring_question_starts_from_the_saved_pin(self):
        for pin, start in (("d15", 0), ("d21", 1)):
            with self.subTest(pin):
                self.write(options_with(prospector(sensor="apds9960", sensor_scl=pin)))
                before = self.tree()
                code, terminal, _, _ = self.run_menus(*[ENTER] * 9, SAVE)
                self.assertEqual(code, 0)
                rows = [
                    "Sensor SCL wire on D15",
                    "Sensor SCL wire on D21 (the original Prospector wiring)",
                ]
                rows[start] += " (current)"
                self.assertEqual(terminal.rows("Sensor wiring"), [rows])
                self.assertEqual(terminal.starts[4], start)
                self.assertEqual(self.tree(), before)

    def test_main_menu_and_remove_rows_fit_an_80_column_window(self):
        self.write(every_kind_of_setup())
        code, terminal, _, _ = self.run_menus("Remove a setup", BACK, QUIT)
        self.assertEqual(code, 0)
        rows = [
            "Bluetooth split - 2 keymaps",
            "Dongle - 1 keymap",
            "Prospector dongle (nice_nano, no sensor): classic - 1 keymap",
            "Prospector dongle (nice_nano, sensor on D21): operator, sea_shells",
            "Prospector dongle (xiao_ble, no sensor): radii, purple - 1 keymap",
            "Prospector dongle (xiao_ble, sensor): operator, synthwave - 1 keymap",
        ]
        self.assertEqual(
            terminal.menus[0][1],
            [
                *(f"Edit: {row}" for row in rows),
                "Add a setup",
                "Remove a setup",
                RESET_YES,
                SAVE,
                QUIT,
            ],
        )
        self.assertEqual(terminal.rows("Remove which setup"), [rows])
        for _, shown in terminal.menus:
            for row in shown:
                # The menu draws a three-character cursor before each row.
                self.assertLessEqual(len(" > " + row), 79, row)

    def test_no_row_is_cut_off_on_an_80_column_screen(self):
        self.write(every_kind_of_setup())
        code, _, _, screen = self.press(
            [
                (MAIN, DOWN * 7),
                (" > Remove a setup", b"\r"),
                ("Remove which setup?", b"q"),
                (MAIN, b"q"),
            ]
        )
        self.assertEqual(code, 0)
        for line in (
            " > Edit: Bluetooth split - 2 keymaps",
            "   Edit: Prospector dongle (nice_nano, sensor on D21): operator, sea_shells",
            "   Edit: Prospector dongle (xiao_ble, sensor): operator, synthwave - 1 keymap",
            " > Bluetooth split - 2 keymaps",
            "   Prospector dongle (xiao_ble, sensor): operator, synthwave - 1 keymap",
        ):
            self.assertIn(line + "\n", screen)
        self.assertNotIn("~", screen)
        self.assertLessEqual(max(map(len, screen.splitlines())), 79)

    def test_theme_change_shows_in_the_main_menu_row(self):
        code, terminal, _, _ = self.run_menus(*[ENTER] * 5, "glacier", ENTER, ENTER, QUIT)
        self.assertEqual(code, 0)
        self.assertEqual(terminal.menus[0][1][0], DEFAULT_ROW)
        # Two characters shorter than synthwave, which leaves room for the count.
        self.assertEqual(
            terminal.menus[-1][1][0],
            "Edit: Prospector dongle (nice_nano, no sensor): operator, glacier - 1 keymap",
        )

    def test_quit_row_leaves_at_once_and_writes_nothing(self):
        before = self.tree()
        for answers in ((QUIT,), (RESET_NO, QUIT)):
            with self.subTest(answers=answers):
                code, _, out, err = self.run_menus(*answers)
                self.assertEqual((code, err), (0, ""))
                self.assertNotIn(LEAVE, out)
                self.assertTrue(out.endswith("Nothing was saved.\n"))
                self.assertEqual(self.tree(), before)

    def test_backing_out_of_the_main_menu_without_changes_leaves_at_once(self):
        before = self.tree()
        for answers in ((BACK,), (RESET_NO, RESET_YES, BACK), ("Edit:", BACK, BACK)):
            with self.subTest(answers=answers):
                code, _, out, err = self.run_menus(*answers)
                self.assertEqual((code, err), (0, ""))
                self.assertNotIn(LEAVE, out)
                self.assertTrue(out.endswith("Nothing was saved.\n"))
                self.assertEqual(self.tree(), before)

    def test_backing_out_of_the_main_menu_with_changes_asks_first(self):
        before = self.tree()
        for answer in ("n", "", "no thanks"):
            with self.subTest(answer=answer):
                code, terminal, out, err = self.run_menus(RESET_NO, BACK, answer, QUIT)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(out.count(LEAVE), 1)
                self.assertEqual(len(terminal.menus), 3)
                self.assertIn(RESET_YES, terminal.menus[-1][1], "the change is still there")
        for answer in ("y", " YES "):
            with self.subTest(answer=answer):
                code, terminal, out, err = self.run_menus(RESET_NO, BACK, answer)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(out.count(LEAVE), 1)
                self.assertTrue(out.endswith("Nothing was saved.\n"))
        self.assertEqual(self.tree(), before)

    def test_leave_question_on_a_real_terminal(self):
        before = self.tree()
        code, out, err, screen = self.press(
            [
                (MAIN, DOWN * 3),
                (" > " + RESET_NO, b"\r"),
                (RESET_YES, b"q"),
                (LEAVE, b"n\n"),
                (RESET_YES, b"\x1b"),
                (LEAVE, b"yes\n"),
            ]
        )
        self.assertEqual((code, out, err), (0, "", ""))
        self.assertEqual(screen.count(LEAVE), 2)
        self.assertTrue(screen.endswith("Nothing was saved.\n"))
        self.assertEqual(self.tree(), before)

    def test_end_of_input_stops_without_writing(self):
        before = self.tree()
        for typed, last in (("4\n", " 4. " + RESET_YES), ("4\nq\n", LEAVE)):
            with self.subTest(typed=typed):
                output = io.StringIO()
                code, out, err = self.run_main(terminal=Terminal(io.StringIO(typed), output))
                self.assertEqual((code, out, err), (130, "", ""))
                self.assertIn(last, output.getvalue())
                self.assertTrue(output.getvalue().endswith("Stopped. Nothing was saved.\n"))
                self.assertEqual(self.tree(), before)

    def test_settings_reset_toggles_and_is_saved(self):
        code, terminal, _, _ = self.run_menus(RESET_NO, RESET_YES, RESET_NO, SAVE)
        self.assertEqual(code, 0)
        self.assertIs(self.saved()["settings_reset"], True)
        self.assertIn("Settings reset firmware: on\n", self.run_main("--show")[1])
        self.assertFilesAgree()

    def test_switching_layout_clears_theme_and_texture(self):
        self.write(options_with(prospector(texture="dots")))
        code, terminal, _, _ = self.run_menus("Edit:", ENTER, ENTER, ENTER, "Classic", ENTER, SAVE)
        self.assertEqual(code, 0)
        self.assertEqual(terminal.rows("Theme") + terminal.rows("Texture"), [])
        self.assertEqual(
            self.saved(), options_with(prospector(layout="classic", theme=None, texture=None))
        )
        self.assertFilesAgree()

    def test_switching_layout_offers_only_that_layouts_themes(self):
        self.write(options_with(prospector(texture="dots")))
        code, terminal, _, _ = self.run_menus(
            "Edit:", ENTER, ENTER, ENTER, "Radii", "purple", ENTER, SAVE
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            terminal.rows("Theme"), [["No theme (current)", "blue", "green", "red", "purple"]]
        )
        self.assertEqual(terminal.rows("Texture"), [])
        self.assertEqual(
            self.saved(), options_with(prospector(layout="radii", theme="purple", texture=None))
        )
        self.assertFilesAgree()

    def test_no_theme_and_no_texture_can_be_chosen(self):
        self.write(options_with(prospector(texture="dots")))
        code, terminal, _, _ = self.run_menus(
            "Edit:", ENTER, ENTER, ENTER, ENTER, "No theme", "No texture", ENTER, SAVE
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            terminal.rows("Texture"), [["No texture", "dots (current)", "fine_grid", "hatch"]]
        )
        self.assertEqual(self.saved(), options_with(prospector(theme=None, texture=None)))
        self.assertFilesAgree()

    def test_hidden_extra_and_keyboard_knight_stay_consistent(self):
        steps = ("Edit:", *[ENTER] * 6)
        code, terminal, _, _ = self.run_menus(
            *steps,
            "[x] Keyboard Knight",
            "[ ] Hidden extra",
            "[x] Hidden extra",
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
            *steps, "[x] Diagnostics", "[ ] Hidden extra", "[x] Keyboard Knight", "Done", SAVE
        )
        self.assertEqual(code, 0)
        self.assertEqual(self.saved()["setups"][0]["features"], [])
        self.assertFilesAgree()

    def test_add_setup_offers_only_free_kinds(self):
        code, terminal, _, _ = self.run_menus(
            "Add a setup", "Bluetooth split", "[x] qwerty", "[ ] canary", "[ ] qwerty", "Done",
            "Add a setup", "Dongle", ENTER,
            "Add a setup", "Prospector dongle", ENTER, "nice!nano (nice_nano) (current)",
            "APDS9960 light sensor", ENTER, ENTER, ENTER, ENTER, ENTER,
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
        self.assertEqual(terminal.rows("Light sensor"), [["APDS9960 light sensor"]])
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

    def test_add_says_when_there_are_no_usable_keymap_files(self):
        self.write(options_with(settings_reset=True))
        for path in (self.root / "config/keymaps").iterdir():
            path.unlink()
        (self.root / "config/keymaps/my keymap.keymap").touch()
        before = self.tree()
        code, terminal, out, err = self.run_menus("Add a setup", QUIT)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual([title for title, _ in terminal.menus], [MAIN, MAIN])
        self.assertEqual(out, NO_KEYMAPS + "Nothing was saved.\n")
        self.assertEqual(self.tree(), before)
        self.assertEqual(self.run_main("--show"), (0, "Settings reset firmware: on\n", ""))
        self.assertEqual(self.run_main("--check")[0], 0)
        self.assertEqual(self.run_main("--from-file")[0], 0)
        self.assertEqual(self.tree(), before)

    def test_add_prospector_setup_starts_from_the_default_setup(self):
        self.write(options_with({"kind": "bt", "keymaps": ["focal"]}))
        code, terminal, _, _ = self.run_menus(
            "Add a setup", "Prospector dongle", *[ENTER] * 7, SAVE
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
            ("[ ] qwerty", "Done", "Seeed XIAO BLE", "APDS9960 light sensor", BACK),
            ("Done", "nice!nano", "No light sensor", "Radii", "blue", "[x] Diagnostics", BACK),
        ):
            with self.subTest(answers=answers):
                code, _, _, _ = self.run_menus("Edit:", *answers, SAVE)
                self.assertEqual(code, 0)
                self.assertEqual(self.saved(), model.default_options())

    def test_keymaps_keep_their_order_and_need_at_least_one(self):
        self.write(options_with({"kind": "bt", "keymaps": ["qwerty", "canary"]}))
        code, terminal, _, _ = self.run_menus(
            "Edit: Bluetooth split - 2 keymaps",
            "[x] canary", "[x] qwerty", "Done",
            "[ ] qwerty", "[ ] focal", "[ ] canary", "Done",
            SAVE,
        )
        self.assertEqual(code, 0)
        self.assertIn("at least one", terminal.menus[4][0])
        self.assertEqual(
            self.saved()["setups"], [{"kind": "bt", "keymaps": ["qwerty", "canary", "focal"]}]
        )
        self.assertEqual(terminal.menus[-1][1][0], "Edit: Bluetooth split - 3 keymaps")
        self.assertEqual(len(terminal.menus), 9, "a bt setup asks only for keymaps")
        self.assertFilesAgree()

    def test_remove_a_setup(self):
        self.write(options_with({"kind": "bt", "keymaps": ["focal"]}, prospector()))
        code, terminal, _, _ = self.run_menus(
            "Remove a setup", BACK, "Remove a setup", "Bluetooth split - 1 keymap", SAVE
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            terminal.rows("Remove which setup")[0],
            ["Bluetooth split - 1 keymap", DEFAULT_ROW[len("Edit: ") :]],
        )
        self.assertEqual(self.saved(), model.default_options())
        self.assertFilesAgree()

    def test_menus_never_leave_nothing_to_build(self):
        code, terminal, out, _ = self.run_menus(
            "Remove a setup", "Prospector dongle",
            RESET_NO,
            "Remove a setup", "Prospector dongle",
            RESET_YES,
            SAVE,
        )
        self.assertEqual(code, 0)
        self.assertEqual(out.count("nothing to build"), 2)
        self.assertEqual(terminal.menus[-1][1], ["Add a setup", RESET_YES, SAVE, QUIT])
        self.assertEqual(self.saved(), options_with(settings_reset=True))
        self.assertFilesAgree()

    def test_board_and_sensor_never_match_another_setup(self):
        self.write(options_with(prospector(), prospector(dongle_board="xiao_ble")))
        code, terminal, _, _ = self.run_menus(
            "Edit: Prospector dongle (nice_nano", ENTER, "Seeed XIAO BLE", "APDS9960 light sensor",
            ENTER, ENTER, ENTER, ENTER, SAVE,
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            terminal.rows("Dongle board"),
            [["nice!nano (nice_nano) (current)", "Seeed XIAO BLE (xiao_ble)"]],
        )
        self.assertEqual(terminal.rows("Light sensor"), [["APDS9960 light sensor"]])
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
            "Edit: Prospector dongle (nice_nano", ENTER, BACK, QUIT
        )
        self.assertEqual(code, 0)
        self.assertEqual(terminal.rows("Dongle board"), [["nice!nano (nice_nano) (current)"]])

    def test_save_asks_before_overwriting_a_hand_edit(self):
        self.build_yaml.write_text("# edited by hand\n", encoding="utf-8")
        before = self.tree()
        for answer in ("n", "", "maybe"):
            with self.subTest(answer=answer):
                code, _, out, err = self.run_menus(RESET_NO, SAVE, answer, QUIT)
                self.assertEqual((code, err), (0, ""))
                self.assertIn(OVERWRITE, out)
                self.assertNotIn("Wrote", out)
                self.assertEqual(self.tree(), before)
        code, _, out, _ = self.run_menus(RESET_NO, SAVE, " Yes ")
        self.assertEqual(code, 0)
        self.assertIn(WROTE, out)
        self.assertIs(self.saved()["settings_reset"], True)
        self.assertFilesAgree()

    @unittest.skipIf(os.geteuid() == 0, "root can read any file")
    def test_save_asks_before_overwriting_a_build_yaml_it_cannot_read(self):
        self.lock(self.build_yaml, 0)
        identity = self.build_yaml.stat().st_ino
        options = self.options.read_bytes()
        code, _, out, err = self.run_menus(RESET_NO, SAVE, "n", QUIT)
        self.assertEqual((code, err), (0, ""))
        self.assertIn(OVERWRITE_UNREADABLE, out)
        self.assertNotIn("Wrote", out)
        self.assertEqual(self.build_yaml.stat().st_ino, identity)
        self.assertEqual(self.build_yaml.stat().st_mode & 0o777, 0)
        self.assertEqual(self.options.read_bytes(), options)

        code, _, out, _ = self.run_menus(RESET_NO, SAVE, "y")
        self.assertEqual(code, 0)
        self.assertIn(OVERWRITE_UNREADABLE, out)
        self.assertTrue(out.endswith(WROTE))
        self.assertIs(self.saved()["settings_reset"], True)
        # Written for its owner to read, whatever the old file allowed.
        self.assertEqual(self.build_yaml.stat().st_mode & 0o777, 0o400)
        self.assertFilesAgree()

    def test_save_does_not_ask_when_build_yaml_is_as_generated(self):
        code, _, out, _ = self.run_menus(RESET_NO, SAVE)
        self.assertEqual(code, 0)
        self.assertNotIn("Overwrite", out)
        self.build_yaml.unlink()
        code, _, out, _ = self.run_menus(RESET_YES, SAVE)
        self.assertEqual(code, 0)
        self.assertNotIn("Overwrite", out)
        self.assertFilesAgree()

    def test_missing_options_file_starts_from_the_default(self):
        self.options.unlink()
        self.build_yaml.unlink()
        code, terminal, _, _ = self.run_menus(SAVE)
        self.assertEqual(code, 0)
        self.assertEqual(terminal.menus[0][1][0], DEFAULT_ROW)
        self.assertEqual(self.saved(), model.default_options())
        self.assertFilesAgree()

    def test_link_targets_are_refused_before_the_first_menu(self):
        elsewhere = self.root / "elsewhere"
        for path in (self.build_yaml, self.options):
            with self.subTest(path.name):
                self.write(model.default_options())
                elsewhere.write_bytes(path.read_bytes())
                path.unlink()
                path.symlink_to(elsewhere)
                before = self.tree()
                terminal = Scripted()
                self.assertEqual(
                    self.run_main(terminal=terminal),
                    (2, "", f"configure-build: {path.name}: {LINK}\n"),
                )
                self.assertEqual(terminal.menus, [])
                self.assertEqual(self.tree(), before)
                path.unlink()

    def test_save_refuses_link_targets(self):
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
                terminal = Scripted(RESET_NO, lambda: link(path), SAVE)
                code, out, err = self.run_main(terminal=terminal)
                self.assertEqual(
                    (code, out, err), (2, "", f"configure-build: {path.name}: {LINK}\n")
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

    def test_a_build_yaml_that_is_not_a_file_is_refused_before_the_first_menu(self):
        self.build_yaml.unlink()
        self.build_yaml.mkdir()
        before = self.tree()
        terminal = Scripted()
        self.assertEqual(
            self.run_main(terminal=terminal),
            (2, "", "configure-build: build.yaml: is not a file; nothing written\n"),
        )
        self.assertEqual(terminal.menus, [])
        self.assertEqual(self.tree(), before)

    @unittest.skipIf(os.geteuid() == 0, "root can write anywhere")
    def test_save_leaves_the_options_alone_when_build_yaml_cannot_be_written(self):
        folder = self.root / "read-only"
        folder.mkdir()
        self.build_yaml = self.build_yaml.rename(folder / "build.yaml")
        # The header names the file, so a list in another place is made again.
        self.assertEqual(self.run_main("--from-file")[0], 0)
        self.lock(folder, 0o555)
        before = self.tree()
        code, _, out, err = self.run_menus(RESET_NO, SAVE)
        self.assertEqual(
            (code, err),
            (2, "configure-build: build.yaml: cannot save (Permission denied); nothing written\n"),
        )
        self.assertNotIn("Wrote", out)
        self.assertEqual(self.tree(), before)

    def test_save_has_both_new_files_ready_before_it_replaces_either(self):
        ready = []

        def replace(source, target):
            # Temporary names end in a dash and a few random characters.
            names = (path.name.rsplit("-", 1)[0] for path in self.root.glob(".build*"))
            ready.append(sorted(names))
            raise OSError(errno.EIO, "Input/output error")

        before = self.tree()
        with mock.patch.object(os, "replace", side_effect=replace):
            code, _, out, err = self.run_menus(RESET_NO, SAVE)
        self.assertEqual(ready, [[".build-options.json", ".build.yaml"]])
        self.assertEqual(
            (code, err),
            (
                2,
                "configure-build: build-options.json: cannot save (Input/output error);"
                " nothing written\n",
            ),
        )
        self.assertNotIn("Wrote", out)
        self.assertEqual(self.tree(), before)

    def test_save_says_when_only_the_options_file_was_replaced(self):
        real, targets = os.replace, []

        def replace(source, target):
            targets.append(Path(target).name)
            if len(targets) == 2:
                raise OSError(errno.EIO, "Input/output error")
            real(source, target)

        old_yaml = self.build_yaml.read_bytes()
        with mock.patch.object(os, "replace", side_effect=replace):
            code, _, out, err = self.run_menus(RESET_NO, SAVE)
        self.assertEqual(targets, ["build-options.json", "build.yaml"])
        self.assertEqual(
            (code, err),
            (
                2,
                "configure-build: build-options.json was saved, but build.yaml was not"
                " (Input/output error); run python3 scripts/configure-build.py --from-file"
                " to write it\n",
            ),
        )
        self.assertNotIn("Wrote", out)
        self.assertIs(self.saved()["settings_reset"], True)
        self.assertEqual(self.build_yaml.read_bytes(), old_yaml)
        self.assertEqual(len(self.tree()), len(KEYMAPS) + 2)
        self.assertEqual(self.run_main("--from-file")[0], 0)
        self.assertFilesAgree()

    def test_partial_save_suggests_a_command_for_the_files_in_use(self):
        self.options = self.options.rename(self.root / "release-options.json")
        self.build_yaml.unlink()
        self.build_yaml = self.root / "release-build.yaml"
        self.assertEqual(self.run_main("--from-file")[0], 0)
        real, targets = os.replace, []

        def replace(source, target):
            targets.append(Path(target).name)
            if len(targets) == 2:
                raise OSError(errno.EIO, "Input/output error")
            real(source, target)

        with mock.patch.object(os, "replace", side_effect=replace):
            code, _, _, err = self.run_menus(RESET_NO, SAVE)
        self.assertEqual(
            (code, err),
            (
                2,
                "configure-build: release-options.json was saved, but release-build.yaml"
                f" was not (Input/output error); run {RELEASE_COMMAND} --from-file"
                " to write it\n",
            ),
        )
        self.assertEqual(self.run_main("--from-file")[0], 0)
        self.assertFilesAgree()

    def test_save_keeps_the_mode_each_file_had(self):
        for options_mode, yaml_mode in ((0o600, 0o664), (0o664, 0o600)):
            with self.subTest(options=oct(options_mode), build_yaml=oct(yaml_mode)):
                self.write(model.default_options())
                self.options.chmod(options_mode)
                self.build_yaml.chmod(yaml_mode)
                code, _, _, _ = self.run_menus(RESET_NO, SAVE)
                self.assertEqual(code, 0)
                self.assertIs(self.saved()["settings_reset"], True)
                self.assertEqual(self.options.stat().st_mode & 0o777, options_mode)
                self.assertEqual(self.build_yaml.stat().st_mode & 0o777, yaml_mode)

    def test_save_gives_new_files_mode_644(self):
        self.options.unlink()
        self.build_yaml.unlink()
        code, _, _, _ = self.run_menus(SAVE)
        self.assertEqual(code, 0)
        self.assertEqual(self.options.stat().st_mode & 0o777, 0o644)
        self.assertEqual(self.build_yaml.stat().st_mode & 0o777, 0o644)

    def test_oddly_named_keymap_files_are_not_offered(self):
        for name in ("my keymap", "esc\x1b[31m", "-rf", "tab\there"):
            (self.root / f"config/keymaps/{name}.keymap").touch()
        code, terminal, out, _ = self.run_menus("Edit:", BACK, QUIT)
        self.assertEqual(code, 0)
        self.assertEqual(terminal.rows("Keymaps to build"), [KEYMAP_ROWS])
        self.assertNotIn("\x1b", out)

    def test_xiao_board_skips_the_wiring_question(self):
        self.write(options_with(prospector(sensor="apds9960", sensor_scl="d21")))
        code, terminal, _, _ = self.run_menus(
            "Edit:", ENTER, "Seeed XIAO BLE", "APDS9960 light sensor (current)", ENTER, ENTER,
            ENTER, ENTER, SAVE,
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
            "Edit:", ENTER, ENTER, "APDS9960 light sensor", "Sensor SCL wire on D21", ENTER,
            ENTER, ENTER, ENTER, SAVE,
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            terminal.rows("Sensor wiring"),
            [
                [
                    "Sensor SCL wire on D15 (current)",
                    "Sensor SCL wire on D21 (the original Prospector wiring)",
                ]
            ],
        )
        self.assertEqual(self.saved()["setups"][0]["sensor_scl"], "d21")
        self.assertIn("(nice_nano, sensor on D21)", self.run_main("--show")[1])
        self.assertFilesAgree()

        code, terminal, _, _ = self.run_menus(
            "Edit:", ENTER, ENTER, "No light sensor", ENTER, ENTER, ENTER, ENTER, SAVE
        )
        self.assertEqual(code, 0)
        self.assertEqual(terminal.rows("Sensor wiring"), [])
        self.assertEqual(self.saved(), model.default_options())
        self.assertFilesAgree()


if __name__ == "__main__":
    unittest.main()
