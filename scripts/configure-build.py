#!/usr/bin/env python3
"""Choose what firmware to build. Saves build-options.json and writes build.yaml."""

from __future__ import annotations

import argparse
import copy
import os
from pathlib import Path
import sys

from build_options import files, menu, model
from build_options.render import render_build_yaml
from build_options.setup_questions import addable_kinds, edit_setup
from theme_editor.operator_theme_terminal import Terminal, safe_text

REPO_ROOT = Path(__file__).resolve().parents[1]
CHECK_FAILED = (
    "build.yaml does not match build-options.json;"
    " run python3 scripts/configure-build.py --from-file"
)
CHECK_UNREADABLE = (
    "build.yaml cannot be read; treating it as not matching build-options.json"
)
NO_KEYMAPS = (
    "No keymaps to choose from: config/keymaps has no file named like"
    " qwerty.keymap (letters, digits, _ and - only)."
)
KIND_LABELS = {
    "bt": "Bluetooth split",
    "dongle": "Dongle",
    "prospector": "Prospector dongle",
}
# The widest menu line that an 80-column window shows whole.
MENU_WIDTH = 79


def _dongle(setup):
    if setup["sensor"] == "none":
        sensor = "no sensor"
    elif setup["sensor_scl"]:
        sensor = f"sensor on {setup['sensor_scl'].upper()}"
    else:
        sensor = "sensor"
    return f"Prospector dongle ({setup['dongle_board']}, {sensor})"


def summary(setup):
    """One line that says everything a setup builds."""
    keymaps = ", ".join(setup["keymaps"])
    if setup["kind"] != "prospector":
        return f"{KIND_LABELS[setup['kind']]}: {keymaps}"
    screen = setup["layout"]
    if setup["theme"]:
        screen += f", theme {setup['theme']}"
    if setup["texture"]:
        screen += f", texture {setup['texture']}"
    features = ", ".join(setup["features"]) or "none"
    return f"{_dongle(setup)}: {screen}, features {features}: {keymaps}"


def menu_row(setup):
    """A setup in few enough words for a menu row: what tells it from the others."""
    if setup["kind"] != "prospector":
        row = KIND_LABELS[setup["kind"]]
    else:
        row = f"{_dongle(setup)}: {setup['layout']}"
        if setup["theme"]:
            row += f", {setup['theme']}"
    count = len(setup["keymaps"])
    counted = f"{row} - {count} keymap{'' if count == 1 else 's'}"
    # The menu draws a three-character cursor before each row.
    return counted if len(f" > Edit: {counted}") <= MENU_WIDTH else row


def reset_line(options):
    return f"Settings reset firmware: {'on' if options['settings_reset'] else 'off'}"


def _names(setups, skip=None):
    """The firmware names of the setups, leaving out the one at index `skip`."""
    return {
        model.setup_name(setup) for index, setup in enumerate(setups) if index != skip
    }


def _add_setup(setups, keymaps, terminal):
    if not keymaps:
        print(NO_KEYMAPS, file=terminal.output)
        return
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
    labels = [menu_row(setup) for setup in setups]
    index = menu.choose("Remove which setup?", labels, None, terminal)
    if index is None:
        return
    if len(setups) == 1 and not options["settings_reset"]:
        print(
            "Not removed: this is the only setup and the settings reset firmware"
            " is not being built, so there would be nothing to build.",
            file=terminal.output,
        )
    else:
        del setups[index]


def _toggle_reset(options, terminal):
    if options["settings_reset"] and not options["setups"]:
        print(
            "Not changed: there are no setups, so without the settings reset"
            " firmware there would be nothing to build.",
            file=terminal.output,
        )
    else:
        options["settings_reset"] = not options["settings_reset"]


def _yes(terminal, question):
    return terminal.prompt(question).strip().lower() in ("y", "yes")


def _may_overwrite(build_yaml, generated, terminal):
    """Whether Save may replace build.yaml; asks when it holds someone's edits."""
    existing = files.read(build_yaml)
    if existing is None or existing == generated:
        return True
    if existing is files.UNREADABLE:
        reason = "build.yaml cannot be read, so it may have been edited by hand."
    else:
        reason = "build.yaml was edited by hand."
    if _yes(terminal, f"{reason} Overwrite it? [y/N] "):
        return True
    print("Nothing was written.", file=terminal.output)
    return False


def run_menus(loaded, keymaps, build_yaml, generated, terminal):
    """Show the main menu until Save (the options to write) or Quit (None).

    `generated` is build.yaml as the loaded options render it; a build.yaml
    that holds anything else was edited by hand.
    """
    options = copy.deepcopy(loaded)
    setups = options["setups"]
    while True:
        rows = [
            (f"Edit: {menu_row(setup)}", index) for index, setup in enumerate(setups)
        ]
        rows.append(("Add a setup", "add"))
        if setups:
            rows.append(("Remove a setup", "remove"))
        reset = "yes" if options["settings_reset"] else "no"
        rows.append((f"Also build the settings reset firmware: {reset}", "reset"))
        rows.append(("Save and write build.yaml", "save"))
        rows.append(("Quit without saving", "quit"))
        labels = [label for label, _ in rows]
        choice = menu.choose("What to build", labels, None, terminal)
        if choice is None:
            # Backing out is easy to do by accident; the Quit row is not.
            question = "Leave without saving your changes? [y/N]: "
            if options == loaded or _yes(terminal, question):
                return None
            continue
        action = rows[choice][1]
        if action == "quit":
            return None
        if action == "save":
            if _may_overwrite(build_yaml, generated, terminal):
                return options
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


def _shown(path):
    """The path as the user knows it: from the repository's folder when inside."""
    try:
        return safe_text(path.absolute().relative_to(REPO_ROOT))
    except ValueError:
        return safe_text(path)


def _interactive(args, keymaps, terminal):
    targets = (args.options, args.build_yaml)
    # Also checked on Save; checked here so that nobody answers every
    # question only to be refused at the end.
    for path in targets:
        files.check_target(path)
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
    texts = (model.options_text(options), render_build_yaml(options))
    files.replace_files(dict(zip(targets, texts)))
    for path in targets:
        print(f"Wrote {_shown(path)}", file=terminal.output)
    return 0


def _check(args, text):
    existing = files.read(args.build_yaml)
    if existing is files.UNREADABLE:
        print(CHECK_UNREADABLE, file=sys.stderr)
        return 1
    if existing != text.encode("utf-8"):
        print(CHECK_FAILED, file=sys.stderr)
        return 1
    print(f"{_shown(args.build_yaml)} matches {_shown(args.options)}")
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
        if args.check:
            return _check(args, text)
        if args.show:
            for setup in options["setups"]:
                print(safe_text(summary(setup)))
            print(reset_line(options))
        else:
            files.replace_files({args.build_yaml: text})
            print(f"Wrote {_shown(args.build_yaml)}")
    except model.OptionsError as error:
        print(f"configure-build: {safe_text(error)}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
