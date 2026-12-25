import importlib.util
from pathlib import Path
import re
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((ROOT / ".github/workflows").glob("*.yml"))
BUILD = ROOT / ".github/workflows/build.yml"
DRAW = ROOT / ".github/workflows/draw_keymaps.yml"
HAVE_YAML = importlib.util.find_spec("yaml") is not None

USES = re.compile(r"^\s*-?\s*uses:\s*(\S+)(.*)$")
PINNED_ACTION = re.compile(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}")
CONTAINER = re.compile(r"^\s*(?:container|image):\s*(\S+)")
PINNED_IMAGE = re.compile(r"[\w./-]+@sha256:[0-9a-f]{64}")
RUN = re.compile(r"^(\s*)(-\s+)?run:\s*(.*)$")
PIP_PACKAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*==[0-9][A-Za-z0-9.]*")
NPM_PACKAGE = re.compile(r"(@[\w.-]+/)?[\w.-]+@[0-9]+\.[0-9]+\.[0-9]+")
FLOATING = ("/latest/", "@latest", ":stable", ":latest")
MATRIX_COMMAND = "python3 scripts/build_matrix.py --format github"
BUILD_STEP_ENV = {
    "KM": "${{ matrix.group.keymap }}",
    "NM": "${{ matrix.group.name }}",
    "BD": "${{ matrix.group.board }}",
    "SH": "${{ matrix.group.shield }}",
    "TARGET": "${{ matrix.group.target }}",
    "EXTRA_CONF_FILES": "${{ matrix.group.extra_conf_files }}",
    "EXTRA_DTC_OVERLAY_FILES": "${{ matrix.group.extra_dtc_overlay_files }}",
}


def read(path):
    return path.read_text(encoding="utf-8")


def numbered(text):
    return list(enumerate(text.splitlines(), 1))


def code_lines(text):
    return [(n, line) for n, line in numbered(text) if not line.lstrip().startswith("#")]


def run_script_lines(text):
    """Every script line of every run: key, block or one-line, with its line number."""
    lines = text.splitlines()
    found = []
    index = 0
    while index < len(lines):
        match = RUN.match(lines[index])
        index += 1
        if not match:
            continue
        key_indent = len(match.group(1)) + len(match.group(2) or "")
        rest = match.group(3)
        if not re.fullmatch(r"[|>][-+0-9]*", rest):
            found.append((index, rest))
            continue
        while index < len(lines):
            line = lines[index]
            if line.strip() and len(line) - len(line.lstrip()) <= key_indent:
                break
            found.append((index + 1, line))
            index += 1
    return found


def top_level_block(text, key):
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.rstrip() != f"{key}:":
            continue
        block = []
        for following in lines[index + 1:]:
            if following.strip() and not following[0].isspace():
                break
            if following.strip() and not following.lstrip().startswith("#"):
                block.append(following.strip())
        return block
    return None


def first_line_with(text, needle):
    for number, line in numbered(text):
        if needle in line:
            return number
    return None


class HelperTests(unittest.TestCase):
    def test_run_script_lines_reads_block_and_one_line_forms(self):
        text = (
            "jobs:\n"
            "  a:\n"
            "    steps:\n"
            "      - run: echo one\n"
            "      - name: two\n"
            "        run: |\n"
            "          echo two\n"
            "\n"
            "          # ${{ three }}\n"
            "      - name: after\n"
            "        with:\n"
            "          value: ${{ not.a.script }}\n"
            "    other:\n"
            "    - run: |\n"
            "        echo four\n"
            "    - uses: x/y@v1\n"
        )

        self.assertEqual(
            [line.strip() for _, line in run_script_lines(text) if line.strip()],
            ["echo one", "echo two", "# ${{ three }}", "echo four"],
        )

    def test_top_level_block_stops_at_the_next_top_level_key(self):
        text = (
            "on:\n"
            "  push:\n"
            "permissions:\n"
            "  contents: read\n"
            "\n"
            "jobs:\n"
            "  a:\n"
            "    permissions:\n"
            "      x: y\n"
        )

        self.assertEqual(top_level_block(text, "permissions"), ["contents: read"])
        self.assertIsNone(top_level_block(text, "env"))


class WorkflowTests(unittest.TestCase):
    def test_there_are_workflows_to_check(self):
        self.assertEqual([path.name for path in WORKFLOWS], ["build.yml", "draw_keymaps.yml"])

    def test_every_action_is_pinned_to_a_commit(self):
        for path in WORKFLOWS:
            found = 0
            for number, line in numbered(read(path)):
                match = USES.match(line)
                if not match:
                    continue
                found += 1
                with self.subTest(workflow=path.name, line=number):
                    self.assertRegex(match.group(1), f"^{PINNED_ACTION.pattern}$")
                    self.assertRegex(match.group(2), r"^\s+# v\d")
            self.assertGreater(found, 0, path.name)

    def test_containers_are_pinned_by_digest(self):
        images = {}
        for path in WORKFLOWS:
            for number, line in code_lines(read(path)):
                match = CONTAINER.match(line)
                if not match:
                    continue
                images.setdefault(path.name, []).append(match.group(1))
                with self.subTest(workflow=path.name, line=number):
                    self.assertRegex(match.group(1), f"^{PINNED_IMAGE.pattern}$")

        # The matrix job and the build job run in the same image.
        self.assertEqual(len(images.get("build.yml", [])), 2)
        self.assertEqual(len(set(images["build.yml"])), 1)

    def test_no_floating_downloads(self):
        for path in WORKFLOWS:
            for number, line in code_lines(read(path)):
                with self.subTest(workflow=path.name, line=number):
                    for token in FLOATING:
                        self.assertNotIn(token, line)
                    for command, package in (("pip", PIP_PACKAGE), ("npm", NPM_PACKAGE)):
                        match = re.search(rf"\b{command}3? install\b(.*)", line)
                        if not match:
                            continue
                        packages = [a for a in match.group(1).split() if not a.startswith("-")]
                        self.assertTrue(packages, line)
                        for name in packages:
                            self.assertRegex(name, f"^{package.pattern}$")

    def test_no_expressions_inside_run_scripts(self):
        for path in WORKFLOWS:
            script = run_script_lines(read(path))
            self.assertTrue(script, path.name)
            for number, line in script:
                with self.subTest(workflow=path.name, line=number):
                    self.assertNotIn("${{", line)

    def test_workflows_declare_default_permissions(self):
        for path in WORKFLOWS:
            with self.subTest(workflow=path.name):
                self.assertEqual(top_level_block(read(path), "permissions"), ["contents: read"])

    def test_no_chmod_777(self):
        for path in WORKFLOWS:
            with self.subTest(workflow=path.name):
                self.assertNotRegex(read(path), r"chmod\s+(-\S+\s+)*0?777")

    def test_font_archive_is_checksummed(self):
        text = read(DRAW)
        download = first_line_with(text, "nerd-fonts/releases/download/v")
        check = first_line_with(text, "sha256sum -c")
        extract = first_line_with(text, "tar -x")

        self.assertIsNotNone(download)
        self.assertIsNotNone(check)
        self.assertIsNotNone(extract)
        self.assertLess(download, check)
        self.assertLess(check, extract)
        self.assertRegex(
            text.splitlines()[check - 1],
            r'^\s*echo "[0-9a-f]{64}  \$FONT_ARCHIVE" \| sha256sum -c -$',
        )

    def test_font_step_stops_on_a_failed_command(self):
        text = read(DRAW)
        check = first_line_with(text, "sha256sum -c")
        self.assertIsNotNone(check)
        script = run_script_lines(text)
        numbers = [number for number, _ in script]
        start = numbers.index(check)
        while start > 0 and numbers[start - 1] == numbers[start] - 1:
            start -= 1

        self.assertEqual(script[start][1].strip(), "set -euo pipefail")

    def test_build_matrix_comes_from_the_shared_script(self):
        text = read(BUILD)

        self.assertIn(MATRIX_COMMAND, text)
        self.assertNotIn("import yaml", text)
        self.assertNotIn("setup-python", text)
        self.assertNotIn("pip install", text)
        self.assertIn("${{ steps.make-groups.outputs.groups }}", text)
        self.assertIn("${{ steps.make-groups.outputs.release-groups }}", text)

    def test_keymap_images_are_not_executable(self):
        if shutil.which("git") is None:
            self.skipTest("git is not installed")
        listed = subprocess.run(
            ["git", "ls-files", "-s", "keymap-drawer"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        if listed.returncode != 0:
            self.skipTest(f"git cannot read this folder: {listed.stderr.strip()}")

        self.assertTrue(listed.stdout.strip())
        self.assertEqual(
            [line for line in listed.stdout.splitlines() if line.startswith("100755")], []
        )

    @unittest.skipUnless(HAVE_YAML, "PyYAML is not installed")
    def test_workflows_parse_as_yaml(self):
        import yaml

        parsed = {path.name: yaml.safe_load(read(path)) for path in WORKFLOWS}
        for name, workflow in parsed.items():
            with self.subTest(workflow=name):
                self.assertIsInstance(workflow, dict)
                self.assertEqual(workflow["permissions"], {"contents": "read"})

        jobs = parsed["build.yml"]["jobs"]
        self.assertEqual(
            list(jobs),
            ["build-matrix", "build", "group-artifacts", "cleanup-artifacts", "release-firmware"],
        )
        self.assertEqual(jobs["cleanup-artifacts"]["permissions"], {"actions": "write"})
        self.assertEqual(jobs["release-firmware"]["permissions"], {"contents": "write"})

        matrix_job = jobs["build-matrix"]
        self.assertEqual(matrix_job["container"], jobs["build"]["container"])
        self.assertEqual(
            matrix_job["outputs"],
            {
                "groups": "${{ steps.make-groups.outputs.groups }}",
                "release-groups": "${{ steps.make-groups.outputs.release-groups }}",
            },
        )
        steps = matrix_job["steps"]
        self.assertTrue(steps[0]["uses"].startswith("actions/checkout@"))
        self.assertEqual(
            [(step.get("id"), step.get("shell"), step.get("run")) for step in steps[1:]],
            [("make-groups", "bash", MATRIX_COMMAND)],
        )

        build_steps = jobs["build"]["steps"]
        verify = next(s for s in build_steps if s.get("name") == "Verify requested keymap exists")
        self.assertEqual(verify["env"], {"KM": BUILD_STEP_ENV["KM"]})
        build = next(s for s in build_steps if s.get("working-directory") == "zmk/app")
        self.assertEqual(build["env"], BUILD_STEP_ENV)

        draw_jobs = parsed["draw_keymaps.yml"]["jobs"]
        self.assertEqual(list(draw_jobs), ["draw_keymaps"])
        self.assertEqual(draw_jobs["draw_keymaps"]["permissions"], {"contents": "write"})


if __name__ == "__main__":
    unittest.main()
