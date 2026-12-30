"""Draw the build menu (stdlib only).

A frame is a list of lines, one for every line of the window and each as
wide as the window. It depends on nothing but the menu, the window size
and the kind of color asked for, so it can be checked without a terminal.
"""

from __future__ import annotations

import functools
import re
import textwrap

# The narrowest and the full layout; the full one is the approved design,
# the narrow one takes two columns from the left side to fit 80.
NARROW, WIDE = 80, 82
RIGHT_WIDTH = 42
NAME_WIDTH = 17
SET_LINES = 8
MIN_LINES = SET_LINES + 3
# Lines the right side gets besides one for every keymap: three headings,
# two gaps, three values, three extras and an empty line below them.
OTHER_LINES = 12

TITLE = "Charybdis firmware"
HEAD = "What to build"
NO_OPTIONS = ("Clears saved Bluetooth pairings.", "No options.")
MORE_ABOVE, MORE_BELOW = "↑ more", "↓ more"
TOO_SMALL = (
    "The menu needs a window of at least {columns} by {lines}.",
    "This one is {now_columns} by {now_lines}. Make it larger, or press Ctrl-C"
    " to stop.",
)

BACK, FOCUS, BAR = "#000000", "#05d9e8", "#241b3d"
PALETTE = {
    "text": "#dcd6ec",
    "dim": "#8d85ab",
    "title": "#ff2a6d",
    "soft": "#a79fc4",
    "head": "#ffd319",
    "box": "#4ade80",
    "message": "#4ade80",
    "key": "#ffd319",
}
# The colors of an Operator theme shown beside its name, by what they color
# on the dongle's screen.
SWATCH_ROLES = ("wpm_text", "mod_row_active", "caps", "battery_fill")
# Colors 16 to 255 of a 256-color terminal: a 6x6x6 cube, then 24 grays.
_CUBE = (0, 95, 135, 175, 215, 255)
_FIXED = {
    16 + 36 * red + 6 * green + blue: (_CUBE[red], _CUBE[green], _CUBE[blue])
    for red in range(6)
    for green in range(6)
    for blue in range(6)
}
_FIXED.update({232 + step: (8 + 10 * step,) * 3 for step in range(24)})


def colors(environment):
    """ "24bit", "256" or None for no color, as the environment asks."""
    if "NO_COLOR" in environment:
        return None
    if environment.get("COLORTERM") in ("truecolor", "24bit"):
        return "24bit"
    return "256"


def swatches(header):
    """The colors to show for each theme in the generated theme list."""
    found = {}
    for entry in re.split(r'\{\s*\.id\s*=\s*"', header)[1:]:
        name = re.match(r'([A-Za-z0-9_-]+)"', entry)
        values = dict(re.findall(r"\.(\w+)\s*=\s*0x([0-9a-fA-F]{6})\b", entry))
        if name and all(role in values for role in SWATCH_ROLES):
            found[name[1]] = tuple("#" + values[r].lower() for r in SWATCH_ROLES)
    return found


def fits(columns, lines):
    return columns >= NARROW and lines >= MIN_LINES


@functools.lru_cache(maxsize=None)
def _nearest(color):
    """The closest of the 240 fixed colors of a 256-color terminal."""
    wanted = [int(color[at : at + 2], 16) for at in (1, 3, 5)]
    return min(
        _FIXED,
        key=lambda index: sum((a - b) ** 2 for a, b in zip(_FIXED[index], wanted)),
    )


def _style(role, bar, mode):
    """The SGR codes for a run of cells: its role, and the bar it lies on."""
    if mode is None:
        # No color: the bar in use is reversed, the quiet one bold.
        if bar == "focus":
            return "7"
        if bar or role in ("title", "key"):
            return "1"
        return "2" if role == "dim" else ""
    if role.startswith("#"):
        fore, back = PALETTE["text"], role
    else:
        fore = BACK if bar == "focus" else PALETTE[role]
        back = {"focus": FOCUS, "bar": BAR}.get(bar, BACK)
    codes = ["1"] if role == "title" else []
    for kind, color in ((38, fore), (48, back)):
        if mode == "24bit":
            parts = [str(int(color[at : at + 2], 16)) for at in (1, 3, 5)]
            codes.append(f"{kind};2;" + ";".join(parts))
        else:
            codes.append(f"{kind};5;{_nearest(color)}")
    return ";".join(codes)


def _paint(runs, columns, mode):
    """One line of the window from runs of (text, role, bar)."""
    used = sum(len(run[0]) for run in runs)
    runs = [*runs, (" " * (columns - used), "text", None)]
    line, current, room = "", "", columns
    for words, role, bar in runs:
        words = words[:room]
        room -= len(words)
        if not words:
            continue
        style = _style(role, bar, mode)
        if style != current:
            line += f"\x1b[0;{style}m" if style else "\x1b[0m"
            current = style
        line += words
    return line + ("\x1b[0m" if current else "")


def _clean(words):
    return "".join(char if char.isprintable() else "?" for char in str(words))


def _cut(words, width):
    return words if len(words) <= width else words[: max(0, width - 1)] + "…"


def _pad(runs, width, bar):
    """The runs cut to `width` cells and filled up to it."""
    out, room = [], width
    for words, role, _ in runs:
        words = words[:room]
        room -= len(words)
        if words:
            out.append((words, role, bar))
    return [*out, (" " * room, "text", bar)]


def _set_row(menu, index, width):
    one = menu.sets[index]
    bar = None
    if index == menu.left:
        bar = "focus" if menu.pane == 0 else "bar"
    runs = [
        (" ", "text", bar),
        ("[x] " if one.on else "[ ] ", "box" if one.on else "dim", bar),
        (one.name, "text" if one.on else "dim", bar),
    ]
    return _pad(runs, width, bar)


def _option_row(row, on, focused, colors_of, width):
    bar = "focus" if focused else None
    words = "text" if on else "dim"
    if row.box is not None:
        runs = [
            (" ", "text", bar),
            ("[x] " if row.box else "[ ] ", "box" if on else "dim", bar),
            (_cut(row.label, width - 5), words, bar),
        ]
        return _pad(runs, width, bar)
    runs = [
        (" ", "text", bar),
        (row.label.ljust(NAME_WIDTH), words, bar),
        (f"< {row.value} >", words, bar),
    ]
    shown = colors_of.get(row.swatch, ())
    if shown:
        runs.append(("  ", "text", bar))
    runs = _pad(runs, width, bar)
    filler = runs.pop()
    for color in shown:
        if len(filler[0]) < 2:
            break
        runs.append(("  ", color, bar))
        filler = (filler[0][2:], "text", bar)
    return [*runs, filler]


def _right_lines(menu, colors_of, width):
    """Every line of the right side and the index of the one with the cursor."""
    one = menu.current
    rows = menu.rows()
    if not rows:
        lines = [[(" " + one.name, "head", None)]]
        lines += [[(" " + words, "dim", None)] for words in NO_OPTIONS]
        return [_pad(line, width, None) for line in lines], 0
    lines, cursor = [], 0
    for index, row in enumerate(rows):
        if row.head:
            if index:
                lines.append(_pad([], width, None))
            lines.append(_pad([(" " + row.head, "head", None)], width, None))
        if index == menu.right:
            cursor = len(lines)
        focused = menu.pane == 1 and index == menu.right
        lines.append(_option_row(row, one.on, focused, colors_of, width))
    return lines, cursor


def _window(lines, cursor, height, width):
    """The `height` lines to show: all of them, or the ones around the cursor."""
    if len(lines) <= height:
        return lines + [_pad([], width, None)] * (height - len(lines))
    # One line is kept free below the cursor for the mark that more follows.
    first = min(max(0, cursor - height + 2), len(lines) - height)
    shown = lines[first : first + height]
    if first:
        shown[0] = _pad([(" " + MORE_ABOVE, "dim", None)], width, None)
    if first + height < len(lines):
        shown[-1] = _pad([(" " + MORE_BELOW, "dim", None)], width, None)
    return shown


def _spread(items, width):
    """The items from edge to edge with the room between them shared out."""
    room = width - sum(len(key) + 1 + len(words) for key, words in items)
    gaps = len(items) - 1
    runs = []
    for index, (key, words) in enumerate(items):
        if index:
            gap = max(1, room // gaps + (1 if index <= room % gaps else 0))
            runs.append((" " * gap, "soft", None))
        runs += [(key, "key", None), (" " + words, "soft", None)]
    return runs


def _message(words, width, most):
    lines = textwrap.wrap(_clean(words), width, max_lines=most, placeholder="…")
    return lines or [""]


def _too_small(columns, lines, mode):
    if columns < 1:
        return [""] * lines
    told = {
        "columns": NARROW,
        "lines": MIN_LINES,
        "now_columns": columns,
        "now_lines": lines,
    }
    words = []
    for sentence in TOO_SMALL:
        words += textwrap.wrap(sentence.format(**told), columns)
    words += [""] * lines
    return [_paint([(line, "text", None)], columns, mode) for line in words[:lines]]


def frame(menu, columns, lines, mode=None, colors_of=None):
    """The window's lines for the menu as it is now.

    `mode` is what `colors` returns; `colors_of` maps an Operator theme to
    the colors shown beside its name.
    """
    if not fits(columns, lines):
        return _too_small(columns, lines, mode)
    width = WIDE if columns >= WIDE else NARROW
    left_width = width - 2 - RIGHT_WIDTH
    inner = width - 4
    margin = [(" ", "text", None)]

    message = _message(menu.message, inner, 2 if lines > MIN_LINES else 1)
    room = lines - 3
    height = min(len(menu.keymaps) + OTHER_LINES, room)
    spare = room - height
    gap_title, gap_message, pad_top = spare >= 1, spare >= 2, spare >= 3
    if len(message) == 2:
        # The second line takes an empty line, so the rest stays in place.
        if gap_message:
            gap_message = False
        elif gap_title:
            gap_title = False
        else:
            height -= 1

    count = menu.images()
    status = "Unsaved changes, " if menu.dirty else ""
    status += f"{count} image{'' if count == 1 else 's'} to build"
    title = [
        ("  ", "text", None),
        (TITLE, "title", None),
        (status.rjust(inner - len(TITLE)), "soft", None),
    ]

    left = [_pad([(" " + HEAD, "head", None)], left_width, None)]
    left += [_set_row(menu, index, left_width) for index in range(len(menu.sets))]
    left += [_pad([], left_width, None)] * (height - len(left))
    right, cursor = _right_lines(menu, colors_of or {}, RIGHT_WIDTH)
    right = _window(right, cursor, height, RIGHT_WIDTH)

    change = ("←→", "change") if menu.pane else ("→", "options")
    keys = [
        ("↑↓", "move"),
        ("Space", "on/off"),
        change,
        ("Tab", "switch side"),
        ("S", "save"),
        ("B", "save and build"),
        ("Q", "quit"),
    ]
    foot = [(" " * ((width - 78) // 2), "text", None), *_spread(keys, 78)]

    rows = [[]] if pad_top else []
    rows.append(title)
    rows += [[]] if gap_title else []
    rows += [margin + a + b for a, b in zip(left, right)]
    rows += [[]] if gap_message else []
    rows += [[("  " + line, "message", None)] for line in message]
    rows.append(foot)
    rows += [[]] * (lines - len(rows))
    return [_paint(row, columns, mode) for row in rows]
