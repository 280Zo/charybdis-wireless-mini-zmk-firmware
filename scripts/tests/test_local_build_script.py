import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "local-build/build_setup.sh"
COMPOSE = ROOT / "local-build/docker-compose.yml"
MATRIX_SCRIPT = ROOT / "scripts/build_matrix.py"

DOWNLOAD_WORDS = re.compile(r"\b(curl|wget|yq|jq)\b")
OUTPUT_ROOT_DEFAULT = 'OUTPUT_ROOT="${OUTPUT_ROOT:-/workspaces/zmk}"'
OUTPUT_CLEANUP = (
    'rm -rf "$OUTPUT_ROOT"/firmwares/charybdis_* "$OUTPUT_ROOT"/firmwares/settings_reset.*'
)
XIAO_RESET_CLEANUP = 'rm -rf "$OUTPUT_ROOT"/firmwares/settings_reset_xiao.*'
BUILD_LOOP = 'for record in "${build_records[@]}"; do'
# Top-level folders no build reads; the sandbox copy leaves them out.
SANDBOX_EXCLUDES = {
    "./.git",
    "./firmwares",
    "./docs",
    "./node_modules",
    "./venv",
    "./local-build",
    "./.superpowers",
    "./keymap-drawer",
    "./.github",
    "./.pmb",
    "./.claude",
    "./.ruff_cache",
}


def _output(command):
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout if result.returncode == 0 else None


def _cannot_run_the_script():
    """Why the script cannot run on this machine, or None when it can."""
    # The script needs mapfile and empty arrays under set -u: bash 4.4 or later.
    version = _output(["bash", "-c", "echo ${BASH_VERSINFO[0]}.${BASH_VERSINFO[1]}"])
    if version is None:
        return "bash is not installed"
    major, minor = (int(part) for part in version.strip().split("."))
    if (major, minor) < (4, 4):
        return f"bash {major}.{minor} is too old for the script (4.4 or later)"
    if "GNU tar" not in (_output(["tar", "--version"]) or ""):
        return "GNU tar is not installed (the sandbox copy uses --anchored)"
    if _output(["python3", "-c", "import yaml"]) is None:
        return "python3 with PyYAML is not installed (scripts/build_matrix.py needs it)"
    return None


SKIP_BEHAVIOR = _cannot_run_the_script()

# Stands in for west: records each build call and writes the files a build leaves.
STAND_IN_WEST = """\
import json
import os
import sys

args = sys.argv[1:]
if args[:1] == ["zephyr-export"]:
    sys.exit(0)
if args[:1] != ["build"]:
    print("stand-in west: unexpected call", args, file=sys.stderr)
    sys.exit(9)


def value(prefix):
    return next(arg[len(prefix):] for arg in args if arg.startswith(prefix))


build_dir = args[args.index("-d") + 1]
sandbox = args[args.index("-s") + 1][: -len("/zmk/app")]
config = value("-DZMK_CONFIG=")
shield = value("-DSHIELD=")
reset_overlay = os.path.join(sandbox, os.environ["WEST_RESET_OVERLAY"])
keymaps = {}
for name in sorted(os.listdir(config)):
    if name.endswith(".keymap"):
        with open(os.path.join(config, name), encoding="utf-8") as handle:
            keymaps[name] = handle.read()
with open(reset_overlay, encoding="utf-8") as handle:
    reset_overlay_text = handle.read()
call = {
    "args": args,
    "cwd": os.getcwd(),
    "sandbox": sandbox,
    "build_dir": build_dir,
    "top_level": sorted(os.listdir(sandbox)),
    "nested": sorted(
        path for path in os.environ["WEST_NESTED"].split(":")
        if os.path.exists(os.path.join(sandbox, path))
    ),
    "config_files": sorted(os.listdir(config)),
    "keymaps": keymaps,
    "reset_overlay": reset_overlay_text,
}
with open(os.environ["WEST_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(call) + "\\n")
# WEST_MISBEHAVE is "<how>=<shield>": fail, fail-after-writing or no-firmware.
how, _, which = os.environ.get("WEST_MISBEHAVE", "").partition("=")
if which != shield:
    how = ""
if how == "fail":
    print("stand-in west: failing on purpose for", shield, file=sys.stderr)
    sys.exit(1)
os.makedirs(os.path.join(build_dir, "zephyr"))
for name in ("zmk.uf2", "zephyr.dts", ".config"):
    if name == "zmk.uf2" and how == "no-firmware":
        continue
    with open(os.path.join(build_dir, "zephyr", name), "w", encoding="utf-8") as handle:
        handle.write(f"{name} for {shield}\\n")
if how == "fail-after-writing":
    print("stand-in west: failing after writing the firmware for", shield, file=sys.stderr)
    sys.exit(1)
"""

SHIELDS = ("charybdis_left_dongle", "charybdis_right_dongle", "charybdis_dongle")
RESET_OVERLAY = "zmk/app/boards/shields/settings_reset/settings_reset.overlay"
# A build with USB logging leaves this one out.
FEATURE_CONF = "dongle_prospector_features/b.conf"
PUBLISHING = "=== PUBLISHING ARTIFACT & CLEANING UP ==="
# Folders the sandbox copy must keep although a top-level folder of the same name is left out.
NESTED = ("zmk/.git", "zmk/docs", "zephyr/.git", "modules/lib/x/docs", "modules/lib/x/venv")
PREVIOUS_FIRMWARE = (
    "firmwares/charybdis_dongle/colemak_dh/charybdis_left_dongle.uf2",
    "firmwares/settings_reset.uf2",
)
# Under firmwares/ but not build output: no run may touch these.
PROTECTED = (
    "firmwares/.gitignore",
    "firmwares/update-test/sub/keep.txt",
    "firmwares/known-good-2026-10-25/colemak_dh/charybdis_dongle.uf2",
    "firmwares/before-theme-build-20261225-101500/charybdis_dongle/old.uf2",
)
BUILD_LIST = """\
include:
  - name: settings_reset
    board: nice_nano//zmk
    shield: settings_reset
  - name: dongle_prospector_nano_no_sensor
    board: nice_nano//zmk
    keymap: [colemak_dh]
    builds:
      - shield: charybdis_left_dongle
      - shield: "charybdis_dongle prospector_adapter"
        board: seeeduino_xiao_ble
        extra_conf_files:
          - dongle_prospector/a.conf
          - dongle_prospector_features/b.conf
        extra_dtc_overlay_files: dongle_prospector/c.overlay
  - name: bt
    board: nice_nano//zmk
    keymap: qwerty
    shield: charybdis_right_dongle
"""


def read(path):
    return path.read_text(encoding="utf-8")


def code_lines(text):
    return [
        (number, line)
        for number, line in enumerate(text.splitlines(), 1)
        if not line.lstrip().startswith("#")
    ]


def commands(text):
    """The script's code lines, with backslash continuations joined into one line."""
    joined = re.sub(r"\\\n[ \t]*", "", text)
    return [line.strip() for _, line in code_lines(joined)]


class LocalBuildScriptTests(unittest.TestCase):
    def test_script_passes_bash_syntax_check(self):
        result = subprocess.run(
            ["bash", "-n", str(SCRIPT)], capture_output=True, text=True, check=False
        )

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_script_downloads_nothing(self):
        found = [
            f"line {number}: {line.strip()}"
            for number, line in code_lines(read(SCRIPT))
            if DOWNLOAD_WORDS.search(line)
        ]

        self.assertEqual(found, [])

    def test_script_uses_the_shared_matrix(self):
        text = read(SCRIPT)

        # assertTrue keeps a failure from printing the whole script.
        self.assertTrue("scripts/build_matrix.py" in text, "build_matrix.py is not called")
        self.assertTrue("--format lines" in text, "--format lines is not used")

    def test_matrix_exit_status_is_not_hidden(self):
        calls = [line for _, line in code_lines(read(SCRIPT)) if "build_matrix.py" in line]

        self.assertEqual(len(calls), 1, calls)
        # A process substitution would throw the exit status away.
        self.assertNotIn("<(", calls[0])
        self.assertTrue(calls[0].lstrip().startswith("if ! "), calls[0])

    def test_matrix_records_are_split_on_the_unit_separator(self):
        self.assertTrue(
            "IFS=$'\\x1f' read -r " in read(SCRIPT),
            "no read that splits on the unit separator",
        )

    def test_script_widens_no_permissions(self):
        found = [
            f"line {number}: {line.strip()}"
            for number, line in code_lines(read(SCRIPT))
            if "chmod" in line
        ]

        self.assertEqual(found, [])

    def test_cleanup_only_removes_firmware_output(self):
        lines = [line.strip() for _, line in code_lines(read(SCRIPT))]
        removals = [line for line in lines if re.search(r"\brm\b", line) and "firmwares" in line]

        self.assertEqual(removals, [OUTPUT_CLEANUP, XIAO_RESET_CLEANUP])
        # The output root is the container's mount point. Only the tests give
        # the script another one; the compose file never does.
        roots = [
            line
            for line in lines
            if "/workspaces/zmk" in line or line.startswith("OUTPUT_ROOT=")
        ]
        self.assertEqual(roots, [OUTPUT_ROOT_DEFAULT])
        self.assertNotIn("OUTPUT_ROOT", read(COMPOSE))

    def test_previous_firmware_is_cleared_after_the_checks_and_the_copy(self):
        lines = [line for _, line in code_lines(read(SCRIPT))]
        matrix = next(index for index, line in enumerate(lines) if "build_matrix.py" in line)
        loops = [index for index, line in enumerate(lines) if line == BUILD_LOOP]

        # Two loops over the records: the check of their files, then the builds.
        self.assertEqual(len(loops), 2, loops)
        copy = lines.index("setup_sandbox")
        cleanup = lines.index(OUTPUT_CLEANUP)
        order = [matrix, loops[0], copy, cleanup, loops[1]]
        self.assertEqual(order, sorted(order))

    def test_sandbox_copy_excludes_are_anchored(self):
        copies = [
            command
            for command in commands(read(SCRIPT))
            if command.startswith("tar ") and " -cf " in command
        ]

        self.assertEqual(len(copies), 1, copies)
        copy = copies[0]
        excludes = re.findall(r"--exclude[= ](\S+)", copy)
        self.assertEqual(set(excludes), SANDBOX_EXCLUDES)
        self.assertEqual(len(excludes), len(SANDBOX_EXCLUDES), excludes)
        # Unanchored, .git and docs would also match inside zephyr/, zmk/ and
        # modules/. tar applies --anchored only to the excludes that follow it.
        self.assertIn("--anchored", copy)
        self.assertLess(copy.index("--anchored"), copy.index("--exclude"))
        self.assertNotIn("--no-anchored", copy)

    def test_sandbox_is_made_once(self):
        lines = [line for _, line in code_lines(read(SCRIPT))]
        made = [line for line in lines if "SANDBOX_ROOT=$(mktemp -d)" in line]

        self.assertEqual(len(made), 1, made)
        # Called at the top level, before the loop over the builds (the last one).
        self.assertEqual(lines.count("setup_sandbox"), 1)
        self.assertLess(
            lines.index("setup_sandbox"), len(lines) - 1 - lines[::-1].index(BUILD_LOOP)
        )

    def test_sandbox_is_removed_by_a_guarded_exit_trap(self):
        lines = [line.strip() for _, line in code_lines(read(SCRIPT))]
        removals = [line for line in lines if re.search(r"\brm\b", line) and "SANDBOX_ROOT" in line]

        self.assertTrue("trap cleanup_sandbox EXIT" in lines, "no EXIT trap for the sandbox")
        self.assertEqual(len(removals), 1, removals)
        self.assertTrue(removals[0].startswith('rm -rf -- "$SANDBOX_ROOT"'), removals[0])
        # An empty path must never reach rm.
        self.assertTrue(
            'if [[ -n "$SANDBOX_ROOT" && -d "$SANDBOX_ROOT" ]]; then' in lines,
            "the sandbox removal is not guarded against an empty path",
        )

    def test_compose_passes_build_yaml(self):
        self.assertTrue(
            "BUILD_YAML: ${BUILD_YAML:-}" in read(COMPOSE),
            "docker-compose.yml does not pass BUILD_YAML to the container",
        )


@unittest.skipIf(SKIP_BEHAVIOR is not None, SKIP_BEHAVIOR or "")
class LocalBuildBehaviorTests(unittest.TestCase):
    """The script itself, run on a small temporary tree with a stand-in west on PATH."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="local-build-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.tree = self.tmp / "repo"
        # TMPDIR for the script, so its sandbox and build folders land here.
        # Beside the tree, not inside it: the sandbox is a copy of the tree.
        self.scratch = self.tmp / "scratch"
        self.west_log = self.tmp / "west.jsonl"
        for folder in (self.scratch, self.tmp / "home", self.tmp / "bin"):
            folder.mkdir(parents=True)
        west = self.tmp / "bin/west"
        west.write_text(f"#!{sys.executable}\n{STAND_IN_WEST}", encoding="utf-8")
        west.chmod(0o755)

        self.write("local-build/build_setup.sh", read(SCRIPT))
        self.write("scripts/build_matrix.py", read(MATRIX_SCRIPT))
        self.write("build.yaml", BUILD_LIST)
        self.write(".west/config")
        for shield in SHIELDS:
            self.write(f"boards/shields/{shield}/{shield}.overlay")
        self.write(RESET_OVERLAY, "rows = <0>;\nevents = <>;\n")
        for keymap in ("colemak_dh", "qwerty"):
            self.write(f"config/keymaps/{keymap}.keymap", f"{keymap}\n")
        self.write("config/charybdis/charybdis_dongle.conf")
        # The extra files BUILD_LIST names, so the list is one the script accepts.
        for extra in ("dongle_prospector/a.conf", "dongle_prospector/c.overlay", FEATURE_CONF):
            self.write(f"config/{extra}")
        for folder in (*NESTED, *(exclude[2:] for exclude in SANDBOX_EXCLUDES)):
            self.write(f"{folder}/file")
        for path in (*PREVIOUS_FIRMWARE, *PROTECTED):
            self.write(path, f"before the run: {path}\n")

    def write(self, path, text=""):
        target = self.tree / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def run_script(self, **settings):
        env = {
            "PATH": f"{self.tmp / 'bin'}{os.pathsep}{os.environ.get('PATH', os.defpath)}",
            "HOME": str(self.tmp / "home"),
            "TMPDIR": str(self.scratch),
            "LC_ALL": "C",
            # The script's output root defaults to the container's mount point.
            "OUTPUT_ROOT": str(self.tree),
            "SKIP_WEST_UPDATE": "true",
            "WEST_LOG": str(self.west_log),
            "WEST_NESTED": ":".join(NESTED),
            "WEST_RESET_OVERLAY": RESET_OVERLAY,
            **settings,
        }
        return subprocess.run(
            ["bash", "local-build/build_setup.sh"],
            cwd=self.tree,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )

    def calls(self):
        if not self.west_log.exists():
            return []
        return [json.loads(line) for line in read(self.west_log).splitlines()]

    def unchanged(self, paths):
        return [
            path
            for path in paths
            if (self.tree / path).is_file()
            and read(self.tree / path) == f"before the run: {path}\n"
        ]

    def errors(self, result):
        return [line for line in result.stderr.splitlines() if line.startswith("[ERROR]")]

    def assert_nothing_was_built_or_cleared(self, result):
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.unchanged(PREVIOUS_FIRMWARE), list(PREVIOUS_FIRMWARE))
        self.assertEqual(self.unchanged(PROTECTED), list(PROTECTED))
        # No sandbox is left behind either.
        self.assertEqual(os.listdir(self.scratch), [])
        self.assertNotIn("=== BUILD COMPLETE ===", result.stdout)

    def assert_only_build_folders_are_left(self, calls):
        self.assertEqual({call["sandbox"] for call in calls}, {calls[0]["sandbox"]})
        self.assertFalse(os.path.exists(calls[0]["sandbox"]))
        self.assertEqual(
            sorted(os.listdir(self.scratch)),
            sorted(os.path.basename(call["build_dir"]) for call in calls),
        )

    def test_refused_build_list_keeps_the_previous_firmware(self):
        self.write("build.yaml", BUILD_LIST.replace("keymap: qwerty", "keymap: no"))

        result = self.run_script()

        self.assert_nothing_was_built_or_cleared(result)
        self.assertIn("build_matrix: keymap: False is not text", result.stderr)
        self.assertEqual(
            self.errors(result),
            [f"[ERROR] Could not read the build list from {self.tree}/build.yaml"],
        )

    def test_build_list_from_build_yaml_setting_is_the_one_checked(self):
        self.write("other.yaml", "include: [1]\n")

        result = self.run_script(BUILD_YAML=str(self.tree / "other.yaml"))

        self.assert_nothing_was_built_or_cleared(result)
        self.assertEqual(
            self.errors(result),
            [f"[ERROR] Could not read the build list from {self.tree}/other.yaml"],
        )

    def test_empty_build_list_changes_nothing(self):
        self.write("build.yaml", "include: []\n")

        result = self.run_script()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("[WARN] No build entries defined in build.yaml", result.stdout)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.unchanged(PREVIOUS_FIRMWARE), list(PREVIOUS_FIRMWARE))
        self.assertEqual(os.listdir(self.scratch), [])

    def test_misspelled_shield_keeps_the_previous_firmware(self):
        self.write(
            "build.yaml", BUILD_LIST.replace("charybdis_left_dongle", "charybdis_lfet_dongle")
        )

        result = self.run_script()

        self.assert_nothing_was_built_or_cleared(result)
        self.assertEqual(
            self.errors(result)[:-1],
            [
                '[ERROR] Shield "charybdis_lfet_dongle": no overlay at'
                " boards/shields/charybdis_lfet_dongle/charybdis_lfet_dongle.overlay"
            ],
        )
        self.assertIn("the previous firmware was left in place", self.errors(result)[-1])

    def test_missing_keymap_keeps_the_previous_firmware(self):
        self.write("build.yaml", BUILD_LIST.replace("keymap: qwerty", "keymap: dvorak"))

        result = self.run_script()

        self.assert_nothing_was_built_or_cleared(result)
        self.assertEqual(
            self.errors(result)[:-1],
            ['[ERROR] Keymap "dvorak": no file at config/keymaps/dvorak.keymap'],
        )

    def test_every_missing_file_is_listed_once(self):
        self.write(
            "build.yaml",
            """\
include:
  - name: bt
    board: nice_nano//zmk
    keymap: [colemak_dh, dvorak]
    builds:
      - shield: charybdis_lfet_dongle
      - shield: "charybdis_dongel prospector_adapter"
      - shield: charybdis_right_dongle
  - name: settings_reset
    board: nice_nano//zmk
    shield: settings_reset
""",
        )
        (self.tree / RESET_OVERLAY).unlink()

        result = self.run_script()

        self.assert_nothing_was_built_or_cleared(result)
        self.assertEqual(
            self.errors(result),
            [
                '[ERROR] Shield "charybdis_lfet_dongle": no overlay at'
                " boards/shields/charybdis_lfet_dongle/charybdis_lfet_dongle.overlay",
                '[ERROR] Keymap "dvorak": no file at config/keymaps/dvorak.keymap',
                '[ERROR] Shield "charybdis_dongel prospector_adapter": no overlay at'
                " boards/shields/charybdis_dongel/charybdis_dongel.overlay",
                f'[ERROR] Shield "settings_reset": no overlay at {RESET_OVERLAY}',
                f"[ERROR] {self.tree}/build.yaml asks for builds whose files are missing."
                " Nothing was built and the previous firmware was left in place.",
            ],
        )

    @unittest.skipIf(
        hasattr(os, "geteuid") and os.geteuid() == 0, "root can read a file with no permissions"
    )
    def test_failed_copy_keeps_the_previous_firmware_and_removes_the_sandbox(self):
        self.write("config/unreadable.conf")
        (self.tree / "config/unreadable.conf").chmod(0)

        result = self.run_script()

        self.assert_nothing_was_built_or_cleared(result)
        self.assertIn("tar: ./config/unreadable.conf: Cannot open", result.stderr)
        self.assertIn("Cleaning up sandbox...", result.stdout)

    def test_missing_extra_files_are_listed_with_the_other_problems(self):
        self.write(
            "build.yaml",
            """\
include:
  - name: settings_reset
    board: nice_nano//zmk
    shield: settings_reset
    extra_conf_files: reset_typo.conf
  - name: bt
    board: nice_nano//zmk
    keymap: [colemak_dh, dvorak]
    extra_dtc_overlay_files: [dongle_prospector/c.overlay, dongle_prospector/typo.overlay]
    builds:
      - shield: charybdis_left_dongle
        extra_conf_files: [dongle_prospector/a.conf, dongle_prospector/typo.conf]
      - shield: charybdis_right_dongle
""",
        )

        result = self.run_script()

        self.assert_nothing_was_built_or_cleared(result)
        self.assertEqual(
            self.errors(result)[:-1],
            [
                '[ERROR] Extra conf file "reset_typo.conf": no file at config/reset_typo.conf',
                '[ERROR] Extra conf file "dongle_prospector/typo.conf":'
                " no file at config/dongle_prospector/typo.conf",
                '[ERROR] Extra overlay file "dongle_prospector/typo.overlay":'
                " no file at config/dongle_prospector/typo.overlay",
                '[ERROR] Keymap "dvorak": no file at config/keymaps/dvorak.keymap',
            ],
        )

    def test_extra_conf_file_is_found_where_the_build_finds_it(self):
        # install_configs copies config/charybdis/*.conf to the top of the config
        # folder, so a bare .conf name from there is a file the build has.
        self.write(
            "build.yaml", BUILD_LIST.replace("dongle_prospector/a.conf", "charybdis_dongle.conf")
        )

        result = self.run_script()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        dongle = self.calls()[2]
        config = f"{dongle['sandbox']}/zmk/app/config"
        self.assertIn(
            f"-DEXTRA_CONF_FILE={config}/charybdis_dongle.conf;{config}/{FEATURE_CONF}",
            dongle["args"],
        )

    def test_only_conf_files_are_looked_up_in_the_charybdis_folder(self):
        self.write("config/charybdis/only_here.overlay")
        self.write(
            "build.yaml", BUILD_LIST.replace("dongle_prospector/c.overlay", "only_here.overlay")
        )

        result = self.run_script()

        self.assert_nothing_was_built_or_cleared(result)
        self.assertEqual(
            self.errors(result)[:-1],
            ['[ERROR] Extra overlay file "only_here.overlay": no file at config/only_here.overlay'],
        )

    def test_missing_feature_file_matters_unless_usb_logging_drops_it(self):
        (self.tree / "config" / FEATURE_CONF).unlink()

        refused = self.run_script()

        self.assert_nothing_was_built_or_cleared(refused)
        self.assertEqual(
            self.errors(refused)[:-1],
            [f'[ERROR] Extra conf file "{FEATURE_CONF}": no file at config/{FEATURE_CONF}'],
        )

        built = self.run_script(ENABLE_USB_LOGGING="true")

        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        self.assertEqual(len(self.calls()), 4)

    def test_relative_output_root_is_refused(self):
        # Once the script has moved into the sandbox, a relative output root
        # would point inside it, and the new firmware would go with the sandbox.
        for output_root in ("output", "./output", ".."):
            with self.subTest(output_root=output_root):
                result = self.run_script(OUTPUT_ROOT=output_root)

                self.assert_nothing_was_built_or_cleared(result)
                self.assertEqual(
                    self.errors(result),
                    [f'[ERROR] OUTPUT_ROOT must be an absolute path, not "{output_root}"'],
                )

    def test_failed_build_stops_the_run_and_removes_the_sandbox(self):
        result = self.run_script(WEST_MISBEHAVE="fail=charybdis_left_dongle")

        calls = self.calls()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(
            [call["args"][-2] for call in calls],
            ["-DSHIELD=settings_reset", "-DSHIELD=charybdis_left_dongle"],
        )
        self.assert_only_build_folders_are_left(calls)
        self.assertNotIn("=== BUILD COMPLETE ===", result.stdout)
        self.assertEqual(self.unchanged(PROTECTED), list(PROTECTED))
        # The image before the failure is published, none after it.
        self.assertEqual(
            read(self.tree / "firmwares/settings_reset.uf2"), "zmk.uf2 for settings_reset\n"
        )
        self.assertFalse((self.tree / "firmwares/charybdis_bt").exists())

    def assert_run_stopped_at_the_left_image(self, result):
        calls = self.calls()
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("=== BUILD COMPLETE ===", result.stdout)
        self.assertEqual(
            [call["args"][-2] for call in calls],
            ["-DSHIELD=settings_reset", "-DSHIELD=charybdis_left_dongle"],
        )
        # Only the image before it was published; its own output folder was never made.
        self.assertEqual(result.stdout.count(PUBLISHING), 1, result.stdout)
        kept = {path.split("/")[1] for path in PROTECTED}
        self.assertEqual(
            set(os.listdir(self.tree / "firmwares")), kept | {"file", "settings_reset.uf2"}
        )
        self.assert_only_build_folders_are_left(calls)

    def test_firmware_from_a_failed_build_is_not_published(self):
        # The firmware file is there, so only west's exit status says the build failed.
        result = self.run_script(WEST_MISBEHAVE="fail-after-writing=charybdis_left_dongle")

        self.assert_run_stopped_at_the_left_image(result)
        self.assertIn("stand-in west: failing after writing the firmware", result.stderr)

    def test_build_that_leaves_no_firmware_stops_the_run(self):
        # west reports success, so only the missing file says the build failed.
        result = self.run_script(WEST_MISBEHAVE="no-firmware=charybdis_left_dongle")

        self.assert_run_stopped_at_the_left_image(result)
        self.assertIn(
            "[WARN] No firmware artifact found for charybdis_left_dongle-colemak_dh-nice_nano//zmk",
            result.stdout,
        )

    def test_record_fields_reach_the_build(self):
        result = self.run_script()

        calls = self.calls()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(calls), 4, result.stdout)
        sandbox = calls[0]["sandbox"]
        config = f"{sandbox}/zmk/app/config"
        modules = (
            f"-DZMK_EXTRA_MODULES={sandbox}/boards;{sandbox}/zmk-pmw3610-driver;"
            f"{sandbox}/prospector-zmk-module"
        )

        def build(call, board, *rest):
            start = ["build", "--pristine", "-s", f"{sandbox}/zmk/app", "-d", call["build_dir"]]
            return [*start, "-b", board, *rest, modules]

        zmk_config = f"-DZMK_CONFIG={config}"
        self.assertEqual(
            [call["args"] for call in calls],
            [
                # No keymap and no extra files: the fields after them still land in place.
                build(calls[0], "nice_nano//zmk", "--", zmk_config, "-DSHIELD=settings_reset"),
                build(
                    calls[1], "nice_nano//zmk", "--", zmk_config, "-DSHIELD=charybdis_left_dongle"
                ),
                # A shield with a space stays one argument; each list is joined with ";".
                build(
                    calls[2],
                    "seeeduino_xiao_ble",
                    "-S",
                    "studio-rpc-usb-uart",
                    "--",
                    zmk_config,
                    "-DSHIELD=charybdis_dongle prospector_adapter",
                    f"-DEXTRA_CONF_FILE={config}/dongle_prospector/a.conf;"
                    f"{config}/dongle_prospector_features/b.conf",
                    f"-DEXTRA_DTC_OVERLAY_FILE={config}/dongle_prospector/c.overlay",
                ),
                build(
                    calls[3], "nice_nano//zmk", "--", zmk_config, "-DSHIELD=charybdis_right_dongle"
                ),
            ],
        )
        self.assertEqual({call["cwd"] for call in calls}, {f"{sandbox}/zmk"})
        # Each build gets its own keymap under the target's name, and no other build's.
        self.assertEqual(
            [call["keymaps"] for call in calls],
            [
                {},
                {"charybdis_left_dongle.keymap": "colemak_dh\n"},
                {"charybdis_dongle.keymap": "colemak_dh\n"},
                {"charybdis_right_dongle.keymap": "qwerty\n"},
            ],
        )
        self.assertIn("charybdis_dongle.conf", calls[0]["config_files"])
        prospector = "firmwares/charybdis_dongle_prospector_nice_nanov2_no_sensor/colemak_dh"
        self.assertEqual(
            {
                path: read(self.tree / path)
                for path in (
                    "firmwares/settings_reset.uf2",
                    f"{prospector}/charybdis_left_dongle.uf2",
                    f"{prospector}/charybdis_dongle.uf2",
                    "firmwares/charybdis_bt/qwerty/charybdis_right_dongle.uf2",
                )
            },
            {
                "firmwares/settings_reset.uf2": "zmk.uf2 for settings_reset\n",
                f"{prospector}/charybdis_left_dongle.uf2": "zmk.uf2 for charybdis_left_dongle\n",
                f"{prospector}/charybdis_dongle.uf2": (
                    "zmk.uf2 for charybdis_dongle prospector_adapter\n"
                ),
                "firmwares/charybdis_bt/qwerty/charybdis_right_dongle.uf2": (
                    "zmk.uf2 for charybdis_right_dongle\n"
                ),
            },
        )

    def test_successful_run_replaces_only_build_output(self):
        result = self.run_script()

        calls = self.calls()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("=== BUILD COMPLETE ===", result.stdout)
        self.assertEqual(self.unchanged(PROTECTED), list(PROTECTED))
        self.assertFalse((self.tree / "firmwares/charybdis_dongle").exists())
        self.assert_only_build_folders_are_left(calls)

    def test_sandbox_holds_what_builds_read_and_nothing_else(self):
        result = self.run_script()

        calls = self.calls()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        excluded = {exclude[2:] for exclude in SANDBOX_EXCLUDES}
        for call in calls:
            self.assertEqual(excluded & set(call["top_level"]), set())
            self.assertIn(".west", call["top_level"])
            self.assertEqual(call["nested"], sorted(NESTED))
        # The settings_reset patch is made in the sandbox, never in the checkout.
        self.assertEqual(calls[0]["reset_overlay"], "rows = <1>;\nevents = <0>;\n")
        self.assertEqual(read(self.tree / RESET_OVERLAY), "rows = <0>;\nevents = <>;\n")

    def test_usb_logging_drops_prospector_feature_configs(self):
        result = self.run_script(ENABLE_USB_LOGGING="true")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        call = self.calls()[2]
        dongle = call["args"]
        snippets = dongle[dongle.index("-b") + 2 : dongle.index("--")]
        self.assertEqual(snippets, ["-S", "zmk-usb-logging"])
        # The whole argument: the feature config is gone, the other one stays.
        self.assertIn(
            f"-DEXTRA_CONF_FILE={call['sandbox']}/zmk/app/config/dongle_prospector/a.conf", dongle
        )
        self.assertIn(
            "[INFO] USB logging enabled; skipping Prospector feature config:"
            " dongle_prospector_features/b.conf",
            result.stdout,
        )

    def test_xiao_settings_reset_gets_its_own_file(self):
        entry = "  - name: {}\n    board: {}//zmk\n    shield: settings_reset\n"
        self.write(
            "build.yaml",
            "include:\n"
            + entry.format("settings_reset", "nice_nano")
            + entry.format("settings_reset_xiao", "xiao_ble"),
        )
        self.write("firmwares/settings_reset_xiao.bin", "old build")

        result = self.run_script()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for name in ("settings_reset.uf2", "settings_reset_xiao.uf2"):
            self.assertEqual(
                read(self.tree / "firmwares" / name), "zmk.uf2 for settings_reset\n"
            )
        self.assertFalse((self.tree / "firmwares/settings_reset_xiao.bin").exists())

    def test_preserved_artifacts_cover_settings_reset(self):
        result = self.run_script(PRESERVE_BUILD_ARTIFACTS="true")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        preserved = self.tree / "local-build/preserved-artifacts"
        self.assertEqual(
            read(preserved / "settings_reset/settings_reset_no_keymap/settings_reset/config.txt"),
            ".config for settings_reset\n",
        )
        self.assertEqual(
            read(preserved / "charybdis_bt/qwerty/charybdis_right_dongle/zephyr.dts"),
            "zephyr.dts for charybdis_right_dongle\n",
        )


if __name__ == "__main__":
    unittest.main()
