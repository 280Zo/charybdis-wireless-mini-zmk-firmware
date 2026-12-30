from contextlib import redirect_stderr, redirect_stdout
import errno
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build_options import menu, menu_draw, menu_screen, menu_state, model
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
CHECK_UNREADABLE = (
    "build.yaml cannot be read; treating it as not matching build-options.json\n"
)
RELEASE_COMMAND = (
    "python3 scripts/configure-build.py --options release-options.json"
    " --build-yaml release-build.yaml"
)
NO_TERMINAL = "configure-build: no terminal; use --from-file, --check or --show\n"
OVERWRITE = "build.yaml was edited by hand. Overwrite it? [y/N]"
OVERWRITE_UNREADABLE = (
    "build.yaml cannot be read, so it may have been edited by hand. Overwrite it? [y/N]"
)
LEAVE = "Leave without saving your changes? [y/N]"
LINK = "is a link to another file, and this tool will not write through a link; nothing written"
WROTE = "Wrote build-options.json\nWrote build.yaml\n"
BACK = object()
ENTER = object()
NOTHING = "Nothing was saved.\n"
ONE_SET = "Keep at least one set, or there is nothing to build."
SGR = re.compile(r"\x1b\[[0-9;]*m")


def plain(line):
    return SGR.sub("", line)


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

    def run_main(self, *args, screen=None, build=None):
        out, err = io.StringIO(), io.StringIO()
        paths = ["--options", str(self.options), "--build-yaml", str(self.build_yaml)]
        with redirect_stdout(out), redirect_stderr(err):
            code = ui.main([*args, *paths], screen=screen, build=build)
        return code, out.getvalue(), err.getvalue()

    def run_menu(self, *steps):
        """Open the menu and press the keys; they must end with one that leaves."""
        screen = FakeScreen(*steps)
        code, out, err = self.run_main(screen=screen)
        self.assertEqual(screen.steps, [], "the keys were not used up")
        return code, screen, out, err

    def use_release_files(self):
        """Work on two files with other names than the default, agreeing."""
        self.options = self.options.rename(self.root / "release-options.json")
        self.build_yaml.unlink()
        self.build_yaml = self.root / "release-build.yaml"
        self.assertEqual(self.run_main("--from-file"), (0, "Wrote release-build.yaml\n", ""))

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
                        code, out, err = self.run_main(screen=FakeScreen())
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
                screen = FakeScreen()
                arguments = [mode] if mode else []
                code, out, err = self.run_main(*arguments, screen=screen)
                self.assertEqual(
                    (code, out, err),
                    (
                        2,
                        "",
                        f"configure-build: {name}: cannot be reached"
                        " (Permission denied); nothing written\n",
                    ),
                )
                self.assertEqual(screen.entered, 0)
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
        screen = FakeScreen()
        self.assertEqual(
            self.run_main(screen=screen),
            (2, "", f"configure-build: build.yaml: {unreachable}"),
        )
        self.assertEqual(screen.entered, 0)

        folder.chmod(0o700)
        self.options = self.options.rename(folder / "build-options.json")
        folder.chmod(0)
        screen = FakeScreen()
        self.assertEqual(
            self.run_main(screen=screen),
            (2, "", f"configure-build: build-options.json: {unreachable}"),
        )
        self.assertEqual(screen.entered, 0)
        self.assertEqual(
            self.run_main("--show"),
            (2, "", "configure-build: build-options.json: cannot read (Permission denied)\n"),
        )
        folder.chmod(0o700)
        self.assertEqual((self.options.read_bytes(), self.build_yaml.read_bytes()), contents)
        self.assertEqual(
            sorted(path.name for path in folder.iterdir()), ["build-options.json", "build.yaml"]
        )


class FakeScreen:
    """Gives the menu its keys and keeps what it draws, without a terminal.

    A step is the name of a key, a function to call while the menu waits, None
    for a wait in which nothing was pressed, or an exception to stop with.
    """

    def __init__(self, *steps, size=(80, 24)):
        self.steps = list(steps)
        self.window = size
        self.frames = []
        self.raw = []
        self.entered = 0
        self.open = False

    def __enter__(self):
        self.entered += 1
        self.open = True
        return self

    def __exit__(self, *error):
        self.open = False
        return False

    def size(self):
        return self.window

    def show(self, lines, size):
        assert self.open and size == self.window
        self.raw.append(list(lines))
        self.frames.append([SGR.sub("", line).rstrip() for line in lines])

    def keys(self, wait=0.2):
        assert self.open
        if not self.steps:
            raise AssertionError("the menu wants more keys than the test gave it")
        step = self.steps.pop(0)
        if isinstance(step, BaseException):
            raise step
        if callable(step):
            step()
            return []
        return [] if step is None else [step]

    def message(self, frame=-1):
        """What the message line says, or its two lines as one text."""
        lines = self.frames[frame]
        foot = next(i for i, line in enumerate(lines) if line.startswith(" ↑↓ move"))
        return " ".join(line.strip() for line in lines[foot - 2 : foot]).strip()

    def status(self, frame=-1):
        return self.frames[frame][1].split("  ")[-1].strip()


class InteractiveTests(TemporaryRepoTests):
    def test_the_first_screen_is_the_frame_of_the_saved_options(self):
        code, screen, out, err = self.run_menu("q")
        self.assertEqual((code, out, err), (0, NOTHING, ""))
        menu = menu_state.Menu(model.default_options(), KEYMAPS)
        expected = [line.rstrip() for line in map(plain, menu_draw.frame(menu, 80, 24))]
        self.assertEqual(screen.frames, [expected])
        self.assertEqual((screen.entered, screen.open), (1, False))

    def test_change_the_theme_and_save(self):
        code, screen, out, err = self.run_menu("tab", *["down"] * 6, "right", "s", "q")
        self.assertEqual((code, out, err), (0, WROTE, ""))
        expected = options_with(prospector(theme="sea_shells"))
        self.assertEqual(self.saved(), expected)
        self.assertEqual(self.build_yaml.read_text(encoding="utf-8"), render_build_yaml(expected))
        self.assertIn("operator_theme_sea_shells.conf", self.build_yaml.read_text(encoding="utf-8"))
        self.assertEqual(screen.status(-2), "Unsaved changes, 3 images to build")
        self.assertEqual(screen.status(), "3 images to build")
        self.assertEqual(screen.message(), "Saved. The next build makes 3 images.")
        self.assertIn("Theme            < Sea Shells >", screen.frames[-1][12])
        self.assertFilesAgree()

    def test_saving_without_a_change_changes_no_byte(self):
        full = every_kind_of_setup()
        cases = [
            model.default_options(),
            options_with(prospector(sensor="apds9960", sensor_scl="d21")),
            options_with(prospector(dongle_board="xiao_ble", theme="github", texture="hatch")),
            options_with(settings_reset=True),
            full,
            {**full, "setups": full["setups"][::-1]},
            {**full, "setups": full["setups"][3:] + full["setups"][:3]},
        ]
        for options in cases:
            with self.subTest(setups=[model.setup_name(s) for s in options["setups"]]):
                self.write(options)
                before = self.tree()
                keys = ("down", "tab", "down", "esc", "up", "s", "q")
                code, screen, out, err = self.run_menu(*keys)
                self.assertEqual((code, out, err), (0, WROTE, ""))
                self.assertEqual(self.tree(), before)
                self.assertNotIn("Unsaved", "\n".join(map("\n".join, screen.frames)))

    def test_a_change_taken_back_by_hand_saves_the_same_bytes_too(self):
        self.write(every_kind_of_setup())
        before = self.tree()
        keys = ("space", "space", "tab", *["down"] * 5, "right", "left", "s", "q")
        code, _, out, err = self.run_menu(*keys)
        self.assertEqual((code, out, err), (0, WROTE, ""))
        self.assertEqual(self.tree(), before)

    def test_save_stays_in_the_menu_and_saves_again_later(self):
        code, screen, out, err = self.run_menu("up", "space", "s", "up", "space", "s", "q")
        self.assertEqual((code, out, err), (0, WROTE, ""))
        self.assertEqual(screen.message(3), "Saved. The next build makes 4 images.")
        self.assertEqual(screen.message(4), "")
        self.assertEqual(screen.message(), "Saved. The next build makes 6 images.")
        bluetooth = {"kind": "bt", "keymaps": ["colemak_dh"]}
        self.assertEqual(
            self.saved(), options_with(prospector(), bluetooth, settings_reset=True)
        )
        self.assertIn("Settings reset firmware: on\n", self.run_main("--show")[1])
        self.assertFilesAgree()

    def test_q_without_changes_leaves_at_once(self):
        before = self.tree()
        for keys in (("q",), ("down", "tab", "down", "Q"), ("space", "q")):
            with self.subTest(keys=keys):
                code, screen, out, err = self.run_menu(*keys)
                self.assertEqual((code, out, err), (0, NOTHING, ""))
                self.assertNotIn(LEAVE, "\n".join(map("\n".join, screen.frames)))
                self.assertEqual(self.tree(), before)

    def test_q_with_changes_asks_on_the_message_line(self):
        before = self.tree()
        for answer in ("n", "enter", "esc", "q"):
            with self.subTest(answer=answer):
                code, screen, out, err = self.run_menu("up", "space", "q", answer, "q", "y")
                self.assertEqual((code, out, err), (0, NOTHING, ""))
                self.assertEqual(screen.message(3), LEAVE)
                self.assertEqual(screen.message(4), "")
                self.assertIn("[x] Settings reset", screen.frames[4][10], "the change is kept")
                self.assertEqual(screen.message(5), LEAVE)
                self.assertEqual(len(screen.frames), 6, "one screen, drawn again each time")
        self.assertEqual(self.tree(), before)

    def test_a_refusal_is_on_the_message_line_and_is_not_a_change(self):
        code, screen, out, err = self.run_menu("space", "tab", "space", "q")
        self.assertEqual((code, out, err), (0, NOTHING, ""))
        self.assertEqual(screen.message(1), ONE_SET)
        self.assertEqual(screen.message(2), "")
        self.assertEqual(screen.message(3), "Keep at least one keymap.")
        self.assertEqual(screen.status(), "3 images to build")

    def test_ctrl_c_stops_and_says_what_was_saved(self):
        before = self.tree()
        code, screen, out, err = self.run_menu("up", "space", KeyboardInterrupt())
        self.assertEqual((code, out, err), (130, "Stopped.\n" + NOTHING, ""))
        self.assertFalse(screen.open)
        self.assertEqual(self.tree(), before)
        code, screen, out, err = self.run_menu("up", "space", "s", "space", KeyboardInterrupt())
        self.assertEqual((code, out, err), (130, "Stopped.\n" + WROTE, ""))
        self.assertIs(self.saved()["settings_reset"], True)
        self.assertFilesAgree()

    def test_being_told_to_end_stops_the_same_way(self):
        before = self.tree()
        for stop, expected in ((menu_screen.Stopped(15), 143), (menu_screen.Stopped(), 129)):
            code, screen, out, err = self.run_menu("up", "space", stop)
            self.assertEqual((code, out, err), (expected, "Stopped.\n" + NOTHING, ""))
            self.assertFalse(screen.open)
        self.assertEqual(self.tree(), before)

    def test_a_lost_terminal_does_not_stop_the_program_from_ending(self):
        class Gone(io.StringIO):
            def write(self, text):
                raise OSError(errno.EIO, "Input/output error")

        screen = FakeScreen(menu_screen.Stopped())
        paths = ["--options", str(self.options), "--build-yaml", str(self.build_yaml)]
        with redirect_stdout(Gone()), redirect_stderr(io.StringIO()):
            self.assertEqual(ui.main(paths, screen=screen), 129)

    def test_an_error_in_the_menu_leaves_the_screen_before_it_is_reported(self):
        before = self.tree()
        screen = FakeScreen("up", "space", RuntimeError("broken"))
        with self.assertRaisesRegex(RuntimeError, "broken"):
            self.run_main(screen=screen)
        self.assertEqual((screen.entered, screen.open), (1, False))
        self.assertEqual(self.tree(), before)

    def test_nothing_is_drawn_again_while_nothing_happens(self):
        code, screen, _, _ = self.run_menu(None, None, "down", None, "q")
        self.assertEqual(code, 0)
        self.assertEqual(len(screen.frames), 2)

    def test_a_new_window_size_draws_the_menu_again(self):
        screen = FakeScreen(None, None, "q")
        screen.steps[1] = lambda: setattr(screen, "window", (100, 30))
        self.assertEqual(self.run_main(screen=screen)[0], 0)
        self.assertEqual([len(frame) for frame in screen.frames], [24, 30])
        self.assertEqual({len(plain(line)) for line in screen.raw[1]}, {100})

    def test_no_key_acts_while_the_window_is_too_small_to_show_the_menu(self):
        before = self.tree()
        screen = FakeScreen("up", "space", "s", "q", None, "q", size=(60, 10))
        screen.steps[4] = lambda: setattr(screen, "window", (80, 24))
        code, out, err = self.run_main(screen=screen)
        self.assertEqual((code, out, err), (0, NOTHING, ""))
        self.assertEqual(screen.steps, [])
        self.assertEqual(screen.frames[0][0], "The menu needs a window of at least 80 by 11.")
        self.assertEqual(screen.frames[-1][4][:27], "  [x] Prospector, nice!nano")
        self.assertEqual(screen.status(), "3 images to build")
        self.assertEqual(self.tree(), before)

    def test_theme_colors_come_from_the_generated_theme_list(self):
        folder = self.root / "config/dongle_prospector_operator_themes"
        folder.mkdir()
        colors = {"wpm_text": "010203", "mod_row_active": "0a0b0c", "caps": "112233"}
        colors["battery_fill"] = "fffefd"
        entry = '{ .id = "synthwave", .palette = { \\\n' + "".join(
            f"    .{role} = 0x{color}, \\\n" for role, color in colors.items()
        )
        (folder / "operator_themes.generated.h").write_text(entry + "} }, \\\n")
        with mock.patch.dict(os.environ, {"COLORTERM": "truecolor"}):
            os.environ.pop("NO_COLOR", None)
            code, screen, _, _ = self.run_menu("q")
        self.assertEqual(code, 0)
        row = screen.raw[0][12]
        for painted in ("48;2;1;2;3m", "48;2;10;11;12m", "48;2;17;34;51m", "48;2;255;254;253m"):
            self.assertIn(painted + "  ", row)

    def test_without_a_theme_list_the_menu_shows_names_only(self):
        for make in (lambda path: None, lambda path: path.mkdir(parents=True)):
            make(self.root / ui.THEME_LIST)
            with mock.patch.dict(os.environ, {"COLORTERM": "truecolor"}):
                os.environ.pop("NO_COLOR", None)
                code, screen, _, _ = self.run_menu("q")
            self.assertEqual(code, 0)
            row = screen.raw[0][12]
            self.assertEqual(row.count("48;2;0;0;0m"), row.count("48;2"))
            self.assertIn("< Synthwave >", screen.frames[0][12])

    def test_no_color_is_asked_for_through_the_environment(self):
        with mock.patch.dict(os.environ, {"NO_COLOR": "1", "COLORTERM": "truecolor"}):
            code, screen, _, _ = self.run_menu("q")
        self.assertEqual(code, 0)
        drawn = "".join(screen.raw[0])
        self.assertNotIn("38;", drawn)
        self.assertNotIn("48;", drawn)
        self.assertIn("\x1b[0;7m", screen.raw[0][4])

    def test_oddly_named_keymap_files_are_not_offered(self):
        for name in ("my keymap", "esc\x1b[31m", "-rf", "tab\there"):
            (self.root / f"config/keymaps/{name}.keymap").touch()
        code, screen, _, _ = self.run_menu("q")
        self.assertEqual(code, 0)
        offered = ["[x] colemak_dh", "[ ] qwerty", "[ ] canary", "[ ] focal", "[ ] graphite"]
        self.assertEqual(
            [line[38:] for line in screen.frames[0][3:10]], ["Keymaps", *offered, ""]
        )
        self.assertNotIn("?", "".join(screen.frames[0]))

    def test_without_keymap_files_only_settings_reset_can_be_built(self):
        self.write(options_with(settings_reset=True))
        for path in (self.root / "config/keymaps").iterdir():
            path.unlink()
        (self.root / "config/keymaps/my keymap.keymap").touch()
        before = self.tree()
        code, screen, out, err = self.run_menu("space", "s", "q")
        self.assertEqual((code, out, err), (0, WROTE, ""))
        self.assertEqual(
            screen.message(1),
            "No keymap files in config/keymaps, so only Settings reset can be built.",
        )
        self.assertEqual(self.tree(), before)
        self.assertEqual(self.run_main("--show"), (0, "Settings reset firmware: on\n", ""))

    def test_save_asks_before_overwriting_a_hand_edit(self):
        self.build_yaml.write_text("# edited by hand\n", encoding="utf-8")
        before = self.tree()
        for answer in ("n", "enter", "s", "esc"):
            with self.subTest(answer=answer):
                code, screen, out, err = self.run_menu("up", "space", "s", answer, "q", "y")
                self.assertEqual((code, out, err), (0, NOTHING, ""))
                self.assertEqual(screen.message(3), OVERWRITE)
                self.assertEqual(screen.message(4), "Nothing was written.")
                self.assertEqual(screen.status(4), "Unsaved changes, 4 images to build")
                self.assertEqual(self.tree(), before)
        code, screen, out, err = self.run_menu("up", "space", "s", "Y", "q")
        self.assertEqual((code, out, err), (0, WROTE, ""))
        self.assertEqual(screen.message(), "Saved. The next build makes 4 images.")
        self.assertIs(self.saved()["settings_reset"], True)
        self.assertFilesAgree()

    def test_save_asks_only_once_about_a_file_it_then_wrote(self):
        self.build_yaml.write_text("# edited by hand\n", encoding="utf-8")
        code, screen, out, _ = self.run_menu("s", "y", "up", "space", "s", "q")
        self.assertEqual((code, out), (0, WROTE))
        self.assertEqual(screen.message(1), OVERWRITE)
        self.assertEqual(screen.message(), "Saved. The next build makes 4 images.")
        self.assertFilesAgree()

    @unittest.skipIf(os.geteuid() == 0, "root can read any file")
    def test_save_asks_before_overwriting_a_build_yaml_it_cannot_read(self):
        self.lock(self.build_yaml, 0)
        identity = self.build_yaml.stat().st_ino
        options = self.options.read_bytes()
        code, screen, out, err = self.run_menu("up", "space", "s", "n", "q", "y")
        self.assertEqual((code, out, err), (0, NOTHING, ""))
        self.assertEqual(screen.message(3), OVERWRITE_UNREADABLE)
        self.assertEqual(self.build_yaml.stat().st_ino, identity)
        self.assertEqual(self.build_yaml.stat().st_mode & 0o777, 0)
        self.assertEqual(self.options.read_bytes(), options)

        code, screen, out, _ = self.run_menu("up", "space", "s", "y", "q")
        self.assertEqual((code, out), (0, WROTE))
        self.assertEqual(screen.message(3), OVERWRITE_UNREADABLE)
        self.assertIs(self.saved()["settings_reset"], True)
        # Written for its owner to read, whatever the old file allowed.
        self.assertEqual(self.build_yaml.stat().st_mode & 0o777, 0o400)
        self.assertFilesAgree()

    def test_the_question_names_the_build_list_in_use(self):
        self.use_release_files()
        self.build_yaml.write_text("# edited by hand\n", encoding="utf-8")
        before = self.tree()
        code, screen, out, _ = self.run_menu("s", "n", "q")
        self.assertEqual((code, out), (0, NOTHING))
        self.assertEqual(
            screen.message(1), "release-build.yaml was edited by hand. Overwrite it? [y/N]"
        )
        self.assertEqual(self.tree(), before)

    def test_save_does_not_ask_when_build_yaml_is_as_generated_or_missing(self):
        code, screen, out, _ = self.run_menu("up", "space", "s", "q")
        self.assertEqual((code, out), (0, WROTE))
        self.build_yaml.unlink()
        code, screen, out, _ = self.run_menu("up", "space", "s", "q")
        self.assertEqual((code, out), (0, WROTE))
        self.assertNotIn("Overwrite", "\n".join(map("\n".join, screen.frames)))
        self.assertFilesAgree()

    def test_missing_options_file_starts_from_the_default(self):
        self.options.unlink()
        self.build_yaml.unlink()
        code, screen, out, _ = self.run_menu("s", "q")
        self.assertEqual((code, out), (0, WROTE))
        self.assertEqual(screen.frames[0][4][:27], "  [x] Prospector, nice!nano")
        self.assertEqual(self.saved(), model.default_options())
        self.assertEqual(self.options.stat().st_mode & 0o777, 0o644)
        self.assertEqual(self.build_yaml.stat().st_mode & 0o777, 0o644)
        self.assertFilesAgree()

    def test_link_targets_are_refused_before_the_screen_is_taken(self):
        elsewhere = self.root / "elsewhere"
        for path in (self.build_yaml, self.options):
            with self.subTest(path.name):
                self.write(model.default_options())
                elsewhere.write_bytes(path.read_bytes())
                path.unlink()
                path.symlink_to(elsewhere)
                before = self.tree()
                screen = FakeScreen()
                self.assertEqual(
                    self.run_main(screen=screen),
                    (2, "", f"configure-build: {path.name}: {LINK}\n"),
                )
                self.assertEqual(screen.entered, 0)
                self.assertEqual(self.tree(), before)
                path.unlink()

    def test_a_build_yaml_that_is_not_a_file_is_refused_before_the_screen_is_taken(self):
        self.build_yaml.unlink()
        self.build_yaml.mkdir()
        before = self.tree()
        screen = FakeScreen()
        self.assertEqual(
            self.run_main(screen=screen),
            (2, "", "configure-build: build.yaml: is not a file; nothing written\n"),
        )
        self.assertEqual(screen.entered, 0)
        self.assertEqual(self.tree(), before)

    def test_a_save_that_fails_says_so_on_the_message_line_and_at_the_end(self):
        elsewhere = self.root / "elsewhere"

        def link(path):
            elsewhere.write_bytes(path.read_bytes())
            path.unlink()
            path.symlink_to(elsewhere)

        for path in (self.build_yaml, self.options):
            with self.subTest(path.name):
                self.write(model.default_options())
                contents = (self.options.read_bytes(), self.build_yaml.read_bytes())
                # The link appears while the menu is open, after the file was read.
                steps = ("up", "space", lambda: link(path), "s", "down", "q", "y")
                code, screen, out, err = self.run_menu(*steps)
                problem = f"{path.name}: {LINK}"
                self.assertEqual((code, out, err), (2, NOTHING, f"configure-build: {problem}\n"))
                self.assertEqual(screen.message(3), problem)
                self.assertEqual(screen.status(3), "Unsaved changes, 4 images to build")
                self.assertEqual(screen.message(4), "", "the menu goes on")
                self.assertTrue(path.is_symlink())
                self.assertEqual(
                    (self.options.read_bytes(), self.build_yaml.read_bytes()), contents
                )
                self.assertEqual(len(self.tree()), len(KEYMAPS) + 3)
                path.unlink()

    def test_a_save_that_works_after_one_that_failed_ends_well(self):
        real, targets = os.replace, []

        def replace(source, target):
            targets.append(target)
            if len(targets) == 1:
                raise OSError(errno.EIO, "Input/output error")
            real(source, target)

        with mock.patch.object(os, "replace", side_effect=replace):
            code, screen, out, err = self.run_menu("up", "space", "s", "s", "q")
        self.assertEqual((code, out, err), (0, WROTE, ""))
        self.assertIn("cannot save", screen.message(3))
        self.assertEqual(screen.status(3), "Unsaved changes, 4 images to build")
        self.assertEqual(screen.message(), "Saved. The next build makes 4 images.")
        self.assertFilesAgree()

    @unittest.skipIf(os.geteuid() == 0, "root can write anywhere")
    def test_save_leaves_the_options_alone_when_build_yaml_cannot_be_written(self):
        folder = self.root / "read-only"
        folder.mkdir()
        self.build_yaml = self.build_yaml.rename(folder / "build.yaml")
        # The header names the file, so a list in another place is made again.
        self.assertEqual(self.run_main("--from-file")[0], 0)
        self.lock(folder, 0o555)
        before = self.tree()
        code, screen, out, err = self.run_menu("up", "space", "s", "q", "y")
        problem = "build.yaml: cannot save (Permission denied); nothing written"
        self.assertEqual((code, out, err), (2, NOTHING, f"configure-build: {problem}\n"))
        self.assertEqual(screen.message(3), problem)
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
            code, screen, out, err = self.run_menu("up", "space", "s", "q", "y")
        self.assertEqual(ready, [[".build-options.json", ".build.yaml"]])
        problem = "build-options.json: cannot save (Input/output error); nothing written"
        self.assertEqual((code, out, err), (2, NOTHING, f"configure-build: {problem}\n"))
        self.assertEqual(screen.message(3), problem)
        self.assertEqual(self.tree(), before)

    def partial_save(self):
        """Save with a system that replaces the first file and fails on the second."""
        real, targets = os.replace, []

        def replace(source, target):
            targets.append(Path(target).name)
            if len(targets) == 2:
                raise OSError(errno.EIO, "Input/output error")
            real(source, target)

        with mock.patch.object(os, "replace", side_effect=replace):
            code, screen, out, err = self.run_menu("up", "space", "s", "q", "y")
        return code, screen, out, err, targets

    def test_save_says_when_only_the_options_file_was_replaced(self):
        old_yaml = self.build_yaml.read_bytes()
        code, screen, out, err, targets = self.partial_save()
        self.assertEqual(targets, ["build-options.json", "build.yaml"])
        problem = (
            "build-options.json was saved, but build.yaml was not (Input/output error);"
            " run python3 scripts/configure-build.py --from-file to write it"
        )
        self.assertEqual((code, out, err), (2, NOTHING, f"configure-build: {problem}\n"))
        self.assertEqual(screen.message(3), problem, "all of it, on two lines")
        self.assertEqual(screen.frames[3][22][:9], " ↑↓ move ")
        self.assertIs(self.saved()["settings_reset"], True)
        self.assertEqual(self.build_yaml.read_bytes(), old_yaml)
        self.assertEqual(len(self.tree()), len(KEYMAPS) + 2)
        self.assertEqual(self.run_main("--from-file")[0], 0)
        self.assertFilesAgree()

    def test_partial_save_suggests_a_command_for_the_files_in_use(self):
        self.use_release_files()
        code, screen, out, err, _ = self.partial_save()
        problem = (
            "release-options.json was saved, but release-build.yaml was not"
            f" (Input/output error); run {RELEASE_COMMAND} --from-file to write it"
        )
        self.assertEqual((code, err), (2, f"configure-build: {problem}\n"))
        shown = screen.message(3)
        self.assertTrue(shown.endswith("…"), "three lines of text do not fit in two")
        self.assertTrue(problem.startswith(shown[:-1]))
        self.assertEqual(self.run_main("--from-file")[0], 0)
        self.assertFilesAgree()

    def test_save_checks_what_the_menu_holds_before_writing(self):
        # The menu cannot produce this; whatever it holds is checked anyway.
        unknown = options_with({"kind": "bt", "keymaps": ["dvorak"]})
        before = self.tree()
        with mock.patch.object(menu_state.Menu, "options", return_value=unknown):
            code, screen, out, err = self.run_menu("s", "q")
        self.assertEqual((code, out), (2, NOTHING))
        self.assertTrue(err.startswith("configure-build: setups[0].keymaps:"), err)
        self.assertTrue(screen.message(1).startswith("setups[0].keymaps:"))
        self.assertEqual(self.tree(), before)

    def test_save_keeps_the_mode_each_file_had(self):
        for options_mode, yaml_mode in ((0o600, 0o664), (0o664, 0o600)):
            with self.subTest(options=oct(options_mode), build_yaml=oct(yaml_mode)):
                self.write(model.default_options())
                self.options.chmod(options_mode)
                self.build_yaml.chmod(yaml_mode)
                code, _, _, _ = self.run_menu("up", "space", "s", "q")
                self.assertEqual(code, 0)
                self.assertIs(self.saved()["settings_reset"], True)
                self.assertEqual(self.options.stat().st_mode & 0o777, options_mode)
                self.assertEqual(self.build_yaml.stat().st_mode & 0o777, yaml_mode)


class BuildKeyTests(TemporaryRepoTests):
    """B saves, gives the terminal back and starts the shared local build."""

    def builder(self, code=0):
        calls = []

        def build(firmware):
            calls.append(
                (firmware, self.screen.open, self.saved(), self.run_main("--check")[0])
            )
            print("the build's own words")
            return code

        return build, calls

    def run_build_key(self, *keys, code=0):
        build, calls = self.builder(code)
        self.screen = FakeScreen(*keys)
        result = self.run_main(screen=self.screen, build=build)
        self.assertEqual(self.screen.steps, [], "the keys were not used up")
        return (*result, calls)

    def test_b_saves_then_builds_after_the_terminal_is_back(self):
        for code in (0, 7):
            with self.subTest(code=code):
                self.write(model.default_options())
                result, out, err, calls = self.run_build_key("up", "space", "b", code=code)
                self.assertEqual((result, err), (code, ""))
                self.assertEqual(out, WROTE + "the build's own words\n")
                expected = options_with(prospector(), settings_reset=True)
                self.assertEqual(calls, [(self.root, False, expected, 0)])

    def test_b_works_from_the_options_and_in_capitals(self):
        result, out, _, calls = self.run_build_key("tab", "down", "space", "B")
        self.assertEqual((result, len(calls)), (0, 1))
        self.assertEqual(calls[0][2]["setups"][0]["keymaps"], ["colemak_dh", "qwerty"])

    def test_the_build_that_runs_is_the_one_the_theme_editor_runs(self):
        screen = FakeScreen("b")
        with mock.patch.object(ui.local_build, "run_build", return_value=5) as shared:
            code, out, err = self.run_main(screen=screen)
        self.assertEqual((code, out, err), (5, WROTE, ""))
        shared.assert_called_once_with(self.root)

    def test_b_asks_before_overwriting_a_hand_edit_and_builds_only_on_yes(self):
        self.build_yaml.write_text("# edited by hand\n", encoding="utf-8")
        before = self.tree()
        result, out, err, calls = self.run_build_key("b", "n", "q")
        self.assertEqual((result, out, err, calls), (0, NOTHING, "", []))
        self.assertEqual(self.screen.message(1), OVERWRITE)
        self.assertEqual(self.screen.message(2), "Nothing was written.")
        self.assertEqual(self.tree(), before)
        result, out, err, calls = self.run_build_key("b", "y")
        self.assertEqual((result, len(calls)), (0, 1))
        self.assertEqual(calls[0][3], 0, "the build list was written before the build")

    def test_b_does_not_build_when_the_save_fails(self):
        with mock.patch.object(os, "replace", side_effect=OSError(errno.EIO, "Input/output error")):
            result, out, err, calls = self.run_build_key("b", "q")
        problem = "build-options.json: cannot save (Input/output error); nothing written"
        self.assertEqual((result, out, calls), (2, NOTHING, []))
        self.assertEqual(err, f"configure-build: {problem}\n")
        self.assertEqual(self.screen.message(1), problem)

    def test_b_refuses_a_build_list_the_local_build_does_not_read(self):
        self.use_release_files()
        before = self.tree()
        result, out, err, calls = self.run_build_key("up", "space", "b", "q", "y")
        self.assertEqual((result, out, err, calls), (0, NOTHING, "", []))
        self.assertEqual(
            self.screen.message(3),
            "The local build reads build.yaml, not release-build.yaml. Use S to save.",
        )
        self.assertEqual(self.screen.status(3), "Unsaved changes, 4 images to build")
        self.assertEqual(self.tree(), before)

    def test_ctrl_c_or_the_end_of_input_in_the_build_ends_without_a_traceback(self):
        for stop in (KeyboardInterrupt(), EOFError()):
            with self.subTest(type(stop).__name__):
                self.write(model.default_options())

                def build(firmware):
                    print("Build firmware now? [y/N]: ", end="")
                    raise stop

                screen = FakeScreen("b")
                code, out, err = self.run_main(screen=screen, build=build)
                self.assertEqual((code, err), (130, ""))
                self.assertEqual(out, WROTE + "Build firmware now? [y/N]: \nStopped.\n")
                self.assertFalse(screen.open)
                self.assertFilesAgree()


if __name__ == "__main__":
    unittest.main()
