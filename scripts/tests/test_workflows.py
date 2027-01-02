import importlib.util
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[2]
HAVE_YAML = importlib.util.find_spec("yaml") is not None

PINNED_ACTION = re.compile(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}")
PINNED_IMAGE = re.compile(r"[\w./-]+@sha256:[0-9a-f]{64}")
# A uses key in any spelling; the one accepted spelling is PINNED_USES_LINE.
USES_KEY = re.compile(r"""(?:^|[\s{,])(["']?)uses\1\s*:""")
PINNED_USES_LINE = re.compile(rf"^\s*-?\s*uses:\s*{PINNED_ACTION.pattern}\s+# v\d")
IMAGE_KEY = re.compile(r"^\s*(?:-\s+)?(container|image):\s*(\S*)")
RUN = re.compile(r"""^(\s*)((?:-\s+)?)(["']?)run\3\s*:(?:\s+(.*))?$""")
FLOW_RUN = re.compile(r"""[{,]\s*(["']?)run\1\s*:(.*)$""")
BLOCK_HEADER = re.compile(r"[|>][-+0-9]*(?:\s+#.*)?")
NO_VALUE = re.compile(r"(?:#.*)?")
# A permissions key, or write as the whole value of a key; text that only mentions them is fine.
GRANT = re.compile(
    r"""(?:^|[\s{,])(["']?)permissions\1\s*:|:\s*["']?write["']?\s*(?:[,}#]|$)"""
)
PIP_PACKAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*==[0-9][A-Za-z0-9.]*")
NPM_PACKAGE = re.compile(r"(@[\w.-]+/)?[\w.-]+@[0-9]+\.[0-9]+\.[0-9]+")
FLOATING = ("/latest/", "@latest", ":stable", ":latest")
MATRIX_COMMAND = 'python3 scripts/build_matrix.py --file "$BUILD_LIST" --format github'
# The build lists a run can build; the first is the one a manual run offers first.
BUILD_LISTS = ["build.yaml", "release-build.yaml"]
# All the matrix step's script knows about the run; the script holds no expression.
MATRIX_STEP_ENV = {
    "EVENT_NAME": "${{ github.event_name }}",
    "REF": "${{ github.ref }}",
    "CHOSEN_LIST": "${{ inputs.build_list }}",
}
TRIGGERS = [
    "push:",
    "branches:",
    "- main",
    "tags:",
    "- 'v*'",
    "workflow_dispatch:",
    "inputs:",
    "build_list:",
    "description: Build list to build (a run on a tag always builds release-build.yaml)",
    "type: choice",
    "default: build.yaml",
    "options:",
    "- build.yaml",
    "- release-build.yaml",
]
BUILD_STEP_ENV = {
    "KM": "${{ matrix.group.keymap }}",
    "NM": "${{ matrix.group.name }}",
    "BD": "${{ matrix.group.board }}",
    "SH": "${{ matrix.group.shield }}",
    "TARGET": "${{ matrix.group.target }}",
    "EXTRA_CONF_FILES": "${{ matrix.group.extra_conf_files }}",
    "EXTRA_DTC_OVERLAY_FILES": "${{ matrix.group.extra_dtc_overlay_files }}",
}
# The only jobs that may set their own permissions, and what they may ask for.
JOB_PERMISSIONS = {
    "build.yml": {
        "cleanup-artifacts": {"actions": "write"},
        "release-firmware": {"contents": "write"},
    },
    "draw_keymaps.yml": {"commit_drawings": {"contents": "write"}},
}
# The same grants as they are spelled: every line outside a script that holds a
# permissions key or a write value, for machines without a YAML parser.
GRANT_LINES = {
    "build.yml": [
        "permissions:",
        "permissions:",
        "actions: write",
        "permissions: { contents: write }",
    ],
    "draw_keymaps.yml": ["permissions:", "permissions:", "contents: write"],
}


def workflow_files(folder):
    return sorted(path for path in folder.iterdir() if path.suffix in (".yml", ".yaml"))


WORKFLOWS = workflow_files(ROOT / ".github/workflows")
BUILD = ROOT / ".github/workflows/build.yml"
DRAW = ROOT / ".github/workflows/draw_keymaps.yml"


def read(path):
    return path.read_text(encoding="utf-8")


def numbered(text):
    return list(enumerate(text.splitlines(), 1))


def is_comment(line):
    return line.lstrip().startswith("#")


def code_lines(text):
    return [(n, line) for n, line in numbered(text) if not is_comment(line)]


def indent_of(line):
    return len(line) - len(line.lstrip())


def quoted_scalar_end(lines, index, opening):
    """Index of the line on which the quoted value that starts with opening closes."""
    quote, text = opening[0], opening[1:]
    while True:
        text = re.sub(r"\\.", "", text) if quote == '"' else text.replace("''", "")
        if quote in text or index + 1 >= len(lines):
            return index
        index += 1
        text = lines[index]


def run_scripts(text):
    """The script of every run: key, however it is written, as lists of (line number, line).

    A script is what follows the key on its line, plus every later line that is
    indented deeper than the key (a block, plain or quoted value), plus the rest
    of a quoted value, which a parser lets continue at any indentation.
    """
    lines = text.splitlines()
    scripts = []
    index = 0
    while index < len(lines):
        line = lines[index]
        match = RUN.match(line)
        if not match:
            flow = None if is_comment(line) else FLOW_RUN.search(line)
            if flow:
                scripts.append([(index + 1, flow.group(2))])
            index += 1
            continue
        key_indent = len(match.group(1)) + len(match.group(2))
        rest = (match.group(4) or "").strip()
        end = index + 1
        while end < len(lines) and (not lines[end].strip() or indent_of(lines[end]) > key_indent):
            end += 1
        starts_block = BLOCK_HEADER.fullmatch(rest)
        script = [] if starts_block or NO_VALUE.fullmatch(rest) else [(index + 1, rest)]
        if not starts_block:
            # The value opens on the key's line or, with nothing there, on the next line with text.
            later = [
                n for n in range(index + 1, end) if lines[n].strip() and not is_comment(lines[n])
            ]
            if script:
                first, opening = index, rest
            elif later:
                first, opening = later[0], lines[later[0]].strip()
            else:
                first, opening = None, ""
            if opening[:1] in ("'", '"'):
                end = max(end, quoted_scalar_end(lines, first, opening) + 1)
        script += [(number + 1, lines[number]) for number in range(index + 1, end)]
        scripts.append(script)
        index = end
    return scripts


def run_script_lines(text):
    return [pair for script in run_scripts(text) for pair in script]


def lines_after_run_keys(text):
    """Numbers of the script lines that come after the line their run: key is on."""
    lines = text.splitlines()
    # run_scripts gives those lines whole, and the key's own line only from after the key.
    return {number for number, line in run_script_lines(text) if line == lines[number - 1]}


def uses_lines(text):
    """Lines with a uses key; shell text on the later lines of a run script is not one."""
    in_script = lines_after_run_keys(text)
    return [
        (n, line) for n, line in code_lines(text) if n not in in_script and USES_KEY.search(line)
    ]


def image_values(text):
    """The value written after each container: or image: key ('' when none is on the line)."""
    found = []
    for number, line in code_lines(text):
        match = IMAGE_KEY.match(line)
        # A container: key with nothing after it holds an image: key, which is read on its own.
        if match and (match.group(1) == "image" or match.group(2)):
            found.append((number, match.group(2)))
    return found


def grant_lines(text):
    """Every line outside a script that holds a permissions key or a write value."""
    in_script = {number for number, _ in run_script_lines(text)}
    return [
        line.strip()
        for number, line in code_lines(text)
        if number not in in_script and GRANT.search(line)
    ]


def steps_of(workflow):
    return [step for job in workflow["jobs"].values() for step in job.get("steps", [])]


def runs_with_expressions(workflow):
    return [step["run"] for step in steps_of(workflow) if "${{" in str(step.get("run", ""))]


def unpinned_actions(workflow):
    used = [job["uses"] for job in workflow["jobs"].values() if "uses" in job]
    used += [step["uses"] for step in steps_of(workflow) if "uses" in step]
    return [value for value in used if not PINNED_ACTION.fullmatch(str(value))]


def unpinned_images(workflow):
    images = []
    for job in workflow["jobs"].values():
        containers = [job["container"]] if "container" in job else []
        containers += (job.get("services") or {}).values()
        for container in containers:
            images.append(container.get("image") if isinstance(container, dict) else container)
    return [image for image in images if not PINNED_IMAGE.fullmatch(str(image))]


def job_permissions(workflow):
    jobs = workflow["jobs"].items()
    return {name: job["permissions"] for name, job in jobs if "permissions" in job}


def top_level_block(text, key):
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.rstrip() != f"{key}:":
            continue
        block = []
        for following in lines[index + 1:]:
            if following.strip() and not following[0].isspace():
                break
            if following.strip() and not is_comment(following):
                block.append(following.strip())
        return block
    return None


def first_line_with(text, needle):
    for number, line in numbered(text):
        if needle in line:
            return number
    return None


def load_yaml(text):
    import yaml

    return yaml.safe_load(text)


def sample_workflow(*steps):
    """A small workflow around the given steps, with expressions only where they are safe."""
    return (
        "name: Sample ${{ not.a.script }}\n"
        "jobs:\n"
        "  a:\n"
        "    steps:\n"
        + "".join(steps)
        + "      - name: after\n"
        "        with:\n"
        "          value: ${{ not.a.script }}\n"
    )


NAMED = "      - name: s\n        "
# One step per way of writing a run: value; EXPR stands for what the script holds.
RUN_FORMS = {
    "one line": "      - run: echo EXPR\n",
    "block": NAMED + "run: |\n          echo EXPR\n",
    "folded block with modifiers": NAMED + "run: >-\n          echo EXPR\n",
    "block header, trailing space": NAMED + "run: | \n          echo EXPR\n",
    "block header, comment": NAMED + "run: | # note\n          echo EXPR\n",
    "block header on the next line": NAMED + "run:\n          |\n          echo EXPR\n",
    "plain, on the next line": NAMED + "run:\n          echo EXPR\n",
    "plain, continued": NAMED + "run: echo one\n          EXPR\n",
    "double-quoted, continued": NAMED + 'run: "echo one\n          EXPR"\n',
    "double-quoted, continued at the left edge": NAMED + 'run: "echo \\"one\\"\nEXPR"\n',
    "single-quoted, continued at the left edge": NAMED + "run: 'echo ''one''\nEXPR'\n",
    "quoted, on the next line": NAMED + 'run:\n          "echo one\nEXPR"\n',
    "double-quoted key": NAMED + '"run": |\n          echo EXPR\n',
    "single-quoted key": NAMED + "'run': echo EXPR\n",
    "flow-style step": '      - { name: s, run: "echo EXPR" }\n',
}
# One step per way of naming an action that is not pinned to a commit with its version.
UNPINNED_USES = {
    "tag": "      - uses: actions/checkout@v5\n",
    "commit without a version comment": f"      - uses: actions/checkout@{'a' * 40}\n",
    "flow-style step": "      - { uses: actions/checkout@v5 }\n",
    "value on the next line": NAMED + "uses:\n          actions/checkout@v5\n",
    "quoted key": NAMED + '"uses": actions/checkout@v5\n',
}
PINNED_USES = f"      - uses: actions/checkout@{'a' * 40} # v5.1.0\n"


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

    def test_run_scripts_find_an_expression_however_run_is_written(self):
        for form, step in RUN_FORMS.items():
            with self.subTest(form=form):
                unsafe = sample_workflow(step.replace("EXPR", "${{ github.ref_name }}"))
                safe = sample_workflow(step.replace("EXPR", "$REF_NAME"))

                self.assertTrue([line for _, line in run_script_lines(unsafe) if "${{" in line])
                self.assertEqual([line for _, line in run_script_lines(safe) if "${{" in line], [])

    @unittest.skipUnless(HAVE_YAML, "PyYAML is not installed")
    def test_parsed_runs_find_an_expression_however_run_is_written(self):
        for form, step in RUN_FORMS.items():
            with self.subTest(form=form):
                unsafe = sample_workflow(step.replace("EXPR", "${{ github.ref_name }}"))
                safe = sample_workflow(step.replace("EXPR", "$REF_NAME"))

                self.assertEqual(len(runs_with_expressions(load_yaml(unsafe))), 1)
                self.assertEqual(runs_with_expressions(load_yaml(safe)), [])

    def test_uses_lines_find_an_action_however_uses_is_written(self):
        for form, step in UNPINNED_USES.items():
            with self.subTest(form=form):
                lines = [line for _, line in uses_lines(sample_workflow(step))]

                self.assertTrue([line for line in lines if not PINNED_USES_LINE.match(line)])

        lines = [line for _, line in uses_lines(sample_workflow(PINNED_USES))]
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0], PINNED_USES_LINE)

    def test_uses_lines_leave_out_the_later_lines_of_a_run_script(self):
        script = NAMED + 'run: |\n          echo "this job uses: rm"\n'
        same_line = "      - { run: echo one, uses: actions/checkout@v5 }\n"

        lines = [line for _, line in uses_lines(sample_workflow(script, PINNED_USES))]
        self.assertEqual(lines, [PINNED_USES.rstrip("\n")])
        # A step written on one line can hold both keys, so the key's own line is still read.
        lines = [line for _, line in uses_lines(sample_workflow(same_line))]
        self.assertEqual(lines, [same_line.rstrip("\n")])

    @unittest.skipUnless(HAVE_YAML, "PyYAML is not installed")
    def test_parsed_actions_must_be_pinned_however_uses_is_written(self):
        for form, step in UNPINNED_USES.items():
            if "comment" in form:
                continue  # a parser drops comments; the text check covers the version
            with self.subTest(form=form):
                self.assertEqual(
                    unpinned_actions(load_yaml(sample_workflow(step))), ["actions/checkout@v5"]
                )

        self.assertEqual(unpinned_actions(load_yaml(sample_workflow(PINNED_USES))), [])
        reusable = "jobs:\n  a:\n    uses: owner/repo/.github/workflows/build.yml@main\n"
        self.assertEqual(
            unpinned_actions(load_yaml(reusable)), ["owner/repo/.github/workflows/build.yml@main"]
        )

    def test_image_values_find_an_image_on_the_next_line(self):
        pinned = "zmkfirmware/zmk-build-arm@sha256:" + "a" * 64
        text = (
            "jobs:\n"
            "  a:\n"
            f"    container: {pinned}\n"
            "  b:\n"
            "    container:\n"
            "      image:\n"
            "        ubuntu:24.04\n"
        )

        values = [value for _, value in image_values(text)]
        self.assertEqual(values[0], pinned)
        self.assertEqual(len(values), 2)
        self.assertNotRegex(values[1], f"^{PINNED_IMAGE.pattern}$")

    @unittest.skipUnless(HAVE_YAML, "PyYAML is not installed")
    def test_parsed_images_must_be_pinned(self):
        pinned = "zmkfirmware/zmk-build-arm@sha256:" + "a" * 64
        text = (
            "jobs:\n"
            "  a:\n"
            f"    container: {pinned}\n"
            "  b:\n"
            "    container:\n"
            "      image:\n"
            "        ubuntu:24.04\n"
            "    services:\n"
            "      db: { image: 'postgres:17' }\n"
            "  c:\n"
            f"    container: {{ image: {pinned} }}\n"
        )

        self.assertEqual(unpinned_images(load_yaml(text)), ["ubuntu:24.04", "postgres:17"])

    @unittest.skipUnless(HAVE_YAML, "PyYAML is not installed")
    def test_job_permissions_lists_every_job_that_sets_them(self):
        text = (
            "permissions:\n"
            "  contents: read\n"
            "jobs:\n"
            "  a:\n"
            "    permissions: write-all\n"
            "  b:\n"
            "    runs-on: ubuntu-latest\n"
            "  c:\n"
            "    permissions: { contents: write }\n"
        )

        self.assertEqual(
            job_permissions(load_yaml(text)), {"a": "write-all", "c": {"contents": "write"}}
        )

    def test_grant_lines_list_permissions_keys_and_write_values_outside_scripts(self):
        text = (
            "permissions:\n"
            "  contents: read\n"
            "jobs:\n"
            "  a:\n"
            "    # permissions: write-all\n"
            '    "permissions":\n'
            "      packages: write\n"
            "    steps:\n"
            "      - run: |\n"
            "          echo 'contents: write'\n"
            "      - name: After\n"
        )

        self.assertEqual(grant_lines(text), ["permissions:", '"permissions":', "packages: write"])

    def test_grant_lines_leave_out_text_that_only_mentions_permissions_or_write(self):
        text = (
            "jobs:\n"
            "  a:\n"
            "    steps:\n"
            "      - name: Cleanup - Set permissions & Remove Symlink(s)\n"
            "        if: ${{ !contains(github.event.head_commit.message, 'permissions') }}\n"
            "        with:\n"
            '          commit_message: "docs: write keymap drawings"\n'
            "          body: Fixes the file permissions of the keymap images\n"
        )

        self.assertEqual(grant_lines(text), [])

    def test_grant_lines_keep_every_way_of_granting_write_access(self):
        for grant in (
            "    permissions: write-all",
            "      contents: write",
            "      { packages: write }",
            "      id-token: write",
        ):
            with self.subTest(grant=grant):
                text = f"jobs:\n  a:\n{grant}\n    steps:\n      - run: echo one\n"

                self.assertEqual(grant_lines(text), [grant.strip()])

    def test_workflow_files_include_both_extensions(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ("b.yml", "a.yaml", "notes.txt"):
                (Path(folder) / name).write_text("", encoding="utf-8")

            self.assertEqual([p.name for p in workflow_files(Path(folder))], ["a.yaml", "b.yml"])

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
            lines = uses_lines(read(path))
            self.assertTrue(lines, path.name)
            for number, line in lines:
                with self.subTest(workflow=path.name, line=number):
                    self.assertRegex(line, PINNED_USES_LINE)

    def test_containers_are_pinned_by_digest(self):
        images = {}
        for path in WORKFLOWS:
            for number, value in image_values(read(path)):
                images.setdefault(path.name, []).append(value)
                with self.subTest(workflow=path.name, line=number):
                    self.assertRegex(value, f"^{PINNED_IMAGE.pattern}$")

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

    def test_no_job_asks_for_every_permission(self):
        for path in WORKFLOWS:
            with self.subTest(workflow=path.name):
                self.assertNotIn("write-all", read(path))

    def test_write_access_is_granted_only_where_listed(self):
        for path in WORKFLOWS:
            with self.subTest(workflow=path.name):
                self.assertEqual(grant_lines(read(path)), GRANT_LINES.get(path.name, []))

    def test_the_job_that_commits_drawings_runs_no_scripts(self):
        drawing, committing = read(DRAW).split("\n  commit_drawings:\n")

        self.assertNotIn("contents: write", drawing)
        self.assertIn("persist-credentials: false", drawing)
        self.assertIn("contents: write", committing)
        self.assertEqual(run_scripts(committing), [])
        self.assertEqual(
            re.findall(r"uses: ([\w./-]+)@", committing),
            [
                "actions/checkout",
                "actions/download-artifact",
                "stefanzweifel/git-auto-commit-action",
            ],
        )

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
        scripts = [
            script
            for script in run_scripts(read(DRAW))
            if any("sha256sum -c" in line for _, line in script)
        ]

        self.assertEqual(len(scripts), 1)
        self.assertEqual(scripts[0][0][1].strip(), "set -euo pipefail")

    def test_build_matrix_comes_from_the_shared_script(self):
        text = read(BUILD)

        self.assertIn(MATRIX_COMMAND, text)
        self.assertNotIn("import yaml", text)
        self.assertNotIn("setup-python", text)
        self.assertNotIn("pip install", text)
        self.assertIn("${{ steps.make-groups.outputs.groups }}", text)
        self.assertIn("${{ steps.make-groups.outputs.release-groups }}", text)

    def test_a_manual_run_offers_both_build_lists_and_starts_on_the_owners(self):
        self.assertEqual(top_level_block(read(BUILD), "on"), TRIGGERS)
        for name in BUILD_LISTS:
            with self.subTest(name):
                self.assertTrue((ROOT / name).is_file())

    def matrix_step_script(self):
        (script,) = [
            script
            for script in run_scripts(read(BUILD))
            if any("scripts/build_matrix.py" in line for _, line in script)
        ]
        return textwrap.dedent("\n".join(line for _, line in script)).rstrip("\n") + "\n"

    def test_matrix_step_gets_the_run_through_env_only(self):
        text = read(BUILD)
        for name, value in MATRIX_STEP_ENV.items():
            with self.subTest(name):
                self.assertEqual(text.count(f"          {name}: {value}\n"), 1)
        script = self.matrix_step_script()
        self.assertEqual(script.splitlines()[0], "set -euo pipefail")
        self.assertEqual(script.splitlines()[-1], MATRIX_COMMAND)
        self.assertNotIn("${{", script)
        # The value typed for a manual run is compared, never printed or run.
        self.assertEqual(script.count("$CHOSEN_LIST"), 2)
        self.assertIn('case "$CHOSEN_LIST" in', script)
        self.assertIn('BUILD_LIST="$CHOSEN_LIST"', script)

    @unittest.skipUnless(shutil.which("bash"), "needs bash")
    def test_matrix_step_picks_the_build_list_for_the_run(self):
        main, tag = "refs/heads/main", "refs/tags/v1.2.3"
        cases = [
            ("a tag push", "push", tag, "", "release-build.yaml"),
            ("a push to main", "push", main, "", "build.yaml"),
            ("by hand, the owner's list", "workflow_dispatch", main, "build.yaml", "build.yaml"),
            (
                "by hand, the release list",
                "workflow_dispatch",
                main,
                "release-build.yaml",
                "release-build.yaml",
            ),
            (
                "by hand on another branch",
                "workflow_dispatch",
                "refs/heads/feature/x",
                "release-build.yaml",
                "release-build.yaml",
            ),
            # A run on a tag publishes a release, whatever started it.
            ("by hand on a tag", "workflow_dispatch", tag, "build.yaml", "release-build.yaml"),
            ("by hand, no list", "workflow_dispatch", main, "", None),
            ("by hand, another file", "workflow_dispatch", main, "config/west.yml", None),
            ("by hand, a path", "workflow_dispatch", main, "../build.yaml", None),
            ("by hand, two lists", "workflow_dispatch", main, " ".join(BUILD_LISTS), None),
            ("by hand, a pattern", "workflow_dispatch", main, "*", None),
            ("by hand, a command", "workflow_dispatch", main, "$(id)", None),
        ]
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            # In place of Python: write down the arguments the step would run it with.
            stub = folder / "bin/python3"
            stub.parent.mkdir()
            stub.write_text('#!/bin/sh\nprintf \'%s\\n\' "$@" > "$STUB_ARGUMENTS"\n')
            stub.chmod(0o755)
            step = folder / "step.sh"
            step.write_text(self.matrix_step_script(), encoding="utf-8")
            arguments = folder / "arguments"
            for name, event, ref, chosen, expected in cases:
                with self.subTest(name):
                    arguments.unlink(missing_ok=True)
                    done = subprocess.run(
                        ["bash", "--noprofile", "--norc", "-eo", "pipefail", str(step)],
                        env={
                            "PATH": f"{stub.parent}{os.pathsep}{os.environ['PATH']}",
                            "STUB_ARGUMENTS": str(arguments),
                            "EVENT_NAME": event,
                            "REF": ref,
                            "CHOSEN_LIST": chosen,
                        },
                        cwd=folder,
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )
                    if expected is None:
                        self.assertEqual(done.returncode, 1, done.stderr)
                        self.assertFalse(arguments.exists(), "the matrix script was run")
                        self.assertEqual(done.stdout, "")
                        self.assertNotIn(chosen or "\0", done.stderr)
                        self.assertEqual(done.stderr.count("\n"), 1)
                        continue
                    self.assertEqual((done.returncode, done.stderr), (0, ""))
                    self.assertEqual(done.stdout, f"Build list: {expected}\n")
                    self.assertEqual(
                        arguments.read_text().splitlines(),
                        ["scripts/build_matrix.py", "--file", expected, "--format", "github"],
                    )
                    self.assertIn(expected, BUILD_LISTS)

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
        parsed = {path.name: load_yaml(read(path)) for path in WORKFLOWS}
        for name, workflow in parsed.items():
            with self.subTest(workflow=name):
                self.assertIsInstance(workflow, dict)
                self.assertEqual(workflow["permissions"], {"contents": "read"})
                self.assertEqual(job_permissions(workflow), JOB_PERMISSIONS.get(name, {}))
                self.assertEqual(runs_with_expressions(workflow), [])
                self.assertEqual(unpinned_actions(workflow), [])
                self.assertEqual(unpinned_images(workflow), [])

        jobs = parsed["build.yml"]["jobs"]
        self.assertEqual(
            list(jobs),
            ["build-matrix", "build", "group-artifacts", "cleanup-artifacts", "release-firmware"],
        )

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
            [(step.get("id"), step.get("shell"), step.get("env")) for step in steps[1:]],
            [("make-groups", "bash", MATRIX_STEP_ENV)],
        )
        self.assertEqual(steps[1]["run"], self.matrix_step_script())
        # A YAML 1.1 parser reads the key "on" as true.
        triggers = parsed["build.yml"].get("on", parsed["build.yml"].get(True))
        self.assertEqual(list(triggers), ["push", "workflow_dispatch"])
        self.assertEqual(triggers["push"], {"branches": ["main"], "tags": ["v*"]})
        self.assertEqual(list(triggers["workflow_dispatch"]["inputs"]), ["build_list"])
        choice = triggers["workflow_dispatch"]["inputs"]["build_list"]
        self.assertEqual(
            (choice["type"], choice["default"], choice["options"]),
            ("choice", BUILD_LISTS[0], BUILD_LISTS),
        )

        build_steps = jobs["build"]["steps"]
        verify = next(s for s in build_steps if s.get("name") == "Verify requested keymap exists")
        self.assertEqual(verify["env"], {"KM": BUILD_STEP_ENV["KM"]})
        build = next(s for s in build_steps if s.get("working-directory") == "zmk/app")
        self.assertEqual(build["env"], BUILD_STEP_ENV)

        drawing = parsed["draw_keymaps.yml"]["jobs"]
        self.assertEqual(list(drawing), ["draw_keymaps", "commit_drawings"])
        self.assertEqual(drawing["commit_drawings"]["needs"], "draw_keymaps")
        self.assertEqual([s for s in drawing["commit_drawings"]["steps"] if "run" in s], [])
        checkout = drawing["draw_keymaps"]["steps"][0]
        self.assertEqual(checkout["with"], {"persist-credentials": False})


if __name__ == "__main__":
    unittest.main()
