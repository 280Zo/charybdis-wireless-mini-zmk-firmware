#!/usr/bin/env python3
"""Choose what firmware to build. Saves build-options.json and writes build.yaml."""

from __future__ import annotations

import argparse
import copy
import os
from pathlib import Path
import sys
import tempfile

from build_options import menu, model
from build_options.render import render_build_yaml
from build_options.setup_questions import addable_kinds, edit_setup
from theme_editor.operator_theme_terminal import Terminal, safe_text

REPO_ROOT = Path(__file__).resolve().parents[1]
CHECK_FAILED = (
    "build.yaml does not match build-options.json;"
    " run python3 scripts/configure-build.py --from-file"
)
KIND_LABELS = {
    "bt": "Bluetooth split",
    "dongle": "Dongle",
    "prospector": "Prospector dongle",
}


def summary(setup):
    """One line that says what a setup builds."""
    keymaps = ", ".join(setup["keymaps"])
    if setup["kind"] != "prospector":
        return f"{KIND_LABELS[setup['kind']]}: {keymaps}"
    if setup["sensor"] == "none":
        sensor = "no sensor"
    elif setup["sensor_scl"]:
        sensor = f"sensor on {setup['sensor_scl'].upper()}"
    else:
        sensor = "sensor"
    screen = setup["layout"]
    if setup["theme"]:
        screen += f", theme {setup['theme']}"
    if setup["texture"]:
        screen += f", texture {setup['texture']}"
    features = ", ".join(setup["features"]) or "none"
    return (
        f"Prospector dongle ({setup['dongle_board']}, {sensor}):"
        f" {screen}, features {features}: {keymaps}"
    )


def reset_line(options):
    return f"Settings reset firmware: {'on' if options['settings_reset'] else 'off'}"


def _names(setups, skip=None):
    """The firmware names of the setups, leaving out the one at index `skip`."""
    return {
        model.setup_name(setup) for index, setup in enumerate(setups) if index != skip
    }


def _add_setup(setups, keymaps, terminal):
    taken = _names(setups)
    kinds = addable_kinds(taken)
    if not kinds:
        print("Every kind of setup is already in the list.", file=terminal.output)
        return
    labels = [KIND_LABELS[kind] for kind in kinds]
    index = menu.choose("Add which kind of setup?", labels, None, terminal)
    if index is None:
        return
    setup = edit_setup(model.default_setup(kinds[index]), taken, keymaps, terminal)
    if setup is not None:
        setups.append(setup)


def _remove_setup(options, terminal):
    setups = options["setups"]
    labels = [summary(setup) for setup in setups]
    index = menu.choose("Remove which setup?", labels, None, terminal)
    if index is None:
        return
    if len(setups) == 1 and not options["settings_reset"]:
        print(
            "Not removed: this is the only setup, and with the settings reset"
            " firmware off there would be nothing to build.",
            file=terminal.output,
        )
    else:
        del setups[index]


def _toggle_reset(options, terminal):
    if options["settings_reset"] and not options["setups"]:
        print(
            "Not turned off: there are no setups, so there would be nothing"
            " to build.",
            file=terminal.output,
        )
    else:
        options["settings_reset"] = not options["settings_reset"]


def _read(path):
    """The bytes of a regular file, or None when there is none to read."""
    try:
        return path.read_bytes() if path.is_file() else None
    except OSError:
        return None


def run_menus(options, keymaps, build_yaml, generated, terminal):
    """Show the main menu until Save (the options to write) or Quit (None).

    `generated` is build.yaml as the loaded options render it; a build.yaml
    that holds anything else was edited by hand.
    """
    options = copy.deepcopy(options)
    setups = options["setups"]
    while True:
        rows = [
            (f"Edit: {summary(setup)}", index) for index, setup in enumerate(setups)
        ]
        rows.append(("Add a setup", "add"))
        if setups:
            rows.append(("Remove a setup", "remove"))
        rows.append((reset_line(options), "reset"))
        rows.append(("Save and write build.yaml", "save"))
        rows.append(("Quit without saving", "quit"))
        labels = [label for label, _ in rows]
        choice = menu.choose("What to build", labels, None, terminal)
        action = "quit" if choice is None else rows[choice][1]
        if action == "quit":
            return None
        if action == "save":
            if _read(build_yaml) in (None, generated):
                return options
            answer = terminal.prompt(
                "build.yaml was edited by hand. Overwrite it? [y/N] "
            )
            if answer.strip().lower() in ("y", "yes"):
                return options
            print("Nothing was written.", file=terminal.output)
        elif action == "add":
            _add_setup(setups, keymaps, terminal)
        elif action == "remove":
            _remove_setup(options, terminal)
        elif action == "reset":
            _toggle_reset(options, terminal)
        else:
            taken = _names(setups, skip=action)
            setup = edit_setup(setups[action], taken, keymaps, terminal)
            if setup is not None:
                setups[action] = setup


def _check_target(path):
    if path.is_symlink():
        raise model.OptionsError(f"{path.name}: is a symlink; nothing written")
    if path.exists() and not path.is_file():
        raise model.OptionsError(f"{path.name}: is not a file; nothing written")


def _write_build_yaml(path, text):
    """Replace build.yaml in one step, never through a symlink."""
    _check_target(path)
    temporary = None
    try:
        descriptor, temporary = tempfile.mkstemp(
            prefix=f".{path.name}-", dir=path.parent
        )
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(text.encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        # mkstemp makes the file private; keep the mode build.yaml had.
        os.chmod(temporary, path.stat().st_mode & 0o777 if path.exists() else 0o644)
        os.replace(temporary, path)
    except OSError as error:
        raise model.OptionsError(
            f"{path.name}: cannot save ({error.strerror})"
        ) from None
    finally:
        if temporary is not None and os.path.exists(temporary):
            os.unlink(temporary)


def _shown(path):
    """The path as the user knows it: from the repository's folder when inside."""
    try:
        return safe_text(path.absolute().relative_to(REPO_ROOT))
    except ValueError:
        return safe_text(path)


def _interactive(args, keymaps, terminal):
    if os.path.lexists(args.options):
        loaded = model.load(args.options, keymaps)
    else:
        loaded = model.validate(model.default_options(), keymaps)
    generated = render_build_yaml(loaded).encode("utf-8")
    try:
        options = run_menus(loaded, keymaps, args.build_yaml, generated, terminal)
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. Nothing was saved.", file=terminal.output)
        return 130
    if options is None:
        print("Nothing was saved.", file=terminal.output)
        return 0
    options = model.validate(options, keymaps)
    text = render_build_yaml(options)
    # Checked before the options file is saved, so that a refusal leaves both
    # files as they were.
    _check_target(args.build_yaml)
    model.save(args.options, options)
    _write_build_yaml(args.build_yaml, text)
    for path in (args.options, args.build_yaml):
        print(f"Wrote {_shown(path)}", file=terminal.output)
    return 0


def _is_terminal(stream):
    return stream is not None and stream.isatty()


def main(argv=None, terminal=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--from-file",
        action="store_true",
        help="ask nothing: write build.yaml from the saved build-options.json",
    )
    mode.add_argument(
        "--check",
        action="store_true",
        help="write nothing: say whether build.yaml matches build-options.json",
    )
    mode.add_argument(
        "--show",
        action="store_true",
        help="write nothing: print the saved choices",
    )
    parser.add_argument(
        "--options",
        type=Path,
        metavar="PATH",
        default=REPO_ROOT / "build-options.json",
        help="the options file (default: build-options.json in this repository)",
    )
    parser.add_argument(
        "--build-yaml",
        type=Path,
        metavar="PATH",
        default=REPO_ROOT / "build.yaml",
        help="the file to write (default: build.yaml in this repository)",
    )
    args = parser.parse_args(argv)
    interactive = not (args.from_file or args.check or args.show)
    if interactive and terminal is None:
        if not (_is_terminal(sys.stdin) and _is_terminal(sys.stdout)):
            print(
                "configure-build: no terminal; use --from-file, --check or --show",
                file=sys.stderr,
            )
            return 2
        terminal = Terminal()
    try:
        keymaps = model.available_keymaps(REPO_ROOT)
        if interactive:
            return _interactive(args, keymaps, terminal)
        options = model.load(args.options, keymaps)
        text = render_build_yaml(options)
        if args.show:
            for setup in options["setups"]:
                print(safe_text(summary(setup)))
            print(reset_line(options))
        elif args.check:
            if _read(args.build_yaml) != text.encode("utf-8"):
                print(CHECK_FAILED, file=sys.stderr)
                return 1
            print(f"{_shown(args.build_yaml)} matches {_shown(args.options)}")
        else:
            _write_build_yaml(args.build_yaml, text)
            print(f"Wrote {_shown(args.build_yaml)}")
    except model.OptionsError as error:
        print(f"configure-build: {safe_text(error)}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
