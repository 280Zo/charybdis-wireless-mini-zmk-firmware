import copy
from datetime import datetime
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import subprocess
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from theme_editor import operator_themes as themes
import test_operator_themes

SPEC = importlib.util.spec_from_file_location(
    "theme_tweak_public", Path(__file__).parents[1] / "theme-tweak.py"
)
ui = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = ui
SPEC.loader.exec_module(ui)


class InteractiveTests(unittest.TestCase):
    def test_launcher_runs_from_another_cwd_with_only_grouped_helpers(self):
        scripts = self.paths.firmware / "scripts"
        scripts.mkdir()
        shutil.copyfile(ui.__file__, scripts / "theme-tweak.py")
        package = scripts / "theme_editor"
        package.mkdir()
        for source in (Path(ui.__file__).parent / "theme_editor").glob("*.py"):
            shutil.copyfile(source, package / source.name)
        result = subprocess.run(
            [sys.executable, "-B", str(scripts / "theme-tweak.py"), "--help"],
            cwd=self.paths.output,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--output", result.stdout)

    def test_default_preview_output_is_scripts_theme_previews(self):
        expected = self.paths.firmware / "scripts/theme-previews"
        expected.mkdir(parents=True)
        configured = []

        def make_renderer(paths):
            configured.append(paths.output)
            return mock.Mock()

        with (
            mock.patch.object(
                ui, "__file__", str(self.paths.firmware / "scripts/theme-tweak.py")
            ),
            mock.patch.object(
                sys, "argv", ["theme-tweak.py", "--module", str(self.paths.module)]
            ),
            mock.patch.object(sys, "stdin", io.StringIO("q\n")),
            redirect_stdout(io.StringIO()),
            mock.patch.object(ui, "StaticRenderer", side_effect=make_renderer),
        ):
            self.assertEqual(ui.main(), 0)
        self.assertEqual(configured, [expected])
        self.assertFalse((self.paths.firmware / "local-build").exists())

    def test_preview_prints_runtime_absolute_path_and_encoded_file_link(self):
        output_dir = self.paths.output / "previews with spaces #"
        output_dir.mkdir()
        paths = ui.Paths(self.paths.firmware, self.paths.module, output_dir)
        created = []

        def render(palette, output):
            image = output.with_suffix(".png")
            image.write_bytes(b"test renderer output")
            created.append(image.resolve())
            return image, "Test renderer"

        console = io.StringIO()
        with redirect_stdout(console):
            ui.show_preview(self.fixture.builtins["ember"], paths, render)
        self.assertIn("Open image: " + str(created[0]), console.getvalue())
        self.assertIn(created[0].as_uri(), console.getvalue())
        self.assertIn("%20", console.getvalue())
        self.assertIn("%23", console.getvalue())

    def test_preview_images_and_cache_are_ignored_but_source_is_not(self):
        root = Path(__file__).resolve().parents[2]
        if not (root / ".git").exists():
            self.skipTest("requires repository Git ignore rules")
        names = [
            "scripts/theme-previews/example.png",
            "scripts/theme-previews/renderer-cache/CMakeCache.txt",
            "scripts/theme_editor/operator_theme_preview.py",
        ]
        result = subprocess.run(
            ["git", "check-ignore", "--no-index", "--stdin"],
            input="\n".join(names) + "\n",
            text=True,
            capture_output=True,
            cwd=root,
        )
        self.assertEqual(result.stdout.splitlines(), names[:2])

    def test_cli_quits_without_starting_network_or_worker(self):
        with (
            mock.patch.object(
                ui, "__file__", str(self.paths.firmware / "scripts/theme-tweak.py")
            ),
            mock.patch.object(
                sys,
                "argv",
                [
                    "theme-tweak.py",
                    "--module",
                    str(self.paths.module),
                    "--output",
                    str(self.paths.output),
                ],
            ),
            mock.patch.object(sys, "stdin", io.StringIO("q\n")),
            redirect_stdout(io.StringIO()),
            mock.patch("socket.socket", side_effect=AssertionError("no server")),
            mock.patch(
                "threading.Thread.start", side_effect=AssertionError("no worker")
            ),
        ):
            self.assertEqual(ui.main(), 0)

    def setUp(self):
        self.fixture = test_operator_themes.LibraryTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.paths = ui.Paths(root, self.fixture.module, root)
        self.builds = []

    def run_ui(self, answers):
        answers = iter(answers)
        output = io.StringIO()
        with redirect_stdout(output):
            result = ui.interactive(
                self.paths,
                lambda _: next(answers),
                lambda paths: self.builds.append(paths) or 0,
            )
        return result, output.getvalue()

    def test_create_two_default_clones_and_restart(self):
        self.run_ui(
            [
                "7",
                "Copper",
                "1",
                "22",
                "#123456",
                "q",
                "4",
                "1",
                "6",
                "8",
                "Ocean",
                "4",
                "1",
                "6",
                "q",
            ]
        )
        data = themes.load_library(self.paths.library)
        self.assertEqual([p["name"] for p in data["custom"]], ["Copper", "Ocean"])
        self.assertEqual(data["custom"][0]["colors"]["wpm_text"], "#123456")
        self.assertEqual(data["custom"][1]["colors"]["wpm_text"], "#c2526a")
        _, output = self.run_ui(["q"])
        self.assertIn("Copper", output)
        self.assertIn("Ocean", output)
        self.assertFalse(self.paths.registry.exists())
        self.assertEqual(self.builds, [])

    def test_cancel_new_theme_after_preview_writes_no_library(self):
        self.run_ui(["7", "Ocean", "4", "2", "q", "2", "q"])
        self.assertFalse(self.paths.library.exists())
        self.assertFalse(self.paths.registry.exists())
        self.assertTrue(list(self.paths.output.glob("*.svg")))

    def test_existing_theme_edit_preserves_boxes_and_source(self):
        source = (self.paths.module / themes.PALETTE_REL).read_bytes()
        self.run_ui(["2", "1", "22", "abcdef", "q", "4", "1", "6", "q"])
        data = themes.load_library(self.paths.library)
        self.assertEqual(data["overrides"]["ember"]["wpm_text"], "#abcdef")
        self.assertEqual((self.paths.module / themes.PALETTE_REL).read_bytes(), source)
        self.assertIn('rx="4"', next(self.paths.output.glob("*.svg")).read_text())

    def test_final_checklist_shows_all_and_select_all(self):
        rc, output = self.run_ui(["1", "5", "1", "7", "9", "1"])
        self.assertEqual(rc, 0)
        for name in themes.BUILTIN_NAMES:
            self.assertIn("[x] " + name, output)
        self.assertIn("[ ] Default", output)
        self.assertEqual(len(self.builds), 1)
        header = self.paths.registry.read_text()
        for name in themes.BUILTIN_NAMES:
            self.assertIn(json.dumps(name), header)

    def test_custom_only_subset_keeps_other_saved_themes(self):
        data = themes.empty_library()
        data["custom"] = [
            themes.clone_default(self.fixture.builtins["default"], name)
            for name in ("Ocean", "Copper")
        ]
        self.paths.library.parent.mkdir(parents=True)
        self.paths.library.write_text(json.dumps(data))
        self.run_ui(["1", "5", "10", "7", "11", "1"])
        saved = themes.load_library(self.paths.library)
        self.assertEqual(len(saved["custom"]), 2)
        self.assertEqual(saved["selected"], [data["custom"][0]["id"]])
        self.assertNotIn('"Copper"', self.paths.registry.read_text())
        self.assertIn('"Ocean"', self.paths.registry.read_text())

    def test_cancel_selection_and_empty_selection_never_build(self):
        self.run_ui(["1", "5", "8", "9", "q", "6", "q"])
        self.assertEqual(self.builds, [])
        self.assertFalse(self.paths.registry.exists())
        self.run_ui(["1", "5", "9", "2", "6", "q"])
        self.assertEqual(self.builds, [])

    def test_stale_source_does_not_overwrite_user_work(self):
        self.paths.library.parent.mkdir(parents=True)
        self.paths.library.write_text(json.dumps(themes.empty_library()))
        old = self.paths.library.read_bytes()
        self.paths.library.write_text("user changed it")
        with self.assertRaises(RuntimeError):
            ui.save_files(
                {self.paths.library: b"ours"},
                {self.paths.library: old},
                self.paths.output,
            )
        self.assertEqual(self.paths.library.read_text(), "user changed it")

    def test_failed_second_write_rolls_back_both_inputs(self):
        self.paths.library.parent.mkdir(parents=True)
        self.paths.library.write_bytes(b"old json")
        self.paths.registry.write_bytes(b"old header")
        real = ui.atomic_write

        def fail_once(path, data):
            if path == self.paths.registry and data == b"new header":
                raise OSError("disk error")
            return real(path, data)

        with mock.patch.object(ui, "atomic_write", side_effect=fail_once):
            with self.assertRaises(OSError):
                ui.save_files(
                    {
                        self.paths.library: b"new json",
                        self.paths.registry: b"new header",
                    },
                    {
                        self.paths.library: b"old json",
                        self.paths.registry: b"old header",
                    },
                    self.paths.output,
                )
        self.assertEqual(self.paths.library.read_bytes(), b"old json")
        self.assertEqual(self.paths.registry.read_bytes(), b"old header")

    def test_interruption_after_replace_restores_old_input(self):
        self.paths.library.parent.mkdir(parents=True)
        self.paths.library.write_bytes(b"old")
        real = ui.atomic_write

        def interrupt(path, content):
            real(path, content)
            if content == b"new":
                raise KeyboardInterrupt()

        with mock.patch.object(ui, "atomic_write", side_effect=interrupt):
            with self.assertRaises(KeyboardInterrupt):
                ui.save_files(
                    {self.paths.library: b"new"},
                    {self.paths.library: b"old"},
                    self.paths.output,
                )
        self.assertEqual(self.paths.library.read_bytes(), b"old")

    def test_changing_fills_recomputes_readable_text_and_keeps_metadata(self):
        palette = copy.deepcopy(self.fixture.builtins["ember"])
        palette["colors"]["layer_text"] = "#ffffff"
        palette["colors"]["slot_active_text"] = "#000000"
        ui.edit_color(palette, ("slot_active_bg",), "#111111")
        self.assertEqual(palette["colors"]["slot_active_text"], "#ffffff")
        self.assertEqual(palette["label_box_radius"], 4)

    def test_session_lock_covers_same_library_with_different_output_directory(self):
        other = ui.Paths(
            self.paths.firmware, self.paths.module, self.paths.output / "other"
        )
        with ui.session_lock(self.paths):
            with self.assertRaises(RuntimeError):
                with ui.session_lock(other):
                    self.fail("same library was opened by another editor")

    def test_external_edit_immediately_after_save_is_not_adopted_as_baseline(self):
        real = ui.save_files
        external_bytes = None

        def save_then_external_edit(contents, originals, output):
            nonlocal external_bytes
            real(contents, originals, output)
            if external_bytes is None:
                external = themes.load_library(self.paths.library)
                external["overrides"]["github"] = {"wpm_text": "#fedcba"}
                external_bytes = json.dumps(external).encode()
                self.paths.library.write_bytes(external_bytes)

        with mock.patch.object(ui, "save_files", side_effect=save_then_external_edit):
            with self.assertRaises(RuntimeError):
                self.run_ui(
                    [
                        "1",
                        "1",
                        "22",
                        "123456",
                        "q",
                        "4",
                        "1",
                        "6",
                        "2",
                        "1",
                        "22",
                        "abcdef",
                        "q",
                        "4",
                        "1",
                        "6",
                        "q",
                    ]
                )
        self.assertEqual(self.paths.library.read_bytes(), external_bytes)


MODULE_CMAKE = (
    "prospector-zmk-module/boards/shields/prospector_adapter/CMakeLists.txt"
)
DATED = "before-theme-build-20261225-101500"
QUESTION = (
    "Build firmware now with the local Docker build? Existing firmware under "
    "firmwares/ is kept in a dated folder. [y/N]: "
)


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "repo"
        self.paths = ui.Paths(
            self.root, self.root / "prospector-zmk-module", self.root / "previews"
        )
        self.cmake = self.root / MODULE_CMAKE
        self.cmake.parent.mkdir(parents=True)
        self.cmake.write_text(
            'set(operator_registry "${ZMK_CONFIG}/dongle_prospector_operator_themes/'
            'operator_themes.generated.h")\n'
        )
        self.firmwares = self.root / "firmwares"
        self.calls = []
        self.questions = []

    def add_firmware(self):
        for name, content in (
            ("charybdis_bt/charybdis/charybdis_left.uf2", b"left"),
            ("charybdis_dongle/charybdis/charybdis_dongle.uf2", b"dongle"),
            ("settings_reset.uf2", b"reset"),
        ):
            path = self.firmwares / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)

    def tree(self):
        found = []
        for folder, folders, files in os.walk(self.temp.name):
            found += [os.path.join(folder, name) for name in folders + files]
        return sorted(found)

    def build(self, answer="y", code=0, which=None, run=None):
        def fake_run(args, **kwargs):
            self.calls.append((args, kwargs))
            return subprocess.CompletedProcess(args, code)

        def ask(question):
            self.questions.append(question)
            if isinstance(answer, BaseException):
                raise answer
            return answer

        # Kept on the test so it can be read after run_build raises.
        self.console = io.StringIO()
        with redirect_stdout(self.console):
            result = ui.run_build(
                self.paths,
                run=run or fake_run,
                which=which or (lambda name: "/usr/bin/" + name),
                ask=ask,
                now=lambda: datetime(2026, 12, 25, 10, 15, 0),
            )
        return result, self.console.getvalue()

    def test_build_without_docker_explains_and_returns_2(self):
        self.add_firmware()
        before = self.tree()
        looked_for = []
        result, output = self.build(which=lambda name: looked_for.append(name))
        self.assertEqual(result, 2)
        self.assertEqual(
            output,
            "Docker was not found. Build with the steps in local-build/README.md.\n",
        )
        self.assertEqual(looked_for, ["docker"])
        self.assertEqual((self.questions, self.calls), ([], []))
        self.assertEqual(self.tree(), before)

    def test_build_with_an_old_module_checkout_returns_2(self):
        def missing():
            pass

        def without_generated_themes():
            self.cmake.write_text("zephyr_library()\n")

        def not_text():
            self.cmake.write_bytes(b"\xff\xfe\x00 binary")

        def a_folder():
            self.cmake.mkdir()

        def unreadable():
            self.cmake.write_text("operator_themes.generated.h\n")
            self.cmake.chmod(0)

        self.add_firmware()
        cases = [missing, without_generated_themes, not_text, a_folder]
        if os.geteuid() != 0:
            cases.append(unreadable)
        for case in cases:
            with self.subTest(case.__name__):
                if self.cmake.is_dir():
                    self.cmake.rmdir()
                else:
                    self.cmake.unlink(missing_ok=True)
                case()
                before = self.tree()
                result, output = self.build()
                self.assertEqual(result, 2)
                self.assertEqual(
                    output,
                    "The module checkout in prospector-zmk-module/ does not load "
                    "generated themes. Run a normal local build once to update it.\n",
                )
                self.assertEqual((self.questions, self.calls), ([], []))
                self.assertEqual(self.tree(), before)

    def test_build_declined_starts_nothing(self):
        self.add_firmware()
        before = self.tree()
        for answer in ("", "n", "no", "N", "yy", "yes please"):
            with self.subTest(answer):
                result, output = self.build(answer=answer)
                self.assertEqual(result, 0)
                self.assertEqual(output, "No build was started.\n")
                self.assertEqual(self.questions[-1], QUESTION)
                self.assertEqual(self.calls, [])
                self.assertEqual(self.tree(), before)

    def test_build_question_cut_short_starts_nothing(self):
        self.add_firmware()
        before = self.tree()
        for stop in (EOFError(), KeyboardInterrupt()):
            with self.subTest(type(stop).__name__):
                with self.assertRaises(type(stop)):
                    self.build(answer=stop)
                self.assertEqual(self.questions[-1], QUESTION)
                self.assertEqual(self.console.getvalue(), "")
                self.assertEqual(self.calls, [])
                self.assertEqual(self.tree(), before)

    def test_build_starts_after_y_or_yes(self):
        for answer in ("y", "yes", " Y ", "YES"):
            with self.subTest(answer):
                self.calls.clear()
                self.assertEqual(self.build(answer=answer)[0], 0)
                self.assertEqual(len(self.calls), 1)

    def test_build_moves_existing_firmware_aside_first(self):
        self.add_firmware()
        # The local build clears these by name, whatever kind of entry they are.
        also_moved = {
            "charybdis_notes.txt": b"a file",
            "settings_reset.d/settings_reset.uf2": b"in a folder",
        }
        kept = {
            "update-test/charybdis_left.uf2": b"update",
            "known-good-2026-10-25/charybdis_bt/charybdis_left.uf2": b"good",
            "before-theme-build-20261101-090000/settings_reset.uf2": b"earlier",
            "notes.txt": b"notes",
            "charybdis-notes": b"hyphen, not underscore",
            "settings_reset_old.uf2": b"underscore, not dot",
        }
        for name, content in {**also_moved, **kept}.items():
            path = self.firmwares / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        seen = []

        def run(args, **kwargs):
            seen.append(sorted(os.listdir(self.firmwares)))
            return subprocess.CompletedProcess(args, 0)

        result, output = self.build(run=run)
        self.assertEqual(result, 0)
        self.assertEqual(
            seen,
            [
                [
                    "before-theme-build-20261101-090000",
                    DATED,
                    "charybdis-notes",
                    "known-good-2026-10-25",
                    "notes.txt",
                    "settings_reset_old.uf2",
                    "update-test",
                ]
            ],
        )
        moved = self.firmwares / DATED
        self.assertEqual(
            (moved / "charybdis_bt/charybdis/charybdis_left.uf2").read_bytes(), b"left"
        )
        self.assertEqual(
            (moved / "charybdis_dongle/charybdis/charybdis_dongle.uf2").read_bytes(),
            b"dongle",
        )
        self.assertEqual((moved / "settings_reset.uf2").read_bytes(), b"reset")
        self.assertEqual(
            sorted(os.listdir(moved)),
            [
                "charybdis_bt",
                "charybdis_dongle",
                "charybdis_notes.txt",
                "settings_reset.d",
                "settings_reset.uf2",
            ],
        )
        for name, content in also_moved.items():
            self.assertEqual((moved / name).read_bytes(), content)
        for name, content in kept.items():
            self.assertEqual((self.firmwares / name).read_bytes(), content)
        self.assertIn("firmwares/" + DATED, output)

    def test_build_with_no_firmware_makes_no_dated_folder(self):
        result, output = self.build(code=3)
        self.assertEqual(result, 3)
        self.assertEqual(len(self.calls), 1)
        self.assertFalse(self.firmwares.exists())
        (self.firmwares / "update-test").mkdir(parents=True)
        result, output = self.build()
        self.assertEqual(result, 0)
        self.assertEqual(os.listdir(self.firmwares), ["update-test"])
        self.assertNotIn("before-theme-build", output)

    def test_build_stops_when_the_dated_folder_already_exists(self):
        self.add_firmware()
        (self.firmwares / DATED).mkdir()
        (self.firmwares / DATED / "settings_reset.uf2").write_bytes(b"earlier")
        before = self.tree()
        result, output = self.build()
        self.assertEqual(result, 2)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.tree(), before)
        self.assertEqual(
            (self.firmwares / DATED / "settings_reset.uf2").read_bytes(), b"earlier"
        )
        self.assertIn("firmwares/" + DATED + " already exists", output)
        self.assertEqual(output.splitlines()[-1], "No build was started.")

    def test_build_moves_links_without_following_them(self):
        outside = Path(self.temp.name) / "outside"
        (outside / "charybdis").mkdir(parents=True)
        (outside / "charybdis/charybdis_left.uf2").write_bytes(b"outside")
        self.firmwares.mkdir()
        (self.firmwares / "charybdis_link").symlink_to(outside)
        (self.firmwares / "settings_reset.uf2").symlink_to(
            outside / "charybdis/charybdis_left.uf2"
        )
        result, _ = self.build()
        self.assertEqual(result, 0)
        self.assertEqual(os.listdir(outside), ["charybdis"])
        self.assertEqual(
            (outside / "charybdis/charybdis_left.uf2").read_bytes(), b"outside"
        )
        self.assertEqual(os.listdir(self.firmwares), [DATED])
        for name in ("charybdis_link", "settings_reset.uf2"):
            self.assertTrue((self.firmwares / DATED / name).is_symlink())

    def test_build_stops_when_firmwares_is_a_link(self):
        outside = Path(self.temp.name) / "outside"
        (outside / "charybdis_bt").mkdir(parents=True)
        self.firmwares.symlink_to(outside)
        result, output = self.build()
        self.assertEqual(result, 2)
        self.assertEqual(self.calls, [])
        self.assertEqual(os.listdir(outside), ["charybdis_bt"])
        self.assertEqual(output.splitlines()[-1], "No build was started.")

    def test_build_stops_when_moving_fails(self):
        self.add_firmware()
        with mock.patch.object(
            Path, "rename", side_effect=PermissionError(13, "Permission denied")
        ):
            result, output = self.build()
        self.assertEqual(result, 2)
        self.assertEqual(self.calls, [])
        self.assertTrue((self.firmwares / "charybdis_bt").is_dir())
        self.assertIn("Permission denied", output)
        self.assertIn("firmwares/" + DATED, output)
        self.assertNotIn(self.temp.name, output)
        self.assertEqual(output.splitlines()[-1], "No build was started.")

    def test_build_stops_when_moving_fails_part_way(self):
        self.add_firmware()
        real = Path.rename
        moved = []

        def rename_once(source, target):
            if moved:
                raise PermissionError(13, "Permission denied")
            moved.append(source.name)
            return real(source, target)

        with mock.patch.object(Path, "rename", autospec=True, side_effect=rename_once):
            result, output = self.build()
        self.assertEqual(result, 2)
        self.assertEqual(self.calls, [])
        self.assertEqual(moved, ["charybdis_bt"])
        self.assertEqual(os.listdir(self.firmwares / DATED), ["charybdis_bt"])
        self.assertEqual(
            sorted(os.listdir(self.firmwares)),
            [DATED, "charybdis_dongle", "settings_reset.uf2"],
        )
        self.assertEqual(
            output.splitlines(),
            [
                "Existing firmware could not all be moved to firmwares/"
                + DATED
                + " (Permission denied). Anything already moved is in that folder.",
                "No build was started.",
            ],
        )

    def test_build_stops_when_the_dated_folder_cannot_be_made(self):
        self.add_firmware()
        before = self.tree()
        with mock.patch.object(
            Path, "mkdir", side_effect=PermissionError(13, "Permission denied")
        ):
            result, output = self.build()
        self.assertEqual(result, 2)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.tree(), before)
        self.assertEqual(
            output.splitlines(),
            [
                "Existing firmware could not be moved to firmwares/"
                + DATED
                + " (Permission denied). Nothing was moved.",
                "No build was started.",
            ],
        )

    def test_build_cut_short_says_where_the_firmware_went(self):
        for stop in (KeyboardInterrupt(), SystemExit(1), ValueError("unexpected")):
            with self.subTest(type(stop).__name__):
                shutil.rmtree(self.firmwares, ignore_errors=True)
                self.add_firmware()

                def run(args, **kwargs):
                    raise stop

                with self.assertRaises(type(stop)):
                    self.build(run=run)
                self.assertEqual(
                    self.console.getvalue().splitlines()[-1],
                    "The build did not finish; the previous firmware is in firmwares/"
                    + DATED
                    + ".",
                )
                self.assertTrue((self.firmwares / DATED / "charybdis_bt").is_dir())

    def test_build_cut_short_with_nothing_moved_adds_nothing(self):
        for stop in (KeyboardInterrupt(), ValueError("unexpected")):
            with self.subTest(type(stop).__name__):

                def run(args, **kwargs):
                    raise stop

                with self.assertRaises(type(stop)):
                    self.build(run=run)
                self.assertEqual(self.console.getvalue(), "")
                self.assertFalse(self.firmwares.exists())

    def test_build_runs_compose_offline_without_a_shell(self):
        self.add_firmware()
        environment = {"SKIP_WEST_UPDATE": "false", "THEME_BUILD_TEST": "kept"}
        with mock.patch.dict(os.environ, environment):
            self.build()
            self.assertEqual(os.environ["SKIP_WEST_UPDATE"], "false")
        self.assertEqual(len(self.calls), 1)
        args, options = self.calls[0]
        self.assertEqual(
            args,
            [
                "docker",
                "compose",
                "-f",
                str(self.root / "local-build/docker-compose.yml"),
                "run",
                "--rm",
                "--pull",
                "never",
                "builder",
            ],
        )
        self.assertEqual(options["cwd"], self.root)
        self.assertEqual(options["env"]["SKIP_WEST_UPDATE"], "true")
        self.assertEqual(options["env"]["THEME_BUILD_TEST"], "kept")
        self.assertIn("PATH", options["env"])
        self.assertIsNot(options["env"], os.environ)
        self.assertFalse(options.get("shell", False))
        for redirected in ("stdin", "stdout", "stderr", "capture_output"):
            self.assertNotIn(redirected, options)

    def test_build_returns_the_builder_exit_code(self):
        self.add_firmware()
        result, output = self.build(code=0)
        self.assertEqual(result, 0)
        self.assertEqual(output.splitlines()[-1], "Firmware is in firmwares/.")
        # Nothing is left to move now, as after a build that produced nothing.
        result, output = self.build(code=3)
        self.assertEqual(result, 3)
        self.assertEqual(output, "The build failed.\n")
        (self.firmwares / DATED).rename(self.firmwares / "earlier")
        self.add_firmware()
        result, output = self.build(code=3)
        self.assertEqual(result, 3)
        self.assertEqual(
            output.splitlines()[-1],
            "The build failed; the previous firmware is in firmwares/" + DATED + ".",
        )

    def test_build_reports_docker_that_cannot_start(self):
        def run(args, **kwargs):
            raise FileNotFoundError(2, "No such file or directory")

        result, output = self.build(run=run)
        self.assertEqual(result, 2)
        self.assertEqual(
            output, "Docker could not be started.\nNo build was started.\n"
        )
        self.add_firmware()
        result, output = self.build(run=run)
        self.assertEqual(result, 2)
        self.assertEqual(
            output.splitlines()[-2:],
            [
                "Docker could not be started.",
                "No build was started; the previous firmware is in firmwares/"
                + DATED
                + ".",
            ],
        )
        self.assertNotIn("failed", output)

    def test_the_editor_starts_the_build_that_other_tools_share(self):
        from theme_editor import local_build

        with mock.patch.object(local_build, "run_build", return_value=7) as shared:
            self.assertEqual(ui.run_build(self.paths, ask=input), 7)
        shared.assert_called_once_with(self.root, ask=input)
        for name in ("set_aside_firmware", "module_loads_generated_themes"):
            self.assertFalse(hasattr(ui, name), name + " is kept in one place")


if __name__ == "__main__":
    unittest.main()
