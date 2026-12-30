#!/usr/bin/env python3
"""Choose what firmware to build. Saves build-options.json and writes build.yaml."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shlex
import sys

from build_options import files, menu_draw, menu_screen, menu_state, model
from build_options.render import DEFAULT_COMMAND, DEFAULT_SOURCE, render_build_yaml
from theme_editor import local_build
from theme_editor.operator_theme_terminal import safe_text

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BUILD_YAML = "build.yaml"
# Where the colors shown beside an Operator theme are read from, and how
# much of that file is looked at.
THEME_LIST = "config/dongle_prospector_operator_themes/operator_themes.generated.h"
THEME_LIST_BYTES = 1024 * 1024
KIND_LABELS = {
    "bt": "Bluetooth split",
    "dongle": "Dongle",
    "prospector": "Prospector dongle",
}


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


def reset_line(options):
    return f"Settings reset firmware: {'on' if options['settings_reset'] else 'off'}"


def _shown(path):
    """The path as the user knows it: from the repository's folder when inside."""
    try:
        return safe_text(path.absolute().relative_to(REPO_ROOT))
    except ValueError:
        return safe_text(path)


def _command(args, mode=None):
    """The command that works on the same two files, typed in the repository."""
    words = [DEFAULT_COMMAND]
    for flag, path, default in (
        ("--options", args.options, DEFAULT_SOURCE),
        ("--build-yaml", args.build_yaml, DEFAULT_BUILD_YAML),
    ):
        if path.absolute() != REPO_ROOT / default:
            words += [flag, shlex.quote(_shown(path))]
    return " ".join(words + ([mode] if mode else []))


def _render(args, options):
    """The build list, with a header that names the files it belongs to."""
    return render_build_yaml(options, _shown(args.options), _command(args))


def _theme_colors():
    """The colors beside each Operator theme; none when they cannot be read."""
    content = files.read(REPO_ROOT / THEME_LIST)
    if not isinstance(content, bytes):
        return {}
    return menu_draw.swatches(content[:THEME_LIST_BYTES].decode("utf-8", "replace"))


class _Session:
    """One run of the menu: what is on the screen and what it knows of the files."""

    def __init__(self, args, keymaps):
        self.args, self.keymaps = args, keymaps
        self.targets = (args.options, args.build_yaml)
        # Also checked on Save; checked here so that nobody makes every
        # choice only to be refused at the end.
        for path in self.targets:
            files.check_target(path)
        if os.path.lexists(args.options):
            loaded = model.load(args.options, keymaps)
        else:
            loaded = model.validate(model.default_options(), keymaps)
        self.menu = menu_state.Menu(loaded, keymaps)
        # The build list as this tool last made it; a file that holds
        # anything else was edited by hand.
        self.generated = _render(args, loaded).encode("utf-8")
        self.wrote = False
        self.failure = None

    def _hand_edited(self):
        """Why Save should ask first, or None when it has no reason to."""
        existing = files.read(self.args.build_yaml)
        if existing is None or existing == self.generated:
            return None
        name = _shown(self.args.build_yaml)
        if existing is files.UNREADABLE:
            return f"{name} cannot be read, so it may have been edited by hand."
        return f"{name} was edited by hand."

    def can_build(self):
        """Whether the local build would build what this menu saves."""
        if self.args.build_yaml.absolute() == REPO_ROOT / DEFAULT_BUILD_YAML:
            return True
        name = _shown(self.args.build_yaml)
        self.menu.say(
            f"The local build reads {DEFAULT_BUILD_YAML}, not {name}. Use S to save."
        )
        return False

    def save(self, anyway, sure=False):
        """Write both files and say so on the message line; True when written.

        When the build list was edited by hand the menu asks first, and
        answers yes with the action `anyway`. `sure` says it has asked.
        """
        if not sure:
            reason = self._hand_edited()
            if reason:
                question = f"{reason} Overwrite it? [y/N]"
                self.menu.ask(question, anyway, "Nothing was written.")
                return False
        try:
            options = model.validate(self.menu.options(), self.keymaps)
            texts = (model.options_text(options), _render(self.args, options))
            files.replace_files(
                dict(zip(self.targets, texts)), _command(self.args, "--from-file")
            )
        except model.OptionsError as error:
            self.failure = safe_text(error)
            self.menu.say(self.failure)
            return False
        self.generated = texts[1].encode("utf-8")
        self.wrote, self.failure = True, None
        self.menu.saved()
        return True


def _run(session, screen):
    """Show the menu until it is left; "quit", or "build" once all is saved."""
    menu = session.menu
    mode = menu_draw.colors(os.environ)
    theme_colors = _theme_colors()
    shown, stale = None, True
    while True:
        size = screen.size()
        if stale or size != shown:
            screen.show(menu_draw.frame(menu, *size, mode, theme_colors), size)
            shown, stale = size, False
        for key in screen.keys():
            stale = True
            if not menu_draw.fits(*size):
                # The menu cannot be seen, so no key may change it.
                continue
            action = menu.press(key)
            if action == "quit":
                return "quit"
            if action in ("save", "save anyway"):
                session.save("save anyway", sure=action != "save")
            elif action in ("build", "build anyway"):
                asked = action != "build"
                if session.can_build() and session.save("build anyway", sure=asked):
                    return "build"


def _report(session, stopped=False):
    """After the terminal is back: one line on what happened to the files."""
    lines = ["Stopped."] if stopped else []
    if session.wrote:
        lines += [f"Wrote {_shown(path)}" for path in session.targets]
    else:
        lines.append("Nothing was saved.")
    try:
        print("\n".join(lines), flush=True)
        if session.failure:
            print(f"configure-build: {session.failure}", file=sys.stderr, flush=True)
    except OSError:
        # The terminal is gone, and with it anyone to tell. Point the output
        # at nothing, or Python fails on the same words again as it exits.
        try:
            output = sys.stdout.fileno()
            nothing = os.open(os.devnull, os.O_WRONLY)
            os.dup2(nothing, output)
            os.close(nothing)
        except (OSError, ValueError):
            pass


def _interactive(args, keymaps, screen, build):
    session = _Session(args, keymaps)
    try:
        with screen:
            action = _run(session, screen)
    except KeyboardInterrupt:
        _report(session, stopped=True)
        return 130
    except menu_screen.Stopped as stop:
        _report(session, stopped=True)
        return stop.code
    _report(session)
    if action == "build":
        try:
            return build(REPO_ROOT)
        except (KeyboardInterrupt, EOFError):
            # The build has said where the firmware is, if it moved any.
            print("\nStopped.")
            return 130
    # A save that failed is the last thing the menu said about the files.
    return 2 if session.failure else 0


def _check(args, text):
    build_yaml, options = _shown(args.build_yaml), _shown(args.options)
    existing = files.read(args.build_yaml)
    if existing is files.UNREADABLE:
        print(
            f"{build_yaml} cannot be read; treating it as not matching {options}",
            file=sys.stderr,
        )
        return 1
    if existing != text.encode("utf-8"):
        print(
            f"{build_yaml} does not match {options};"
            f" run {_command(args, '--from-file')}",
            file=sys.stderr,
        )
        return 1
    print(f"{build_yaml} matches {options}")
    return 0


def _is_terminal(stream):
    return stream is not None and stream.isatty()


def main(argv=None, screen=None, build=None) -> int:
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
        default=REPO_ROOT / DEFAULT_SOURCE,
        help="the options file (default: build-options.json in this repository)",
    )
    parser.add_argument(
        "--build-yaml",
        type=Path,
        metavar="PATH",
        default=REPO_ROOT / DEFAULT_BUILD_YAML,
        help="the file to write (default: build.yaml in this repository)",
    )
    args = parser.parse_args(argv)
    interactive = not (args.from_file or args.check or args.show)
    if interactive and screen is None:
        if not (_is_terminal(sys.stdin) and _is_terminal(sys.stdout)):
            print(
                "configure-build: no terminal; use --from-file, --check or --show",
                file=sys.stderr,
            )
            return 2
        screen = menu_screen.Screen(sys.stdin.fileno(), sys.stdout.fileno())
    try:
        keymaps = model.available_keymaps(REPO_ROOT)
        if interactive:
            return _interactive(args, keymaps, screen, build or local_build.run_build)
        options = model.load(args.options, keymaps)
        text = _render(args, options)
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
