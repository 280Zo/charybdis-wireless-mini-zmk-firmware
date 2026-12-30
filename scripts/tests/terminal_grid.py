"""A small model of a terminal window, for checking what a program leaves on it.

It understands what the build menu writes: cursor positions, colors and
attributes, clearing, the alternate screen and the cursor's visibility.
Anything else is kept in `unknown` so that a test can refuse it.
"""

import codecs
import re

_CSI = re.compile(r"\x1b\[([?<>=]?)([0-9;]*)([ -/]*)([@-~])")
BLANK = (" ", None, None, frozenset())


class Grid:
    def __init__(self, columns=80, lines=24):
        self.columns, self.lines = columns, lines
        self.cells = self._empty()
        self.row = self.column = 0
        self.alternate = False
        self.cursor_visible = True
        self.scrolled = 0
        self.entered = 0
        self.unknown = []
        self._wrap = False
        self._main = None
        self._fore = self._back = None
        self._others = frozenset()
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self._waiting = ""

    def _empty(self):
        return [[BLANK] * self.columns for _ in range(self.lines)]

    def text(self):
        """The lines of the screen in use, without the spaces at their ends."""
        return ["".join(cell[0] for cell in row).rstrip() for row in self.cells]

    def feed(self, data):
        text = self._waiting + self._decoder.decode(data)
        at = 0
        while at < len(text):
            char = text[at]
            if char != "\x1b":
                self._put(char)
                at += 1
                continue
            match = _CSI.match(text, at)
            if match:
                self._control(*match.groups())
                at = match.end()
            elif len(text) - at < 24 and re.fullmatch(r"\x1b(\[[0-9;?<>=]*)?", text[at:]):
                # The rest of this sequence has not arrived yet.
                break
            else:
                self.unknown.append(text[at : at + 2])
                at += 2
        self._waiting = text[at:]

    def _line_feed(self):
        if self.row < self.lines - 1:
            self.row += 1
            return
        self.scrolled += 1
        self.cells = self.cells[1:] + [[BLANK] * self.columns]

    def _put(self, char):
        if char == "\r":
            self.column, self._wrap = 0, False
        elif char == "\n":
            self._line_feed()
            self._wrap = False
        elif char == "\b":
            self.column, self._wrap = max(0, self.column - 1), False
        elif char < " " or char == "\x7f":
            self.unknown.append(char)
        else:
            if self._wrap:
                self.column, self._wrap = 0, False
                self._line_feed()
            self.cells[self.row][self.column] = (
                char,
                self._fore,
                self._back,
                self._others,
            )
            if self.column == self.columns - 1:
                self._wrap = True
            else:
                self.column += 1

    def _control(self, private, numbers, between, final):
        values = [int(number) if number else 0 for number in numbers.split(";")]
        known = True
        if private == "?" and final in "hl":
            for value in values:
                if value == 1049:
                    self._switch(final == "h")
                elif value == 25:
                    self.cursor_visible = final == "h"
                else:
                    known = False
        elif private or between:
            known = False
        elif final in "Hf":
            values += [0, 0]
            self.row = min(self.lines, max(1, values[0])) - 1
            self.column = min(self.columns, max(1, values[1])) - 1
            self._wrap = False
        elif final == "m":
            self._colors(values)
        elif final == "J" and values[0] == 2:
            self.cells = self._empty()
        elif final == "K" and values[0] == 0:
            row = self.cells[self.row]
            row[self.column :] = [BLANK] * (self.columns - self.column)
        else:
            known = False
        if not known:
            self.unknown.append(f"\x1b[{private}{numbers}{between}{final}")

    def _switch(self, alternate):
        if alternate and not self.alternate:
            self._main = (self.cells, self.row, self.column)
            self.cells = self._empty()
            self.entered += 1
        elif not alternate and self.alternate:
            self.cells, self.row, self.column = self._main
        self.alternate = alternate
        self._wrap = False

    def _colors(self, values):
        values = list(values)
        while values:
            value = values.pop(0)
            if value == 0:
                self._fore = self._back = None
                self._others = frozenset()
            elif value in (38, 48) and values:
                if values.pop(0) == 2:
                    color = "#%02x%02x%02x" % tuple(values[:3])
                    del values[:3]
                else:
                    color = values.pop(0)
                if value == 38:
                    self._fore = color
                else:
                    self._back = color
            else:
                self._others = self._others | {value}
