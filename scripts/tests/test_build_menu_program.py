"""The build menu as a user gets it: the real script on a real pty."""

import fcntl
import json
import os
from pathlib import Path
import pty
import select
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build_options import menu_draw, menu_state, model
from terminal_grid import BLANK, Grid

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts/configure-build.py"
THEME_LIST = REPO / "config/dongle_prospector_operator_themes/operator_themes.generated.h"
KEYS = {
    "up": b"\x1b[A",
    "down": b"\x1b[B",
    "right": b"\x1b[C",
    "left": b"\x1b[D",
    "enter": b"\r",
    "space": b" ",
    "tab": b"\t",
    "esc": b"\x1b",
}
BEFORE = "before the menu"
LEAVE = "Leave without saving your changes? [y/N]"
# Runs the script with a change made to it first, as `python wrapper.py args`.
WRAPPER = """\
import importlib.util
from pathlib import Path
import sys

SCRIPT = Path({script!r})
sys.path.insert(0, str(SCRIPT.parent))
spec = importlib.util.spec_from_file_location("configure_build", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
"""
BREAKS_WHILE_DRAWING = """
from build_options import menu_draw

real, calls = menu_draw.frame, []


def frame(*arguments):
    calls.append(1)
    if len(calls) == 2:
        raise RuntimeError("broken while drawing")
    return real(*arguments)


menu_draw.frame = frame
raise SystemExit(tool.main(sys.argv[1:]))
"""
BUILDS_NOTHING = """
import termios

tool.REPO_ROOT = Path({root!r})


def build(firmware):
    flags = termios.tcgetattr(0)[3]
    echo, lines = bool(flags & termios.ECHO), bool(flags & termios.ICANON)
    print("PRETEND BUILD in", firmware.name, "echo", echo, "lines", lines)
    return 7


raise SystemExit(tool.main([], build=build))
"""


class ProgramCase(unittest.TestCase):
    columns, lines = 80, 24

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.options = self.root / "build-options.json"
        self.build_yaml = self.root / "build.yaml"
        self.keymaps = model.available_keymaps(REPO)
        self.colors_of = menu_draw.swatches(THEME_LIST.read_text(encoding="utf-8"))
        self.mode = "24bit"
        self.process = None
        self.raw = b""
        self.write(model.default_options())

    def arguments(self):
        return ["--options", str(self.options), "--build-yaml", str(self.build_yaml)]

    def write(self, options):
        """Both files as the script itself writes them, and the menu they open as."""
        self.options.write_text(json.dumps(options, indent=2) + "\n", encoding="utf-8")
        made = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--from-file", *self.arguments()],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(made.returncode, 0, made.stderr)
        self.menu = menu_state.Menu(model.validate(options, self.keymaps), self.keymaps)

    def environment(self, **changes):
        environment = {
            key: value
            for key, value in os.environ.items()
            if key not in ("NO_COLOR", "COLORTERM")
        }
        return {**environment, "TERM": "xterm-256color", "COLORTERM": "truecolor", **changes}

    def resize(self, columns, lines):
        self.columns, self.lines = columns, lines
        size = struct.pack("HHHH", lines, columns, 0, 0)
        fcntl.ioctl(self.master, termios.TIOCSWINSZ, size)

    def start(self, command=None, environment=None, grid=None):
        self.master, self.slave = pty.openpty()
        self.addCleanup(os.close, self.master)
        self.addCleanup(os.close, self.slave)
        self.resize(self.columns, self.lines)
        self.grid = grid or Grid(self.columns, self.lines)
        os.write(self.slave, BEFORE.encode() + b"\r\n")
        self.before = termios.tcgetattr(self.slave)
        self.errors = tempfile.TemporaryFile()
        self.addCleanup(self.errors.close)
        command = command or [str(SCRIPT), *self.arguments()]
        self.process = subprocess.Popen(
            [sys.executable, "-B", *command],
            stdin=self.slave,
            stdout=self.slave,
            stderr=self.errors,
            cwd=self.root,
            env=environment or self.environment(),
        )
        self.addCleanup(self.stop)

    def stop(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait(10)

    def wrapper(self, body):
        path = self.root / "wrapper.py"
        path.write_text(WRAPPER.format(script=str(SCRIPT)) + body, encoding="utf-8")
        return str(path)

    def read(self, wait=0.02):
        while select.select([self.master], [], [], wait)[0]:
            try:
                data = os.read(self.master, 65536)
            except OSError:
                break
            self.raw += data
            self.grid.feed(data)

    def wait(self, reached, what):
        """Read what the program draws until the window is as `reached` says."""
        deadline = time.monotonic() + 10
        while True:
            self.read()
            if reached():
                return
            if time.monotonic() > deadline or self.process.poll() is not None:
                self.read()
                if reached():
                    return
                shown = "\n".join(self.grid.text())
                self.fail(f"the window never showed {what}:\n{shown}\n{self.stderr()}")

    def drawn(self, menu=None, columns=None, lines=None):
        """A window with exactly the frame of `menu`, drawn where it would be."""
        columns, lines = columns or self.columns, lines or self.lines
        frame = menu_draw.frame(menu or self.menu, columns, lines, self.mode, self.colors_of)
        window = Grid(self.grid.columns, self.grid.lines)
        placed = "".join(f"\x1b[{row};1H{line}" for row, line in enumerate(frame, 1))
        window.feed(placed.encode())
        return window.cells

    def expect(self, what="the menu as it should be now"):
        """The window holds the frame of the menu, cell for cell, and nothing else."""
        self.wait(lambda: self.grid.cells == self.drawn(), what)
        self.assertTrue(self.grid.alternate)
        self.assertFalse(self.grid.cursor_visible)

    def type(self, data):
        os.write(self.master, data)

    def press(self, *names):
        """Press keys one at a time; after each the window must show the result."""
        for name in names:
            self.type(KEYS.get(name, name.encode()))
            self.menu.press(name)
            self.expect(f"the menu after {name}")

    def finish(self):
        """Wait for the program to end; its exit code, with the window read out."""
        try:
            code = self.process.wait(10)
        except subprocess.TimeoutExpired:
            self.read()
            self.fail("the program did not end:\n" + "\n".join(self.grid.text()))
        self.read(0.1)
        return code

    def stderr(self):
        self.errors.seek(0)
        return self.errors.read().decode()

    def assertTerminalIsBack(self):
        self.assertFalse(self.grid.alternate)
        self.assertTrue(self.grid.cursor_visible)
        self.assertEqual(self.grid.text()[0], BEFORE)
        self.assertEqual(termios.tcgetattr(self.slave), self.before)
        self.assertEqual((self.grid.entered, self.grid.scrolled), (1, 0))
        self.assertEqual(self.grid.unknown, [])

    def after_the_menu(self):
        """What the program printed once the terminal was back, as lines."""
        return [line for line in self.grid.text()[1:] if line]

    def saved(self):
        return json.loads(self.options.read_text(encoding="utf-8"))

    def check(self):
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--check", *self.arguments()],
            capture_output=True,
            timeout=30,
        ).returncode


class ScreenTests(ProgramCase):
    def test_the_first_screen_is_the_approved_frame_in_full_color(self):
        self.start()
        self.expect()
        self.assertIn(b"48;2;5;217;232", self.raw, "the bar of the row in use")
        self.assertIn(b"48;2;255;42;109m  ", self.raw, "the first color of the theme")
        self.assertEqual(self.grid.text()[1][2:20], "Charybdis firmware")
        self.assertNotIn(None, {cell[2] for row in self.grid.cells for cell in row})
        self.type(b"q")
        self.assertEqual(self.finish(), 0)
        self.assertTerminalIsBack()
        self.assertEqual(self.after_the_menu(), ["Nothing was saved."])
        self.assertEqual(self.stderr(), "")

    def test_every_key_draws_the_one_screen_again_in_place(self):
        self.start()
        self.expect()
        self.press("space")
        self.assertIn("Keep at least one set", self.grid.text()[21])
        self.press("down", "space", "tab", "down", "space", "space", "space")
        self.press(*["down"] * 5, "right", "right", "left", "up", "right", "down")
        self.press("left", "esc", "up", "up", "enter", "tab", "up", "space", "right")
        self.press("up", "up", "space", "left", "down", "down", "down", "space")
        self.press("down", "tab", "down", "down", "down", "right")
        self.assertEqual((self.grid.entered, self.grid.scrolled), (1, 0))
        self.assertEqual(self.grid.unknown, [])
        self.assertNotIn(b"\n", self.raw[self.raw.index(b"\x1b[?1049h") :])
        self.press("q")
        self.assertIn(LEAVE, self.grid.text()[21])
        self.type(b"y")
        self.assertEqual(self.finish(), 0)
        self.assertTerminalIsBack()
        self.assertEqual(self.after_the_menu(), ["Nothing was saved."])

    def test_the_quit_question_is_on_the_message_line(self):
        self.start()
        self.expect()
        self.press("up", "space", "q")
        self.assertEqual(self.grid.text()[21], "  " + LEAVE)
        self.press("n")
        self.assertEqual(self.grid.text()[21], "")
        self.assertIn("Unsaved changes, 4 images to build", self.grid.text()[1])
        self.press("q")
        self.type(b"Y")
        self.assertEqual(self.finish(), 0)
        self.assertTerminalIsBack()
        self.assertEqual(self.saved(), model.default_options())

    def test_save_says_so_and_stays_and_the_files_are_written(self):
        before = self.options.read_bytes(), self.build_yaml.read_bytes()
        self.start()
        self.expect()
        self.type(b"s")
        self.menu.saved()
        self.expect("the menu after an unchanged save")
        self.assertEqual(
            self.grid.text()[21], "  Saved. The next build makes 3 images."
        )
        self.assertEqual((self.options.read_bytes(), self.build_yaml.read_bytes()), before)
        self.press("up", "space")
        self.type(b"S")
        self.menu.saved()
        self.expect("the menu after the second save")
        self.assertIn("4 images", self.grid.text()[21])
        self.assertNotIn("Unsaved", self.grid.text()[1])
        self.type(b"q")
        self.assertEqual(self.finish(), 0)
        self.assertTerminalIsBack()
        self.assertEqual(
            self.after_the_menu(), [f"Wrote {self.options}", f"Wrote {self.build_yaml}"]
        )
        self.assertIs(self.saved()["settings_reset"], True)
        self.assertEqual(self.check(), 0)

    @unittest.skipIf(os.geteuid() == 0, "root can write anywhere")
    def test_a_save_that_fails_is_on_the_message_line(self):
        folder = self.root / "read-only"
        folder.mkdir()
        self.build_yaml = folder / "build.yaml"
        self.write(model.default_options())
        folder.chmod(0o555)
        self.addCleanup(folder.chmod, 0o755)
        before = self.options.read_bytes(), self.build_yaml.read_bytes()
        self.start()
        self.expect()
        self.press("up", "space")
        self.type(b"s")
        problem = "build.yaml: cannot save (Permission denied); nothing written"
        self.menu.say(problem)
        self.expect("the menu with the reason on the message line")
        self.assertEqual(self.grid.text()[21], "  " + problem)
        self.press("q")
        self.type(b"y")
        self.assertEqual(self.finish(), 2)
        self.assertTerminalIsBack()
        self.assertEqual(self.after_the_menu(), ["Nothing was saved."])
        self.assertEqual(self.stderr(), f"configure-build: {problem}\n")
        self.assertEqual((self.options.read_bytes(), self.build_yaml.read_bytes()), before)


class WayOutTests(ProgramCase):
    def test_ctrl_c_gives_the_terminal_back(self):
        self.start()
        self.expect()
        self.press("up", "space")
        self.type(b"\x03")
        self.assertEqual(self.finish(), 130)
        self.assertTerminalIsBack()
        self.assertEqual(self.after_the_menu(), ["Stopped.", "Nothing was saved."])
        self.assertEqual(self.saved(), model.default_options())

    def test_a_signal_gives_the_terminal_back(self):
        for number, code in (
            (signal.SIGINT, 130),
            (signal.SIGTERM, 143),
            (signal.SIGHUP, 129),
        ):
            with self.subTest(signal.Signals(number).name):
                self.menu = menu_state.Menu(model.default_options(), self.keymaps)
                self.start()
                self.expect()
                self.press("down", "space", "tab")
                self.process.send_signal(number)
                self.assertEqual(self.finish(), code)
                self.assertTerminalIsBack()
                self.assertEqual(self.after_the_menu(), ["Stopped.", "Nothing was saved."])
                self.assertEqual(self.stderr(), "")

    def test_an_error_gives_the_terminal_back_before_it_is_reported(self):
        self.start([self.wrapper(BREAKS_WHILE_DRAWING), *self.arguments()])
        self.expect()
        self.type(KEYS["down"])
        self.assertEqual(self.finish(), 1)
        self.assertTerminalIsBack()
        self.assertEqual(self.after_the_menu(), [])
        self.assertIn("RuntimeError: broken while drawing", self.stderr())

    def test_a_terminal_that_goes_away_ends_the_program(self):
        self.start()
        self.expect()
        os.close(self.master)
        self.master = os.open(os.devnull, os.O_RDONLY)
        try:
            code = self.process.wait(10)
        except subprocess.TimeoutExpired:
            self.fail("the program went on without a terminal")
        self.assertIn(code, (129, -signal.SIGHUP))
        self.assertNotIn("Traceback", self.stderr())

    def test_b_saves_gives_the_terminal_back_and_then_builds(self):
        (self.root / "config/keymaps").mkdir(parents=True)
        for name in self.keymaps:
            (self.root / f"config/keymaps/{name}.keymap").touch()
        # No files yet: the menu opens on the defaults and B writes both.
        self.options.unlink()
        self.build_yaml.unlink()
        self.colors_of = {}
        self.start([self.wrapper(BUILDS_NOTHING.format(root=str(self.root)))])
        self.expect()
        self.press("up", "space")
        self.type(b"b")
        self.assertEqual(self.finish(), 7)
        self.assertTerminalIsBack()
        self.assertEqual(
            self.after_the_menu(),
            [
                "Wrote build-options.json",
                "Wrote build.yaml",
                f"PRETEND BUILD in {self.root.name} echo True lines True",
            ],
        )
        self.assertIs(self.saved()["settings_reset"], True)
        self.assertIn("settings_reset", self.build_yaml.read_text(encoding="utf-8"))


class ColorTests(ProgramCase):
    def test_no_color_keeps_the_one_screen_and_marks_the_rows(self):
        self.mode = None
        self.start(environment=self.environment(NO_COLOR="1"))
        self.expect()
        self.press("down", "space", "tab", "down", "down", "space", "esc", "up")
        self.assertNotIn(b"38;", self.raw)
        self.assertNotIn(b"48;", self.raw)
        self.assertEqual((self.grid.entered, self.grid.scrolled), (1, 0))
        self.press("tab")
        reverse, bold = frozenset({7}), frozenset({1})
        self.assertEqual({cell[3] for cell in self.grid.cells[4][37:79]}, {reverse})
        self.assertEqual({cell[3] for cell in self.grid.cells[4][1:37]}, {bold})
        self.assertEqual(self.grid.cells[5][2][3], frozenset())
        self.type(b"q")
        self.type(b"y")
        self.assertEqual(self.finish(), 0)
        self.assertTerminalIsBack()

    def test_256_colors_where_the_terminal_does_not_report_more(self):
        self.mode = "256"
        environment = self.environment()
        del environment["COLORTERM"]
        self.start(environment=environment)
        self.expect()
        self.press("tab", "down")
        self.assertNotIn(b"38;2;", self.raw)
        self.assertIn(b"48;5;44m", self.raw)
        self.type(b"q")
        self.assertEqual(self.finish(), 0)
        self.assertTerminalIsBack()


class WindowTests(ProgramCase):
    def test_a_short_window_scrolls_the_right_side(self):
        self.lines = 14
        self.start()
        self.expect()
        right = [line[38:] for line in self.grid.text()]
        self.assertEqual((right[1], right[11]), ("Keymaps", "↓ more"))
        self.assertEqual(self.grid.text()[13][:9], " ↑↓ move ")
        self.press("down", "tab", *["down"] * 10)
        right = [line[38:] for line in self.grid.text()]
        self.assertEqual((right[1], right[11]), ("↑ more", "[x] Hidden extra"))
        self.assertEqual(self.grid.scrolled, 0)
        self.type(b"q")
        self.assertEqual(self.finish(), 0)
        self.assertTerminalIsBack()

    def test_a_window_too_small_asks_for_a_larger_one_and_takes_no_keys(self):
        self.columns, self.lines = 60, 10
        before = self.options.read_bytes(), self.build_yaml.read_bytes()
        self.start(grid=Grid(80, 24))
        self.expect()
        self.assertEqual(
            self.grid.text(),
            [
                "The menu needs a window of at least 80 by 11.",
                "This one is 60 by 10. Make it larger, or press Ctrl-C to",
                "stop.",
                *[""] * 21,
            ],
        )
        self.type(KEYS["up"] + b" sq")
        self.resize(80, 24)
        self.expect("the untouched menu once the window is large enough")
        self.type(b"q")
        self.assertEqual(self.finish(), 0)
        self.assertTerminalIsBack()
        self.assertEqual(self.after_the_menu(), ["Nothing was saved."])
        self.assertEqual((self.options.read_bytes(), self.build_yaml.read_bytes()), before)

    def test_a_new_window_size_leaves_nothing_of_the_old_frame(self):
        self.start(grid=Grid(100, 30))
        self.expect()
        self.press("down", "tab")
        self.resize(100, 30)
        self.expect("the menu in a larger window")
        self.assertEqual(self.grid.text()[4][:27], "  [x] Prospector, nice!nano")
        self.assertEqual(self.grid.text()[3][40:47], "Keymaps")
        self.press("down")
        self.resize(80, 12)
        self.expect("the menu in a smaller window")
        empty = [[BLANK] * 20] * 12
        self.assertEqual([row[80:] for row in self.grid.cells[:12]], empty)
        self.assertEqual(self.grid.cells[12:], [[BLANK] * 100] * 18)
        self.resize(40, 12)
        self.expect("the request for a larger window")
        self.assertEqual(self.grid.text()[0], "The menu needs a window of at least 80")
        self.assertEqual(self.grid.text()[4:], [""] * 26)
        self.assertEqual(self.grid.scrolled, 0)
        self.type(b"\x03")
        self.assertEqual(self.finish(), 130)
        self.assertEqual((self.grid.entered, self.grid.unknown), (1, []))


if __name__ == "__main__":
    unittest.main()
