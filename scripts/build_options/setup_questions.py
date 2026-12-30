"""The questions that fill in one setup, asked through the menus (stdlib only)."""

from __future__ import annotations

import copy

from . import menu, model

BOARD_LABELS = {
    "nice_nano": "nice!nano (nice_nano)",
    "xiao_ble": "Seeed XIAO BLE (xiao_ble)",
}
SENSOR_LABELS = {"none": "No light sensor", "apds9960": "APDS9960 light sensor"}
WIRING_LABELS = {
    "d15": "Sensor SCL wire on D15",
    "d21": "Sensor SCL wire on D21 (the original Prospector wiring)",
}
LAYOUT_LABELS = {name: f"{name.capitalize()} ({name})" for name in model.LAYOUTS}
FEATURE_LABELS = {
    "diagnostics": "Diagnostics page (diagnostics)",
    "keyboard_knight": "Keyboard Knight avatar page (keyboard_knight)",
    "hidden_extra": "Hidden extra, needs Keyboard Knight (hidden_extra)",
}
THEMES = {"operator": model.OPERATOR_THEMES, "radii": model.RADII_THEMES}


class _BackedOut(Exception):
    """The user backed out of a question, so the setup stays as it was."""


def _pick(title, values, current, terminal, labels=None):
    names = [(labels or {}).get(value, str(value)) for value in values]
    current = values.index(current) if current in values else None
    index = menu.choose(title, names, current, terminal)
    if index is None:
        raise _BackedOut
    return values[index]


def _pick_keymaps(chosen, available, terminal):
    title = "Keymaps to build"
    ticked = {available.index(name) for name in chosen if name in available}
    while True:
        ticked = menu.choose_many(title, available, ticked, terminal)
        if ticked is None:
            raise _BackedOut
        if ticked:
            break
        title = "Keymaps to build: tick at least one"
    picked = [available[index] for index in sorted(ticked)]
    kept = [name for name in chosen if name in picked]
    return kept + [name for name in picked if name not in chosen]


def _free(setup, taken, **changes):
    return model.setup_name({**setup, **changes}) not in taken


def _free_boards(setup, taken):
    """The boards that leave this setup a sensor choice no other setup has."""
    return [
        board
        for board in model.DONGLE_BOARDS
        if any(
            _free(setup, taken, dongle_board=board, sensor=sensor)
            for sensor in model.SENSORS
        )
    ]


def _among(title, offered, every):
    if len(offered) == len(every):
        return title
    return f"{title} (the other choices belong to another setup)"


def _ask(setup, taken, keymaps, terminal):
    setup["keymaps"] = _pick_keymaps(setup["keymaps"], keymaps, terminal)
    if setup["kind"] != "prospector":
        return setup
    # Two setups must not build the same firmware name, which the board and
    # the sensor decide, so only the choices that stay unique are offered.
    boards = _free_boards(setup, taken)
    setup["dongle_board"] = _pick(
        _among("Dongle board", boards, model.DONGLE_BOARDS),
        boards,
        setup["dongle_board"],
        terminal,
        BOARD_LABELS,
    )
    sensors = [s for s in model.SENSORS if _free(setup, taken, sensor=s)]
    setup["sensor"] = _pick(
        _among("Light sensor", sensors, model.SENSORS),
        sensors,
        setup["sensor"],
        terminal,
        SENSOR_LABELS,
    )
    # Only the nice_nano has two places for the sensor's clock wire.
    if setup["dongle_board"] == "nice_nano" and setup["sensor"] != "none":
        setup["sensor_scl"] = _pick(
            "Sensor wiring: which pin has the sensor's clock wire (SCL)?",
            model.SENSOR_SCL,
            setup["sensor_scl"] or "d15",
            terminal,
            WIRING_LABELS,
        )
    else:
        setup["sensor_scl"] = None
    layout = _pick(
        "Screen layout", model.LAYOUTS, setup["layout"], terminal, LAYOUT_LABELS
    )
    setup["layout"] = layout
    themes = THEMES.get(layout, ())
    if setup["theme"] not in themes:
        setup["theme"] = None
    if themes:
        setup["theme"] = _pick(
            "Theme", (None, *themes), setup["theme"], terminal, {None: "No theme"}
        )
    if layout == "operator":
        setup["texture"] = _pick(
            "Texture",
            (None, *model.TEXTURES),
            setup["texture"],
            terminal,
            {None: "No texture"},
        )
    else:
        setup["texture"] = None
    features = model.FEATURES
    ticked = menu.choose_many(
        "Screen features",
        [FEATURE_LABELS[name] for name in features],
        {features.index(name) for name in setup["features"]},
        terminal,
        needs={features.index("hidden_extra"): features.index("keyboard_knight")},
    )
    if ticked is None:
        raise _BackedOut
    setup["features"] = [features[index] for index in sorted(ticked)]
    return setup


def edit_setup(setup: dict, taken: set[str], keymaps: list[str], terminal):
    """The setup after every question, or None when the user backs out of one.

    `taken` holds the firmware names of the other setups and `keymaps` the
    keymap names found in the repository.
    """
    try:
        return _ask(copy.deepcopy(setup), taken, keymaps, terminal)
    except _BackedOut:
        return None


def addable_kinds(taken: set[str]) -> list[str]:
    """The kinds of setup that can still get a firmware name nobody has."""

    def addable(kind):
        setup = model.default_setup(kind)
        if kind == "prospector":
            return bool(_free_boards(setup, taken))
        return _free(setup, taken)

    return [kind for kind in model.KINDS if addable(kind)]
