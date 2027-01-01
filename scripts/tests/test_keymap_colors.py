import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[2]
CONFIGS = ROOT / "keymap-drawer/configs"

# Two combos on a row of three keys (the second key is shared), and one whose line
# passes behind key 1 on its way to key 0.
COMBOS = """<svg><style>text.combo.tap { fill: red; font-size: 10px; }</style>
<g transform="translate(30, 50)" class="key keypos-0"><rect class="key"/></g>
<g transform="translate(90, 50)" class="key keypos-1"><rect class="key"/></g>
<g class="combo combopos-0">
<path d="M60,50 l-10,0" class="combo"/>
<path d="M60,50 l10,0" class="combo"/>
<rect rx="6" ry="6" x="46" y="37" width="28" height="26" class="combo"/>
<text x="60" y="50" class="combo tap">ESC</text>
</g>
<g class="combo combopos-1">
<path d="M300,150 h-264 a6.0,6.0 0 0 1 -6.0,-6.0 v-74" class="combo"/>
<rect rx="6" ry="6" x="286" y="137" width="28" height="26" class="combo"/>
<text x="300" y="150" class="combo tap">
<tspan x="300" dy="-0.6em">A&amp;B</tspan><tspan x="300" dy="1.2em">LONGER</tspan>
</text>
</g>
</svg>"""


class ThemeTests(unittest.TestCase):
    def setUp(self):
        self.themes = json.loads((ROOT / "keymap-drawer/themes.json").read_text(encoding="utf-8"))

    def test_both_themes_define_the_same_colors(self):
        self.assertEqual(list(self.themes), ["dark", "light"])
        self.assertEqual(list(self.themes["dark"]), list(self.themes["light"]))
        for theme, colors in self.themes.items():
            for name, color in colors.items():
                with self.subTest(theme=theme, name=name):
                    self.assertRegex(color, r"^\d+$" if name.endswith("-width") else r"^#[0-9A-F]{6}$")

    def test_the_configs_use_every_color_and_no_others(self):
        used = set()
        for name in ("config-stacked.yaml", "config-combo.yaml"):
            used |= set(re.findall(r"var\(--([a-z-]+)\)", (CONFIGS / name).read_text(encoding="utf-8")))
        self.assertEqual(used | {"background"}, set(self.themes["dark"]))


@unittest.skipIf(shutil.which("node") is None, "Node.js is not installed")
class ComboDiagramTests(unittest.TestCase):
    def finish(self, svg):
        script = (
            f"const {{ finishCombos }} = require({json.dumps(str(ROOT / 'scripts/combo_diagram.js'))});"
            "process.stdout.write(finishCombos(require('fs').readFileSync(0, 'utf8')));"
        )
        return subprocess.run(["node", "-e", script], input=svg, capture_output=True, text=True, check=False)

    def test_labels_connectors_and_markers(self):
        done = self.finish(COMBOS)
        self.assertEqual(done.returncode, 0, done.stderr)
        svg = done.stdout

        # ESC: 3 characters of 6 px and 3.5 px on each side. LONGER: 6 characters.
        self.assertIn('x="47.5"', svg)
        self.assertIn('width="25"', svg)
        self.assertIn('width="43"', svg)

        # One marker per trigger key: at the label's edges, or where the line ends.
        markers = re.findall(r'<circle cx="([\d.]+)" cy="([\d.]+)"', svg)
        self.assertEqual(markers, [("47.5", "50"), ("72.5", "50"), ("30", "70")])

        # The long line runs behind the keys, with only its last bit in front.
        first_key = svg.index("keypos-0")
        self.assertLess(svg.index("M300,150 h-264"), first_key)
        self.assertGreater(svg.index("M30,80 L30,70"), first_key)

    def test_a_line_that_crosses_a_key_gets_a_label_on_its_trigger_key(self):
        below = '<g transform="translate(30, 110)" class="key keypos-2"><rect class="key"/></g>\n'
        done = self.finish(COMBOS.replace('<g class="combo combopos-0">', below + '<g class="combo combopos-0">'))
        self.assertEqual(done.returncode, 0, done.stderr)
        svg = done.stdout

        self.assertGreater(svg.index("M300,150 h-264"), svg.index("keypos-2"))
        self.assertEqual(svg.count("LONGER"), 2)
        self.assertIn('<text x="30" y="50" class="combo tap">', svg)
        self.assertIn('<text x="300" y="150" class="combo tap">', svg)

    def test_an_unknown_connector_shape_is_refused(self):
        self.assertNotEqual(self.finish(COMBOS.replace("h-264", "q1,2 3,4")).returncode, 0)


if __name__ == "__main__":
    unittest.main()
