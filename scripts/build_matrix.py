#!/usr/bin/env python3
"""List the firmware builds that build.yaml asks for, for the local build and CI."""

import argparse
import datetime
import itertools
import json
import os
from pathlib import Path
import re
import sys

DEFAULT_FILE = Path(__file__).resolve().parent.parent / "build.yaml"

# Every value ends up in a shell command, a file path or a GitHub Actions
# expression, so each one must fully match its pattern.
# No value, and no word of a shield, may start with ".", "/", "@" or "-".
_WORD = "[A-Za-z0-9_][A-Za-z0-9_-]*"
PATTERNS = {
    "name": re.compile(_WORD),
    "keymap": re.compile(_WORD),
    "format": re.compile(_WORD),
    "snippet": re.compile(_WORD),
    "shield": re.compile(f"{_WORD}( {_WORD})*"),
    "board": re.compile("[A-Za-z0-9_][A-Za-z0-9_@./-]*"),
    "file": re.compile("[A-Za-z0-9_][A-Za-z0-9_./-]*"),
}


def _as_list(value, default=None):
    if value is None:
        return [] if default is None else list(default)
    if isinstance(value, list):
        return value
    return [value]


def _text(key, value, pattern=None):
    # What YAML makes of an unquoted no, 010, 1.5, 2026-12-25 or null.
    if isinstance(value, (bool, int, float, datetime.date, type(None))):
        raise ValueError(f"{key}: {value!r} is not text; put it in quotes")
    if not isinstance(value, str):
        raise ValueError(f"{key}: {value!r} must be text")
    allowed = PATTERNS[pattern or key]
    if not allowed.fullmatch(value):
        raise ValueError(f"{key}: {value!r} is not allowed; it must match {allowed.pattern}")
    return value


def _path_text(key, value, pattern=None):
    _text(key, value, pattern)
    if ".." in value.split("/"):
        raise ValueError(f"{key}: {value!r} may not have a '..' part")
    return value


def _joined_files(key, files):
    return ";".join([_path_text(key, path, "file") for path in files])


def _shields(item):
    if "shield" in item:
        return _as_list(item["shield"])
    if "shields" in item:
        return _as_list(item["shields"])
    return []


def _keymaps(item, default):
    value = item.get("keymap")
    if value is None:
        return list(default)
    # Checked here, before any build is skipped: YAML reads an unquoted
    # no, off, yes or 010 as something other than text.
    return [_text("keymap", keymap) for keymap in _as_list(value)]


def _group(entry, board, shield, keymap, conf_files, overlay_files):
    _path_text("board", board)
    _text("shield", shield)
    snippet = entry.get("snippet")
    if snippet is not None:
        _text("snippet", snippet)
    if "name" in entry:
        name = _text("name", entry["name"])
    else:
        name = f"{board}-{shield}" + (f"-{keymap}" if keymap else "")
        if not PATTERNS["name"].fullmatch(name):
            raise ValueError(
                "name: this entry has no name, and the default made from board, shield"
                f" and keymap ({name!r}) is not usable as a name; add a name: line"
            )
    return {
        "board": board,
        "shield": shield,
        "target": shield.split(" ", 1)[0],
        "keymap": keymap,
        "snippet": snippet,
        "name": name,
        "format": _text("format", entry.get("format", "uf2")),
        "extra_conf_files": _joined_files("extra_conf_files", conf_files),
        "extra_dtc_overlay_files": _joined_files("extra_dtc_overlay_files", overlay_files),
    }


def _entry_groups(entry):
    if not isinstance(entry, dict):
        raise ValueError(f"include: {entry!r} is not an entry with its own keys")
    builds = entry.get("builds") or []
    if not isinstance(builds, list) or not all(isinstance(build, dict) for build in builds):
        raise ValueError("builds: expected a list of builds with their own keys")
    boards = _as_list(entry.get("board"))
    keymaps = _keymaps(entry, [None])
    conf_files = _as_list(entry.get("extra_conf_files"))
    overlay_files = _as_list(entry.get("extra_dtc_overlay_files"))
    groups = []
    # An entry without builds is expanded as its own single build.
    for build in builds or [entry]:
        build_conf_files = _as_list(build.get("extra_conf_files"), conf_files)
        build_overlay_files = _as_list(build.get("extra_dtc_overlay_files"), overlay_files)
        for board, shield, keymap in itertools.product(
            _as_list(build.get("board"), boards), _shields(build), _keymaps(build, keymaps)
        ):
            if keymap is None and shield != "settings_reset":
                continue
            groups.append(
                _group(entry, board, shield, keymap, build_conf_files, build_overlay_files)
            )
    return groups


def expand(config):
    if not isinstance(config, dict):
        raise ValueError("the build file must hold keys such as include at the top level")
    entries = config.get("include", [])
    if not isinstance(entries, list):
        raise ValueError("include: expected a list of entries")
    groups = []
    for number, entry in enumerate(entries, 1):
        try:
            groups.extend(_entry_groups(entry))
        except ValueError as error:
            raise ValueError(f"{error} (include entry {number})") from error
    return groups


def release_groups(groups):
    """Unique (name, keymap) pairs, each with the artifact pattern that collects it."""
    seen = set()
    result = []
    for group in groups:
        key = (group["name"], group["keymap"])
        if key in seen:
            continue
        seen.add(key)
        suffix = f"-{group['keymap']}" if group["keymap"] else ""
        result.append({
            "name": group["name"],
            "keymap": group["keymap"],
            "pattern": f"charybdis-{group['name']}-*{suffix}",
        })
    return result


def format_lines(groups):
    """One line per build for a shell read, with the unit separator between fields."""
    return "".join(
        "\x1f".join([
            group["name"],
            group["board"],
            group["shield"],
            group["target"],
            group["keymap"] or "",
            group["extra_conf_files"],
            group["extra_dtc_overlay_files"],
        ]) + "\n"
        for group in groups
    )


def load_config(path):
    try:
        import yaml
    except ImportError as error:
        raise ValueError(
            f"PyYAML is needed to read {path}; the local build and the GitHub build"
            " run inside an image that has it"
        ) from error

    try:
        with open(path, encoding="utf-8") as handle:
            return yaml.safe_load(handle)
    except yaml.YAMLError as error:
        raise ValueError(f"{path} is not valid YAML: {error}") from error


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, default=DEFAULT_FILE, help="default: %(default)s")
    parser.add_argument("--format", required=True, choices=("github", "json", "lines"))
    args = parser.parse_args(argv)

    github_output = os.environ.get("GITHUB_OUTPUT")
    if args.format == "github" and not github_output:
        print("build_matrix: --format github needs GITHUB_OUTPUT to be set", file=sys.stderr)
        return 2

    try:
        groups = expand(load_config(args.file))
        release = release_groups(groups)
        if args.format == "github":
            with open(github_output, "a", encoding="utf-8") as handle:
                handle.write(f"groups={json.dumps(groups, separators=(',', ':'))}\n")
                handle.write(f"release-groups={json.dumps(release, separators=(',', ':'))}\n")
    except (ValueError, OSError) as error:
        print(f"build_matrix: {error}", file=sys.stderr)
        return 1

    if args.format == "github":
        print("Build Matrix:")
        print(json.dumps(groups, indent=2))
        print("Release Groups:")
        print(json.dumps(release, indent=2))
    elif args.format == "json":
        print(json.dumps({"groups": groups, "release_groups": release}, indent=2))
    else:
        sys.stdout.write(format_lines(groups))
    return 0


if __name__ == "__main__":
    sys.exit(main())
