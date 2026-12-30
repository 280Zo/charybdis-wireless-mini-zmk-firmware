"""The terminal side of the build menu (stdlib only).

Takes the whole window for as long as the menu is open and gives the
terminal back as it was on every way out. What is drawn and what a key
means are decided elsewhere.
"""

from __future__ import annotations

import os
import select
import signal
import termios
import threading

# The alternate screen keeps what was in the window; the cursor is hidden
# while the menu draws its own.
ENTER = "\x1b[?1049h\x1b[?25l"
LEAVE = "\x1b[0m\x1b[?25h\x1b[?1049l"
ESCAPE_WAIT = 0.05
_ARROWS = {b"A": "up", b"B": "down", b"C": "right", b"D": "left"}
_NAMED = {b"\r": "enter", b"\n": "enter", b"\t": "tab", b" ": "space"}
_STOPPING = (signal.SIGTERM, signal.SIGHUP)


class Stopped(Exception):
    """The program was told to end, or its terminal went away."""

    def __init__(self, number=signal.SIGHUP):
        super().__init__(number)
        # What a shell reports for a program ended by this signal.
        self.code = 128 + number


def decode(typed: bytes) -> tuple[list[str], bytes]:
    """The keys in the bytes a terminal sent, and the start of a key that is
    not complete yet.

    A key is "up", "down", "left", "right", "enter", "tab", "space", "esc",
    "interrupt" for Ctrl-C, a printable ASCII character as itself, or
    "other" for anything the menu has no use for.
    """
    keys, at = [], 0
    while at < len(typed):
        byte = typed[at : at + 1]
        rest = typed[at + 1 :]
        if byte == b"\x1b":
            if not rest:
                break
            if rest[:1] == b"\x1b":
                keys.append("esc")
                at += 1
                continue
            if rest[:1] == b"O":
                if len(rest) < 2:
                    break
                keys.append(_ARROWS.get(rest[1:2], "other"))
                at += 3
                continue
            if rest[:1] != b"[":
                keys.append("other")
                at += 2
                continue
            # Parameters and in-between bytes, then one final byte.
            end = 1
            while end < len(rest) and 0x20 <= rest[end] <= 0x3F:
                end += 1
            if end == len(rest):
                break
            plain = end == 1
            keys.append(_ARROWS.get(rest[end : end + 1], "other") if plain else "other")
            at += end + 2
        elif byte == b"\x03":
            keys.append("interrupt")
            at += 1
        elif byte in _NAMED:
            keys.append(_NAMED[byte])
            at += 1
        elif b"!" <= byte <= b"~":
            keys.append(byte.decode("ascii"))
            at += 1
        elif byte >= b"\xc0":
            # The first byte of a character says how many bytes it has.
            length = 2 if byte < b"\xe0" else 3 if byte < b"\xf0" else 4
            if byte < b"\xf8" and len(rest) + 1 < length:
                break
            keys.append("other")
            at += length if byte < b"\xf8" else 1
        else:
            keys.append("other")
            at += 1
    return keys, typed[at:]


class Screen:
    """Use as `with Screen(...) as screen:`; inside, the window is the menu's."""

    def __init__(self, input_descriptor=0, output_descriptor=1):
        self._in, self._out = input_descriptor, output_descriptor
        self._waiting = b""
        self._size = None
        self._saved = None
        self._handlers = {}

    def __enter__(self):
        self._saved = termios.tcgetattr(self._in)
        if threading.current_thread() is threading.main_thread():
            for number in _STOPPING:
                self._handlers[number] = signal.signal(number, self._stop)
        try:
            mode = termios.tcgetattr(self._in)
            # Keys arrive at once and unechoed; Ctrl-C, Ctrl-Z and Ctrl-S
            # arrive as keys instead of acting on the program or the output.
            mode[0] &= ~termios.IXON
            mode[3] &= ~(termios.ICANON | termios.ECHO | termios.ISIG | termios.IEXTEN)
            mode[6][termios.VMIN], mode[6][termios.VTIME] = 1, 0
            # TCSAFLUSH: what was typed before the menu was not meant for it.
            termios.tcsetattr(self._in, termios.TCSAFLUSH, mode)
            self._write(ENTER)
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *error):
        # Nothing may cut the giving back short, not even a second signal.
        for number in self._handlers:
            signal.signal(number, signal.SIG_IGN)
        try:
            self._write(LEAVE)
        except OSError:
            pass  # The terminal is gone; there is nothing left to restore.
        try:
            termios.tcsetattr(self._in, termios.TCSAFLUSH, self._saved)
        except (termios.error, OSError):
            pass
        for number, handler in self._handlers.items():
            # None stands for a handler Python cannot name; the default is nearest.
            signal.signal(number, signal.SIG_DFL if handler is None else handler)
        self._handlers = {}
        return False

    def _stop(self, number, frame):
        raise Stopped(number)

    def _write(self, text):
        data = text.encode("utf-8")
        while data:
            data = data[os.write(self._out, data) :]

    def size(self):
        """The window as (columns, lines)."""
        try:
            size = os.get_terminal_size(self._out)
        except OSError:
            raise Stopped() from None
        return size.columns, size.lines

    def show(self, lines, size):
        """Draw a frame made for a window of `size`, each line in its place."""
        text = "\x1b[0m"
        if size != self._size:
            # Whatever a window of another size left behind goes first.
            text += "\x1b[2J"
            self._size = size
        for number, line in enumerate(lines, 1):
            text += f"\x1b[{number};1H{line}"
        try:
            self._write(text)
        except OSError:
            raise Stopped() from None

    def _read(self, wait):
        """Bytes typed within `wait` seconds; none when there were none."""
        try:
            if not select.select([self._in], [], [], wait)[0]:
                return b""
            typed = os.read(self._in, 1024)
        except (OSError, ValueError):
            raise Stopped() from None
        if not typed:
            raise Stopped()
        return typed

    def keys(self, wait=0.2):
        """The keys pressed within `wait` seconds, by the names `decode` gives."""
        typed = self._read(wait)
        if not typed:
            return []
        keys, self._waiting = decode(self._waiting + typed)
        while self._waiting:
            # An escape is the Esc key unless the rest of a sequence follows.
            more = self._read(ESCAPE_WAIT)
            if not more:
                keys.append("esc" if self._waiting == b"\x1b" else "other")
                self._waiting = b""
                break
            found, self._waiting = decode(self._waiting + more)
            keys += found
        if "interrupt" in keys:
            raise KeyboardInterrupt()
        return keys
