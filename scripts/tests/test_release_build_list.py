from contextlib import redirect_stderr, redirect_stdout
import fnmatch
import importlib.util
import io
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_matrix
from build_options import model, render

ROOT = Path(__file__).resolve().parents[2]
HAVE_YAML = importlib.util.find_spec("yaml") is not None
SPEC = importlib.util.spec_from_file_location(
    "configure_build_for_release", ROOT / "scripts/configure-build.py"
)
ui = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = ui
SPEC.loader.exec_module(ui)

OPTIONS = ROOT / "release-options.json"
BUILD_LIST = ROOT / "release-build.yaml"
WORKFLOW = ROOT / ".github/workflows/build.yml"
FILES = ["--options", str(OPTIONS), "--build-yaml", str(BUILD_LIST)]
COMMAND = (
    "python3 scripts/configure-build.py --options release-options.json"
    " --build-yaml release-build.yaml"
)
KEYMAPS = [
    "qwerty",
    "colemak_dh",
    "rsthd",
    "hands_down",
    "graphite",
    "gallium_colstag",
    "canary_ortho",
    "sturdy",
]
NANO, XIAO = "nice_nano//zmk", "xiao_ble//zmk"
ADAPTER = "charybdis_dongle prospector_adapter"
# Each set a release publishes: its name and its builds as (shield, board).
SETS = {
    "bt": [("charybdis_left_bt", NANO), ("charybdis_right_bt", NANO)],
    "dongle_standard_nano": [
        ("charybdis_left_dongle", NANO),
        ("charybdis_right_dongle", NANO),
        ("charybdis_dongle", NANO),
    ],
    **{
        name: [
            ("charybdis_left_dongle", NANO),
            ("charybdis_right_dongle", NANO),
            (ADAPTER, board),
        ]
        for name, board in (
            ("dongle_prospector_nano_no_sensor", NANO),
            ("dongle_prospector_nano_sensor", NANO),
            ("dongle_prospector_xiao_no_sensor", XIAO),
            ("dongle_prospector_xiao_sensor", XIAO),
        )
    },
}
SCREEN_CONFS = [
    "dongle_prospector/dongle_prospector_common.conf",
    "dongle_prospector_layouts/dongle_prospector_layout_operator.conf",
    "dongle_prospector_operator_themes/dongle_prospector_operator_theme_synthwave.conf",
    "dongle_prospector_features/dongle_prospector_feature_diagnostics.conf",
    "dongle_prospector_features/dongle_prospector_feature_keyboard_knight.conf",
    "dongle_prospector_features/dongle_prospector_feature_hidden_extra.conf",
]
# What the dongle of each light sensor choice gets on top: (conf, overlays).
# Where the sensor's wires go is the module's own matter, so a sensor needs no overlay.
SENSOR_FILES = {
    "no_sensor": (
        "dongle_prospector/dongle_prospector_no_sensor.conf",
        "dongle_prospector/dongle_prospector_no_sensor.overlay",
    ),
    "sensor": ("dongle_prospector/dongle_prospector_sensor.conf", ""),
}
# The files a build is made from: the two options files and their build lists.
BUILD_FILES = ("build-options.json", "build.yaml", "release-options.json", "release-build.yaml")


def prospector(board, sensor):
    return {
        "kind": "prospector",
        "keymaps": list(KEYMAPS),
        "dongle_board": board,
        "sensor": sensor,
        "layout": "operator",
        "theme": "synthwave",
        "texture": None,
        "features": ["diagnostics", "keyboard_knight", "hidden_extra"],
    }


RELEASE_OPTIONS = {
    "version": 1,
    "settings_reset": True,
    "setups": [
        {"kind": "bt", "keymaps": list(KEYMAPS)},
        {"kind": "dongle", "keymaps": list(KEYMAPS)},
        prospector("nice_nano", "none"),
        prospector("nice_nano", "apds9960"),
        prospector("xiao_ble", "none"),
        prospector("xiao_ble", "apds9960"),
    ],
}


def run_main(*args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = ui.main([*args, *FILES])
    return code, out.getvalue(), err.getvalue()


def release_matrix():
    """The builds of a release, worked out from the options without a YAML parser."""
    options = model.load(OPTIONS, model.available_keymaps(ROOT))
    return build_matrix.expand({"include": render.build_entries(options)})


def artifact(group):
    """The name the build job uploads one build under."""
    keymap = f"-{group['keymap']}" if group["keymap"] else ""
    return f"charybdis-{group['name']}-{group['shield']}{keymap}"


def output_file(group):
    """The firmware file one build leaves in its set's folder."""
    keymap = f"-{group['keymap']}" if group["keymap"] else ""
    return f"{group['name']}/{group['shield']}{keymap}.{group['format']}"


class ReleaseFilesTests(unittest.TestCase):
    def test_release_options_are_the_agreed_sets(self):
        text = OPTIONS.read_text(encoding="utf-8")
        self.assertEqual(json.loads(text), RELEASE_OPTIONS)
        self.assertEqual(text, model.options_text(RELEASE_OPTIONS))

    def test_release_build_list_matches_its_options(self):
        before = [(path.read_bytes(), path.stat().st_mtime_ns) for path in (OPTIONS, BUILD_LIST)]
        self.assertEqual(
            run_main("--check"), (0, "release-build.yaml matches release-options.json\n", "")
        )
        self.assertEqual(
            [(path.read_bytes(), path.stat().st_mtime_ns) for path in (OPTIONS, BUILD_LIST)],
            before,
        )

    def test_header_names_the_release_files_and_the_command_for_them(self):
        self.assertEqual(
            BUILD_LIST.read_text(encoding="utf-8").splitlines()[:5],
            [
                "# Generated by scripts/configure-build.py from release-options.json.",
                f"# To change what gets built, run:  {COMMAND}",
                "# Hand edits to this file still build, but the next configure-build run",
                "# overwrites them. See README.md for the options.",
                "",
            ],
        )

    def test_show_lists_the_six_sets_and_the_settings_reset(self):
        code, out, err = run_main("--show")
        self.assertEqual((code, err), (0, ""))
        dongle = "Prospector dongle ({}): operator, theme synthwave, features diagnostics,"
        tail = " keyboard_knight, hidden_extra: " + ", ".join(KEYMAPS)
        self.assertEqual(
            out.splitlines(),
            [
                "Bluetooth split: " + ", ".join(KEYMAPS),
                "Dongle: " + ", ".join(KEYMAPS),
                dongle.format("nice_nano, no sensor") + tail,
                dongle.format("nice_nano, sensor") + tail,
                dongle.format("xiao_ble, no sensor") + tail,
                dongle.format("xiao_ble, sensor") + tail,
                "Settings reset firmware: on",
            ],
        )


class ReleaseMatrixTests(unittest.TestCase):
    def setUp(self):
        self.groups = release_matrix()

    def test_release_has_exactly_138_builds(self):
        counts = {}
        for group in self.groups:
            counts[group["name"]] = counts.get(group["name"], 0) + 1
        self.assertEqual(
            counts,
            {
                "settings_reset": 1,
                "settings_reset_xiao": 1,
                "bt": 16,
                "dongle_standard_nano": 24,
                "dongle_prospector_nano_no_sensor": 24,
                "dongle_prospector_nano_sensor": 24,
                "dongle_prospector_xiao_no_sensor": 24,
                "dongle_prospector_xiao_sensor": 24,
            },
        )
        self.assertEqual(len(self.groups), 138)
        self.assertEqual(sum(n for name, n in counts.items() if "prospector" in name), 96)

    def test_no_two_builds_share_an_artifact_or_an_output_file(self):
        for name in (artifact, output_file):
            with self.subTest(name.__name__):
                names = [name(group) for group in self.groups]
                # Compared without case: a release is unpacked on every kind of disk.
                self.assertEqual(len({n.lower() for n in names}), 138, sorted(names))

    def test_each_set_keeps_its_name_boards_shields_and_keymaps(self):
        expected = [
            ("settings_reset", NANO, "settings_reset", None),
            ("settings_reset_xiao", XIAO, "settings_reset", None),
        ]
        for name, builds in SETS.items():
            expected += [
                (name, board, shield, keymap) for shield, board in builds for keymap in KEYMAPS
            ]
        self.assertEqual(
            [(g["name"], g["board"], g["shield"], g["keymap"]) for g in self.groups],
            expected,
        )
        self.assertEqual({g["format"] for g in self.groups}, {"uf2"})
        self.assertEqual({g["snippet"] for g in self.groups}, {None})
        for group in self.groups:
            self.assertEqual(group["target"], group["shield"].split(" ")[0])

    def test_both_light_sensor_choices_get_their_conf_and_overlay_files(self):
        dongles = [group for group in self.groups if group["shield"] == ADAPTER]
        self.assertEqual(len(dongles), 32)
        seen = set()
        for group in dongles:
            board, sensor = group["name"][len("dongle_prospector_") :].split("_", 1)
            seen.add((board, sensor))
            conf, overlays = SENSOR_FILES[sensor]
            with self.subTest(group["name"], keymap=group["keymap"]):
                self.assertEqual(group["extra_conf_files"], ";".join([*SCREEN_CONFS, conf]))
                self.assertEqual(group["extra_dtc_overlay_files"], overlays)
                self.assertEqual(group["board"], NANO if board == "nano" else XIAO)
        self.assertEqual(
            seen,
            {("nano", "no_sensor"), ("nano", "sensor"), ("xiao", "no_sensor"), ("xiao", "sensor")},
        )

    def test_no_build_file_names_a_sensor_wire_or_the_overlay_that_set_it(self):
        for name in BUILD_FILES:
            text = (ROOT / name).read_text(encoding="utf-8")
            for gone in ("sensor_scl", "dongle_prospector_sensor_scl_d21.overlay"):
                with self.subTest(name, gone=gone):
                    self.assertNotIn(gone, text)
        overlay = "config/dongle_prospector/dongle_prospector_sensor_scl_d21.overlay"
        self.assertFalse((ROOT / overlay).exists())

    def test_only_the_prospector_dongles_get_extra_files(self):
        for group in self.groups:
            if group["shield"] != ADAPTER:
                with self.subTest(artifact(group)):
                    self.assertEqual(
                        (group["extra_conf_files"], group["extra_dtc_overlay_files"]), ("", "")
                    )

    def test_every_file_a_build_names_is_in_the_repository(self):
        named = set()
        for group in self.groups:
            for files in (group["extra_conf_files"], group["extra_dtc_overlay_files"]):
                named.update(path for path in files.split(";") if path)
            if group["keymap"]:
                named.add(f"keymaps/{group['keymap']}.keymap")
        self.assertEqual(len(named), 17)
        for path in sorted(named):
            with self.subTest(path):
                self.assertTrue((ROOT / "config" / path).is_file())

    @unittest.skipUnless(HAVE_YAML, "needs PyYAML")
    def test_the_build_list_file_gives_the_same_builds(self):
        self.assertEqual(build_matrix.expand(build_matrix.load_config(BUILD_LIST)), self.groups)


class ReleaseAssetTests(unittest.TestCase):
    """What the group and release jobs of the workflow make of the release builds."""

    def setUp(self):
        self.groups = release_matrix()
        self.bundles = build_matrix.release_groups(self.groups)

    def bundle_name(self, bundle):
        return f"firmware-{bundle['name']}" + (f"-{bundle['keymap']}" if bundle["keymap"] else "")

    def test_each_bundle_collects_exactly_its_own_builds(self):
        self.assertEqual(len(self.bundles), 50)
        collected = []
        for bundle in self.bundles:
            mine = [
                artifact(group)
                for group in self.groups
                if (group["name"], group["keymap"]) == (bundle["name"], bundle["keymap"])
            ]
            matched = [
                artifact(group)
                for group in self.groups
                if fnmatch.fnmatchcase(artifact(group), bundle["pattern"])
            ]
            with self.subTest(bundle["pattern"]):
                self.assertEqual(matched, mine)
                self.assertTrue(mine)
            collected += matched
        self.assertEqual(len(collected), 138)

    def test_bundles_hold_files_with_different_names(self):
        # The group job puts the files of one bundle side by side in one folder.
        for bundle in self.bundles:
            files = [
                output_file(group).split("/", 1)[1]
                for group in self.groups
                if (group["name"], group["keymap"]) == (bundle["name"], bundle["keymap"])
            ]
            with self.subTest(self.bundle_name(bundle)):
                self.assertEqual(len(set(files)), len(files))

    def test_release_job_finds_48_zips_and_both_settings_reset_files(self):
        names = [self.bundle_name(bundle) for bundle in self.bundles]
        self.assertEqual(
            names,
            ["firmware-settings_reset", "firmware-settings_reset_xiao"]
            + [f"firmware-{name}-{keymap}" for name in SETS for keymap in KEYMAPS],
        )
        # The release job zips every bundle but those with settings_reset in the name.
        raw = [name for name in names if "settings_reset" in name]
        self.assertEqual(raw, ["firmware-settings_reset", "firmware-settings_reset_xiao"])
        self.assertEqual(len(names) - len(raw), 48)
        resets = [group for group in self.groups if group["shield"] == "settings_reset"]
        self.assertEqual(
            [output_file(group) for group in resets],
            ["settings_reset/settings_reset.uf2", "settings_reset_xiao/settings_reset.uf2"],
        )
        workflow = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn('if [[ "$name" != *settings_reset* ]]; then', workflow)
        self.assertIn("          combo-artifacts/*.zip\n", workflow)
        self.assertIn(
            "          combo-artifacts/firmware-settings_reset/settings_reset.uf2\n"
            "          combo-artifacts/firmware-settings_reset_xiao/settings_reset_xiao.uf2\n",
            workflow,
        )
        # Release files share one list, so the XIAO file is renamed before the upload.
        self.assertIn(
            "        mv firmware-settings_reset_xiao/settings_reset.uf2"
            " firmware-settings_reset_xiao/settings_reset_xiao.uf2\n",
            workflow,
        )
        self.assertIn(
            "name: firmware-${{ matrix.group.name }}"
            "${{ matrix.group.keymap && format('-{0}', matrix.group.keymap) || '' }}",
            workflow,
        )
        self.assertIn(
            "name: charybdis-${{ matrix.group.name }}-${{ matrix.group.shield }}"
            "${{ matrix.group.keymap && format('-{0}', matrix.group.keymap) || '' }}",
            workflow,
        )
        self.assertIn('FNAME="${SH}${KM:+-${KM}}.${EXT}"', workflow)


if __name__ == "__main__":
    unittest.main()
