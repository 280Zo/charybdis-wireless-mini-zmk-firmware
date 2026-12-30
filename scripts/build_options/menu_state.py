"""What the build menu holds and how a key changes it (stdlib only).

Nothing here knows about a terminal: keys come in as names and the screen
is drawn from the menu by menu_draw.
"""

from __future__ import annotations

from collections import namedtuple

from theme_editor import operator_themes

from . import model
from .render import build_entries

ONE_KEYMAP = "Keep at least one keymap."
ONE_SET = "Keep at least one set, or there is nothing to build."
NO_KEYMAPS = "No keymap files in config/keymaps, so only Settings reset can be built."
LEAVE = "Leave without saving your changes? [y/N]"

# The order on the screen; the options file has its own.
LAYOUTS = ("operator", "classic", "field", "radii")
THEMES = {"operator": model.OPERATOR_THEMES, "radii": model.RADII_THEMES}
FIRST_KEYMAPS = ("colemak_dh", "qwerty")
FEATURE_LABELS = {
    "diagnostics": "Diagnostics page",
    "keyboard_knight": "Keyboard Knight",
    "hidden_extra": "Hidden extra",
}
# Name, kind, dongle board and sensor of the seven sets, top to bottom.
_SETS = (
    ("Prospector, nice!nano", "prospector", "nice_nano", "none"),
    ("Prospector, nice!nano + sensor", "prospector", "nice_nano", "apds9960"),
    ("Prospector, XIAO", "prospector", "xiao_ble", "none"),
    ("Prospector, XIAO + sensor", "prospector", "xiao_ble", "apds9960"),
    ("Standard dongle", "dongle", None, None),
    ("Bluetooth, no dongle", "bt", None, None),
    ("Settings reset", "reset", None, None),
)
_OPERATOR_NAMES = dict(zip(operator_themes.BUILTIN_IDS, operator_themes.BUILTIN_NAMES))

# One row of the right side. `box` is the tick of a tick row and None on a
# value row; `head` is the heading drawn above the row; `swatch` names the
# Operator theme whose colors belong beside the value.
Row = namedtuple("Row", "head label box value item swatch")


def _words(name):
    return name.replace("_", " ").capitalize()


def _theme_label(layout, theme):
    if theme is None:
        return "Default"
    if layout == "operator":
        return _OPERATOR_NAMES.get(theme, _words(theme))
    return _words(theme)


def _wire_label(pin):
    return pin.upper() + (" (default)" if pin == model.SENSOR_SCL[0] else "")


class Set:
    """One of the seven sets: whether it is built, and the options it remembers."""

    def __init__(self, name, kind, board, sensor, saved, position, keymaps):
        template = model.default_options()["setups"][0]
        start = saved or template
        self.name, self.kind, self.board, self.sensor = name, kind, board, sensor
        self.on = saved is not None
        self.position = position
        self._saved = saved
        if saved:
            self.keymaps = list(saved["keymaps"])
        else:
            usual = [name for name in template["keymaps"] if name in keymaps]
            self.keymaps = usual or list(keymaps[:1])
        wired = board == "nice_nano" and sensor != "none"
        self.wire = (start.get("sensor_scl") or model.SENSOR_SCL[0]) if wired else None
        self.layout = start.get("layout")
        self.theme = start.get("theme")
        self.texture = start.get("texture")
        self.features = set(start.get("features", ()))

    def setup(self):
        """The set as the options file holds it, keys in the order it had them."""
        if self.kind != "prospector":
            setup = dict(self._saved or {"kind": self.kind})
            setup["keymaps"] = list(self.keymaps)
            return setup
        setup = dict(self._saved or model.default_options()["setups"][0])
        setup.update(
            keymaps=list(self.keymaps),
            dongle_board=self.board,
            sensor=self.sensor,
            sensor_scl=self.wire,
            layout=self.layout,
            # Remembered while another layout is shown, saved only where it applies.
            theme=self.theme if self.layout in THEMES else None,
            texture=self.texture if self.layout == "operator" else None,
            features=[name for name in model.FEATURES if name in self.features],
        )
        return setup


class Menu:
    """The state of the screen. `press` changes it and may ask the caller to act."""

    def __init__(self, options, keymaps):
        """`options` are valid options; `keymaps` the names that may be built."""
        first = [name for name in FIRST_KEYMAPS if name in keymaps]
        self.keymaps = first + sorted(name for name in keymaps if name not in first)
        self._top = {key: value for key, value in options.items() if key != "setups"}
        self._keys = list(options)
        saved = {model.setup_name(setup): setup for setup in options["setups"]}
        places = {name: place for place, name in enumerate(saved)}
        self.sets = []
        for index, (name, kind, board, sensor) in enumerate(_SETS):
            if kind == "reset":
                one = Set(name, kind, None, None, None, None, ())
                one.on = options["settings_reset"]
                self.sets.append(one)
                continue
            probe = {"kind": kind, "dongle_board": board, "sensor": sensor}
            built = model.setup_name(probe)
            setup = saved.get(built)
            if setup is not None:
                setup = {
                    key: list(value) if isinstance(value, list) else value
                    for key, value in setup.items()
                }
            # Saved sets keep their place; sets turned on later follow them.
            place = places.get(built, len(saved) + index)
            self.sets.append(
                Set(name, kind, board, sensor, setup, place, self.keymaps)
            )
        self.pane = 0
        self.left = 0
        self.right = 0
        self.message = ""
        self.dirty = False
        self._question = None

    @property
    def current(self):
        return self.sets[self.left]

    def rows(self, one=None):
        """The options of a set, the highlighted one unless told, top to bottom."""
        one = one or self.current
        if one.kind == "reset":
            return []
        rows = []

        def tick(head, label, box, item):
            rows.append(Row(head, label, box, None, item, None))

        def value(head, label, text, item, swatch=None):
            rows.append(Row(head, label, None, text, item, swatch))

        for index, name in enumerate(self.keymaps):
            head = None if index else "Keymaps"
            tick(head, name, name in one.keymaps, ("keymap", name))
        if one.kind != "prospector":
            return rows
        value("Screen", "Layout", _words(one.layout), "layout")
        if one.layout in THEMES:
            label = _theme_label(one.layout, one.theme)
            swatch = one.theme if one.layout == "operator" else None
            value(None, "Theme", label, "theme", swatch)
        if one.layout == "operator":
            texture = "None" if one.texture is None else _words(one.texture)
            value(None, "Texture", texture, "texture")
        if one.wire:
            value(None, "Sensor wire", _wire_label(one.wire), "wire")
        for index, name in enumerate(model.FEATURES):
            head = None if index else "Extras"
            tick(head, FEATURE_LABELS[name], name in one.features, ("feature", name))
        return rows

    def options(self):
        """The options as they would be saved now."""
        on = sorted(
            (one for one in self.sets[:-1] if one.on), key=lambda one: one.position
        )
        values = {
            **self._top,
            "settings_reset": self.sets[-1].on,
            "setups": [one.setup() for one in on],
        }
        return {key: values[key] for key in self._keys}

    def images(self):
        """How many firmware images the next build makes."""
        count = 0
        for entry in build_entries(self.options()):
            parts = entry.get("builds") or entry["shield"]
            each = len(parts) if isinstance(parts, list) else 1
            count += each * len(entry.get("keymap", (None,)))
        return count

    def say(self, text):
        self.message = text

    def ask(self, question, action, declined=""):
        """Show a yes/no question; `press` returns `action` when the answer is y."""
        self.message = question
        self._question = (action, declined)

    def saved(self):
        count = self.images()
        self.dirty = False
        self.message = (
            f"Saved. The next build makes {count} image{'' if count == 1 else 's'}."
        )

    def press(self, key):
        """Take one key. Returns "save", "build", "quit", an action given to
        `ask`, or None when the menu dealt with the key itself."""
        if len(key) == 1:
            key = key.lower()
        if self._question:
            action, declined = self._question
            self._question = None
            self.message = "" if key == "y" else declined
            return action if key == "y" else None
        self.message = ""
        rows = self.rows()
        self.right = max(0, min(self.right, len(rows) - 1))
        if key in ("up", "down"):
            step = -1 if key == "up" else 1
            if self.pane == 0:
                self.left = (self.left + step) % len(self.sets)
                self.right = 0
            else:
                self.right = (self.right + step) % len(rows)
        elif key == "tab" or (key == "enter" and self.pane == 0):
            self.pane = 1 if self.pane == 0 and rows else 0
        elif key == "esc":
            self.pane = 0
        elif key in ("space", "enter"):
            if self.pane == 0:
                self._switch()
            else:
                self._use(rows[self.right], 1)
        elif key == "right":
            if self.pane == 0:
                self.pane = 1 if rows else 0
            elif rows[self.right].box is None:
                self._use(rows[self.right], 1)
        elif key == "left":
            if self.pane == 1:
                if rows[self.right].box is None:
                    self._use(rows[self.right], -1)
                else:
                    self.pane = 0
        elif key == "s":
            return "save"
        elif key == "b":
            return "build"
        elif key == "q":
            if not self.dirty:
                return "quit"
            self.ask(LEAVE, "quit")
        return None

    def _can_build(self, one):
        if one.kind == "reset" or one.keymaps:
            return True
        self.message = NO_KEYMAPS
        return False

    def _switch(self):
        one = self.current
        if one.on:
            if sum(each.on for each in self.sets) == 1:
                self.message = ONE_SET
                return
        elif not self._can_build(one):
            return
        one.on = not one.on
        self.dirty = True

    def _use(self, row, step):
        one = self.current
        if not one.on and not self._can_build(one):
            return
        if row.box is None:
            self._step(one, row.item, step)
        elif not self._tick(one, *row.item):
            return
        # Changing an option of a set means wanting that set.
        one.on = True
        self.dirty = True

    def _tick(self, one, group, name):
        if group == "keymap":
            if name not in one.keymaps:
                one.keymaps.append(name)
            elif len(one.keymaps) == 1:
                self.message = ONE_KEYMAP
                return False
            else:
                one.keymaps.remove(name)
        elif name in one.features:
            one.features.discard(name)
            if name == "keyboard_knight":
                one.features.discard("hidden_extra")
        else:
            one.features.add(name)
            if name == "hidden_extra":
                one.features.add("keyboard_knight")
        return True

    def _step(self, one, item, step):
        def following(values, value):
            return values[(values.index(value) + step) % len(values)]

        if item == "layout":
            one.layout = following(LAYOUTS, one.layout)
            if one.theme not in THEMES.get(one.layout, (one.theme,)):
                one.theme = None
        elif item == "theme":
            one.theme = following((None, *THEMES[one.layout]), one.theme)
        elif item == "texture":
            one.texture = following((None, *model.TEXTURES), one.texture)
        else:
            one.wire = following(model.SENSOR_SCL, one.wire)
