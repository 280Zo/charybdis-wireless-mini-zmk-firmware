import fcntl
import os
from pathlib import Path
import pty
import select
import signal
import struct
import sys
import termios
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build_options import menu_screen
from terminal_grid import Grid

LFLAG = 3
CTRL_C = b"\x03"


class DecodeTests(unittest.TestCase):
    def test_arrows_in_both_forms_a_terminal_sends(self):
        typed = b"\x1b[A\x1b[B\x1b[C\x1b[D\x1bOA\x1bOB\x1bOC\x1bOD"
        self.assertEqual(
            menu_screen.decode(typed),
            (["up", "down", "right", "left"] * 2, b""),
        )

    def test_the_keys_with_names(self):
        self.assertEqual(
            menu_screen.decode(b"\r\n\t sQ"),
            (["enter", "enter", "tab", "space", "s", "Q"], b""),
        )

    def test_an_escape_alone_waits_for_what_follows(self):
        self.assertEqual(menu_screen.decode(b"q\x1b"), (["q"], b"\x1b"))
        self.assertEqual(menu_screen.decode(b"\x1b["), ([], b"\x1b["))
        self.assertEqual(menu_screen.decode(b"\x1b[1;"), ([], b"\x1b[1;"))
        self.assertEqual(menu_screen.decode(b"\x1bO"), ([], b"\x1bO"))
        self.assertEqual(menu_screen.decode(b"\x1b" + b"[A"), (["up"], b""))

    def test_two_escapes_are_an_escape_and_what_follows(self):
        self.assertEqual(menu_screen.decode(b"\x1b\x1b[B"), (["esc", "down"], b""))
        self.assertEqual(menu_screen.decode(b"\x1b\x1b"), (["esc"], b"\x1b"))

    def test_other_sequences_are_one_key_that_means_nothing(self):
        for typed in (
            b"\x1b[3~",
            b"\x1b[1;5C",
            b"\x1b[Z",
            b"\x1b[<0;10;5M",
            b"\x1b[200~",
            b"\x1bOP",
            b"\x1bx",
            b"\x7f",
            b"\x01",
            b"\x1a",
            "é".encode(),
            "→".encode(),
            "😀".encode(),
            b"\xff",
        ):
            self.assertEqual(menu_screen.decode(typed), (["other"], b""), typed)
        self.assertEqual(
            menu_screen.decode(b"\x1b[1;5Cq" + "é".encode() + b"s"),
            (["other", "q", "other", "s"], b""),
        )

    def test_half_a_character_waits_for_the_rest(self):
        euro = "€".encode()
        self.assertEqual(menu_screen.decode(b"s" + euro[:2]), (["s"], euro[:2]))
        self.assertEqual(menu_screen.decode(euro[:2] + euro[2:]), (["other"], b""))

    def test_ctrl_c_is_named_so_that_it_can_stop_the_menu(self):
        self.assertEqual(menu_screen.decode(b"s\x03q"), (["s", "interrupt", "q"], b""))


class GridTests(unittest.TestCase):
    """The model of a window the other tests look at must itself be right."""

    def test_a_sequence_cut_anywhere_between_two_reads_is_still_one_sequence(self):
        written = "\x1b[2;3H\x1b[0;1;38;2;74;222;128;48;2;0;0;0mé→ok\x1b[0m".encode()
        for cut in range(len(written) + 1):
            grid = Grid(10, 3)
            grid.feed(written[:cut])
            grid.feed(written[cut:])
            self.assertEqual(grid.text(), ["", "  é→ok", ""], cut)
            self.assertEqual(
                grid.cells[1][2], ("é", "#4ade80", "#000000", frozenset({1})), cut
            )
            self.assertEqual(grid.unknown, [])

    def test_what_the_model_does_not_know_is_kept_for_the_test_to_refuse(self):
        grid = Grid(10, 3)
        grid.feed(b"a\x1b[5Ab\x1b[?7lc\x07")
        self.assertEqual(grid.text()[0], "abc")
        self.assertEqual(grid.unknown, ["\x1b[5A", "\x1b[?7l", "\x07"])

    def test_the_last_column_does_not_scroll_until_more_is_written(self):
        grid = Grid(3, 2)
        grid.feed(b"\x1b[2;1Habc")
        self.assertEqual((grid.text(), grid.scrolled), (["", "abc"], 0))
        grid.feed(b"d")
        self.assertEqual((grid.text(), grid.scrolled), (["abc", "d"], 1))


class PtyCase(unittest.TestCase):
    def setUp(self):
        self.master, self.slave = pty.openpty()
        self.open = {self.master, self.slave}
        self.addCleanup(self.close_all)
        self.resize(80, 24)
        self.before = termios.tcgetattr(self.slave)
        self.grid = Grid()
        self.raw = b""

    def close_all(self):
        for descriptor in list(self.open):
            self.close(descriptor)

    def close(self, descriptor):
        self.open.discard(descriptor)
        os.close(descriptor)

    def resize(self, columns, lines):
        size = struct.pack("HHHH", lines, columns, 0, 0)
        fcntl.ioctl(self.slave, termios.TIOCSWINSZ, size)

    def read(self):
        """Take what the screen wrote so far into the model of the window."""
        while select.select([self.master], [], [], 0.05)[0]:
            data = os.read(self.master, 65536)
            self.raw += data
            self.grid.feed(data)
        return self.grid

    def screen(self):
        return menu_screen.Screen(self.slave, self.slave)


class ScreenTests(PtyCase):
    def test_entering_takes_the_other_screen_and_reads_keys_one_by_one(self):
        with self.screen():
            grid = self.read()
            self.assertTrue(grid.alternate)
            self.assertFalse(grid.cursor_visible)
            now = termios.tcgetattr(self.slave)
            for flag in (termios.ICANON, termios.ECHO, termios.ISIG):
                self.assertFalse(now[LFLAG] & flag)
                self.assertTrue(self.before[LFLAG] & flag)
            self.assertFalse(now[0] & termios.IXON)

    def test_leaving_gives_the_terminal_back_as_it_was(self):
        os.write(self.slave, b"before\r\n")
        with self.screen() as screen:
            screen.show(["menu"], (80, 24))
            self.assertEqual(self.read().text()[0], "menu")
        grid = self.read()
        self.assertFalse(grid.alternate)
        self.assertTrue(grid.cursor_visible)
        self.assertEqual(grid.text()[:2], ["before", ""])
        self.assertEqual((grid.row, grid.column), (1, 0))
        self.assertEqual(termios.tcgetattr(self.slave), self.before)
        self.assertEqual(grid.unknown, [])
        self.assertTrue(self.raw.endswith(b"\x1b[?1049l"))

    def test_an_error_inside_gives_the_terminal_back_too(self):
        with self.assertRaisesRegex(RuntimeError, "broken"):
            with self.screen() as screen:
                screen.show(["menu"], (80, 24))
                raise RuntimeError("broken")
        grid = self.read()
        self.assertFalse(grid.alternate)
        self.assertTrue(grid.cursor_visible)
        self.assertEqual(termios.tcgetattr(self.slave), self.before)

    def test_show_draws_in_place_to_the_last_column_without_scrolling(self):
        with self.screen() as screen:
            first = [f"{number:02}".ljust(79, ".") + "|" for number in range(24)]
            screen.show(first, (80, 24))
            self.assertEqual(self.read().text(), first)
            second = [line.replace(".", " ") for line in first]
            screen.show(second, (80, 24))
            grid = self.read()
            self.assertEqual(grid.text(), second)
            self.assertEqual((grid.scrolled, grid.unknown), (0, []))
            self.assertEqual(self.raw.count(b"\x1b[2J"), 1)

    def test_a_new_window_size_clears_what_was_drawn_before(self):
        with self.screen() as screen:
            screen.show(["x" * 80] * 24, (80, 24))
            screen.show(["small"] * 3, (40, 3))
            grid = self.read()
            self.assertEqual(grid.text(), ["small"] * 3 + [""] * 21)
            self.assertEqual(self.raw.count(b"\x1b[2J"), 2)

    def test_size_is_the_window_as_it_is_now(self):
        with self.screen() as screen:
            self.assertEqual(screen.size(), (80, 24))
            self.resize(132, 43)
            self.assertEqual(screen.size(), (132, 43))

    def test_keys_come_as_names(self):
        with self.screen() as screen:
            os.write(self.master, b"\x1b[B \x1bOCs")
            self.assertEqual(screen.keys(), ["down", "space", "right", "s"])

    def test_no_key_within_the_wait_is_no_key(self):
        with self.screen() as screen:
            started = time.monotonic()
            self.assertEqual(screen.keys(0.05), [])
            self.assertLess(time.monotonic() - started, 1)

    def test_escape_on_its_own_is_the_escape_key(self):
        with self.screen() as screen:
            os.write(self.master, b"\x1b")
            self.assertEqual(screen.keys(), ["esc"])
            os.write(self.master, b"q\x1b")
            self.assertEqual(screen.keys(), ["q", "esc"])
            os.write(self.master, b"\x1b[")
            self.assertEqual(screen.keys(), ["other"])
            os.write(self.master, b"\x1b[A")
            self.assertEqual(screen.keys(), ["up"])

    def test_what_was_typed_before_the_menu_is_not_taken_as_keys(self):
        os.write(self.master, b"sq")
        with self.screen() as screen:
            self.assertEqual(screen.keys(0.05), [])

    def test_ctrl_c_stops_like_an_interrupt(self):
        with self.assertRaises(KeyboardInterrupt):
            with self.screen() as screen:
                os.write(self.master, CTRL_C)
                try:
                    screen.keys()
                except KeyboardInterrupt:
                    raise
                self.fail("Ctrl-C was not taken")
        self.assertEqual(termios.tcgetattr(self.slave), self.before)
        self.assertFalse(self.read().alternate)

    def test_a_terminal_that_goes_away_stops_the_menu_quietly(self):
        with self.assertRaises(menu_screen.Stopped) as caught:
            with self.screen() as screen:
                self.close(self.master)
                screen.keys()
        self.assertEqual(caught.exception.code, 129)

    def test_being_told_to_end_stops_the_menu_and_gives_the_terminal_back(self):
        for number in (signal.SIGTERM, signal.SIGHUP):
            before = signal.getsignal(number)
            with self.assertRaises(menu_screen.Stopped) as caught:
                with self.screen() as screen:
                    self.assertIsNot(signal.getsignal(number), before)
                    os.kill(os.getpid(), number)
                    screen.keys(5)
            self.assertEqual(caught.exception.code, 128 + number)
            self.assertIs(signal.getsignal(number), before)
            self.assertEqual(termios.tcgetattr(self.slave), self.before)
            grid = self.read()
            self.assertFalse(grid.alternate)
            self.assertTrue(grid.cursor_visible)

    def test_a_screen_that_cannot_be_written_leaves_the_keyboard_as_it_was(self):
        reader, writer = os.pipe()
        self.open |= {reader, writer}
        self.close(reader)
        with self.assertRaises(OSError):
            with menu_screen.Screen(self.slave, writer):
                self.fail("the screen was entered")
        self.assertEqual(termios.tcgetattr(self.slave), self.before)
        self.assertIs(signal.getsignal(signal.SIGTERM), signal.SIG_DFL)


if __name__ == "__main__":
    unittest.main()
