"""The build options: defaults, validation and careful file access (stdlib only)."""

from __future__ import annotations

from collections.abc import Sequence
import copy
import json
import os
from pathlib import Path
import re
import stat
import tempfile


class OptionsError(ValueError):
    """The build options, or the file that holds them, cannot be used."""


VERSION = 1
MAX_BYTES = 65536
KINDS = ("bt", "dongle", "prospector")
DONGLE_BOARDS = ("nice_nano", "xiao_ble")
SENSORS = ("none", "apds9960")
SENSOR_SCL = ("d15", "d21")
LAYOUTS = ("operator", "classic", "radii", "field")
OPERATOR_THEMES = ("ember", "glacier", "synthwave", "sea_shells", "github")
RADII_THEMES = ("blue", "green", "red", "purple")
TEXTURES = ("dots", "fine_grid", "hatch")
FEATURES = ("diagnostics", "keyboard_knight", "hidden_extra")

_DEFAULT = {
    "version": VERSION,
    "settings_reset": False,
    "setups": [
        {
            "kind": "prospector",
            "keymaps": ["colemak_dh"],
            "dongle_board": "nice_nano",
            "sensor": "none",
            "sensor_scl": None,
            "layout": "operator",
            "theme": "synthwave",
            "texture": None,
            "features": ["diagnostics", "keyboard_knight", "hidden_extra"],
        }
    ],
}
_TOP_KEYS = tuple(_DEFAULT)
_PLAIN_KEYS = ("kind", "keymaps")
_PROSPECTOR_KEYS = tuple(_DEFAULT["setups"][0])
_THEMES = {"operator": OPERATOR_THEMES, "radii": RADII_THEMES}
# A keymap name later becomes a YAML scalar, a folder name and a shell word;
# with a leading dash a command would take it for an option.
_KEYMAP_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]*")


def available_keymaps(repo_root: Path) -> list[str]:
    stems = (path.stem for path in (repo_root / "config/keymaps").glob("*.keymap"))
    return sorted(stem for stem in stems if _KEYMAP_NAME.fullmatch(stem))


def default_options() -> dict:
    return copy.deepcopy(_DEFAULT)


def default_setup(kind: str) -> dict:
    _check_choice(kind, KINDS, "kind")
    if kind == "prospector":
        return {**default_options()["setups"][0], "keymaps": ["qwerty"]}
    return {"kind": kind, "keymaps": ["qwerty"]}


def setup_name(setup: dict) -> str:
    if setup["kind"] == "bt":
        return "bt"
    if setup["kind"] == "dongle":
        return "dongle_standard_nano"
    board = "nano" if setup["dongle_board"] == "nice_nano" else "xiao"
    sensor = "_no_sensor" if setup["sensor"] == "none" else "_sensor"
    return f"dongle_prospector_{board}{sensor}"


def _check_keys(value, keys, where):
    if not isinstance(value, dict):
        raise OptionsError(f"{where}: must be an object")
    for key in value:
        if key not in keys:
            raise OptionsError(f"{where}: unexpected key {key!r}")
    for key in keys:
        if key not in value:
            raise OptionsError(f"{where}: missing key {key!r}")


def _check_choice(value, choices, where):
    if not isinstance(value, str) or value not in choices:
        raise OptionsError(f"{where}: must be one of {', '.join(choices)}")


def _check_names(value, allowed, where):
    if not isinstance(value, list) or not all(isinstance(i, str) for i in value):
        raise OptionsError(f"{where}: must be a list of names")
    if len(set(value)) != len(value):
        raise OptionsError(f"{where}: must not repeat a name")
    for name in value:
        if name not in allowed:
            raise OptionsError(
                f"{where}: unknown name {name!r}; use any of {', '.join(allowed)}"
            )


def _check_setup(setup, keymaps, where):
    if not isinstance(setup, dict):
        raise OptionsError(f"{where}: must be an object")
    _check_choice(setup.get("kind"), KINDS, f"{where}.kind")
    prospector = setup["kind"] == "prospector"
    _check_keys(setup, _PROSPECTOR_KEYS if prospector else _PLAIN_KEYS, where)
    _check_names(setup["keymaps"], keymaps, f"{where}.keymaps")
    if not setup["keymaps"]:
        raise OptionsError(f"{where}.keymaps: must name at least one keymap")
    for name in setup["keymaps"]:
        if not _KEYMAP_NAME.fullmatch(name):
            raise OptionsError(
                f"{where}.keymaps: name {name!r} may only use letters, digits,"
                " _ and -, and must not start with -"
            )
    if not prospector:
        return
    _check_choice(setup["dongle_board"], DONGLE_BOARDS, f"{where}.dongle_board")
    _check_choice(setup["sensor"], SENSORS, f"{where}.sensor")
    if setup["dongle_board"] == "xiao_ble":
        if setup["sensor_scl"] is not None:
            raise OptionsError(
                f"{where}.sensor_scl: must be null for xiao_ble"
                " (the SCL pin choice is for nice_nano only)"
            )
    elif setup["sensor"] != "none":
        _check_choice(setup["sensor_scl"], SENSOR_SCL, f"{where}.sensor_scl")
    elif setup["sensor_scl"] is not None:
        raise OptionsError(f"{where}.sensor_scl: must be null without a sensor")
    layout = setup["layout"]
    _check_choice(layout, LAYOUTS, f"{where}.layout")
    if setup["theme"] is not None:
        if layout not in _THEMES:
            raise OptionsError(f"{where}.theme: must be null for layout {layout}")
        _check_choice(setup["theme"], _THEMES[layout], f"{where}.theme")
    if setup["texture"] is not None:
        if layout != "operator":
            raise OptionsError(f"{where}.texture: must be null for layout {layout}")
        _check_choice(setup["texture"], TEXTURES, f"{where}.texture")
    features = setup["features"]
    _check_names(features, FEATURES, f"{where}.features")
    if "hidden_extra" in features and "keyboard_knight" not in features:
        raise OptionsError(f"{where}.features: hidden_extra requires keyboard_knight")


def validate(options: object, keymaps: Sequence[str]) -> dict:
    """Return a normalized deep copy of valid options, or raise OptionsError."""
    _check_keys(options, _TOP_KEYS, "options")
    # type() rather than isinstance(): True == 1, and a bool is not a version.
    if type(options["version"]) is not int or options["version"] != VERSION:
        raise OptionsError(f"version: must be {VERSION}")
    if not isinstance(options["settings_reset"], bool):
        raise OptionsError("settings_reset: must be true or false")
    setups = options["setups"]
    if not isinstance(setups, list):
        raise OptionsError("setups: must be a list")
    if not setups and not options["settings_reset"]:
        raise OptionsError(
            "setups: nothing to build; add a setup or turn settings_reset on"
        )
    seen = {}
    for index, setup in enumerate(setups):
        where = f"setups[{index}]"
        _check_setup(setup, keymaps, where)
        name = setup_name(setup)
        if name in seen:
            raise OptionsError(
                f"{where}: builds {name}, the same as setups[{seen[name]}]"
            )
        seen[name] = index
    result = copy.deepcopy(options)
    for setup in result["setups"]:
        if "features" in setup:
            setup["features"] = [f for f in FEATURES if f in setup["features"]]
    return result


def _read_capped(path: Path) -> bytes:
    """Up to MAX_BYTES + 1 bytes of a regular file, without following a symlink."""
    # O_NONBLOCK so that opening a named pipe returns instead of waiting for a
    # writer; the pipe is then refused below.
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise OptionsError(f"{path.name}: is not a regular file")
        content = bytearray()
        while len(content) <= MAX_BYTES:
            chunk = os.read(descriptor, MAX_BYTES + 1 - len(content))
            if not chunk:
                break
            content += chunk
        return bytes(content)
    finally:
        os.close(descriptor)


def load(path: Path, keymaps: Sequence[str]) -> dict:
    """Read and validate the options file; errors name the file, not its directory."""

    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise OptionsError(f"{path.name}: duplicate key {key!r}")
            result[key] = value
        return result

    try:
        content = _read_capped(path)
        if len(content) > MAX_BYTES:
            raise OptionsError(f"{path.name}: larger than {MAX_BYTES} bytes")
        data = json.loads(content.decode("utf-8"), object_pairs_hook=unique_pairs)
    except OptionsError:
        raise
    except OSError as error:
        raise OptionsError(f"{path.name}: cannot read ({error.strerror})") from None
    except UnicodeDecodeError:
        raise OptionsError(f"{path.name}: is not UTF-8 text") from None
    except json.JSONDecodeError as error:
        raise OptionsError(
            f"{path.name}: invalid JSON at line {error.lineno}, column {error.colno}"
        ) from None
    except RecursionError:
        raise OptionsError(f"{path.name}: JSON is nested too deeply") from None
    except ValueError:
        # For example an integer with more digits than Python agrees to parse.
        raise OptionsError(f"{path.name}: has a value that cannot be read") from None
    return validate(data, keymaps)


def _named_keymaps(options) -> list[str]:
    setups = options.get("setups") if isinstance(options, dict) else None
    names = []
    for setup in setups if isinstance(setups, list) else ():
        keymaps = setup.get("keymaps") if isinstance(setup, dict) else None
        if isinstance(keymaps, list):
            names.extend(name for name in keymaps if isinstance(name, str))
    return names


def options_text(options: dict) -> str:
    """The exact text of the options file for already-validated options.

    Only the structure is checked again here: the keymaps the options name
    are taken as known, because the caller validated them against the
    repository.
    """
    valid = validate(options, _named_keymaps(options))
    return json.dumps(valid, indent=2) + "\n"


def save(path: Path, options: dict) -> None:
    """Write already-validated options atomically, never through a symlink."""
    content = options_text(options).encode("utf-8")
    temporary = None
    try:
        if path.is_symlink():
            raise OptionsError(f"{path.name}: is a symlink; nothing written")
        descriptor, temporary = tempfile.mkstemp(
            prefix=f".{path.name}-", dir=path.parent
        )
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        # mkstemp makes the file private; keep the mode the options file had.
        os.chmod(temporary, path.stat().st_mode & 0o777 if path.exists() else 0o644)
        os.replace(temporary, path)
    except OSError as error:
        raise OptionsError(f"{path.name}: cannot save ({error.strerror})") from None
    finally:
        if temporary is not None and os.path.exists(temporary):
            os.unlink(temporary)
