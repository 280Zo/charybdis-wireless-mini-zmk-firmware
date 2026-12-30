from pathlib import Path
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "local-build/build_setup.sh"
COMPOSE = ROOT / "local-build/docker-compose.yml"

DOWNLOAD_WORDS = re.compile(r"\b(curl|wget|yq|jq)\b")
OUTPUT_CLEANUP = (
    "rm -rf /workspaces/zmk/firmwares/charybdis_* /workspaces/zmk/firmwares/settings_reset.*"
)


def read(path):
    return path.read_text(encoding="utf-8")


def code_lines(text):
    return [
        (number, line)
        for number, line in enumerate(text.splitlines(), 1)
        if not line.lstrip().startswith("#")
    ]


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
        removals = [
            line.strip()
            for _, line in code_lines(read(SCRIPT))
            if re.search(r"\brm\b", line) and "firmwares" in line
        ]

        self.assertEqual(removals, [OUTPUT_CLEANUP])

    def test_compose_passes_build_yaml(self):
        self.assertTrue(
            "BUILD_YAML: ${BUILD_YAML:-}" in read(COMPOSE),
            "docker-compose.yml does not pass BUILD_YAML to the container",
        )


if __name__ == "__main__":
    unittest.main()
