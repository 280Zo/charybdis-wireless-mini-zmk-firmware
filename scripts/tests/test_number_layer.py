"""Symbols on the number and symbol layers, and the agent key on Base."""

from pathlib import Path
import re
import unittest

CONFIG = Path(__file__).resolve().parents[2] / "config"
SYMBOLS = {"SPACE": " ", "PERIOD": ".", "MINUS": "-", "FSLH": "/"}


def layer(source, name):
    bindings = re.search(rf"\b{name} \{{.*?bindings = <(.*?)>;", source, re.S)[1]
    bindings = re.sub(r"//.*", "", bindings)
    return ["&" + key.strip() for key in bindings.split("&")[1:]]


def typed_text(name):
    source = (CONFIG / "keymap_features/macros.dtsi").read_text()
    body = re.search(rf"\b{name}: \w+ \{{(.*?)\n        \}};", source, re.S)[1]
    text = ""
    for shifted, key in re.findall(r"&kp (?:LS\((\w)\)|(\w+))", body):
        text += shifted or SYMBOLS.get(key) or key.lower()
    return text


class LayerSymbolTests(unittest.TestCase):
    def layers(self):
        keymaps = sorted((CONFIG / "keymaps").glob("*.keymap"))
        self.assertEqual(len(keymaps), 5)
        for keymap in keymaps:
            with self.subTest(keymap=keymap.stem):
                source = keymap.read_text()
                layers = [layer(source, name) for name in ("BASE", "NUM", "SYM")]
                self.assertEqual([len(keys) for keys in layers], [41, 41, 41])
                yield layers

    def test_dollar_comma_and_colon_sit_with_the_numbers(self):
        for _, num, sym in self.layers():
            self.assertEqual((num[2], sym[2]), ("&kp DLLR", "&kp DLLR"))
            self.assertEqual(num[11], "&kp COLON")
            self.assertEqual(num[23], "&kp COMMA")
            self.assertEqual(num[35], "&kp KP_SLASH")

    def test_plus_minus_equals_share_a_column_on_both_layers(self):
        for _, num, sym in self.layers():
            column = ["&kp PLUS", "&kp MINUS", "&kp EQUAL"]
            self.assertEqual([num[6], num[18], num[30]], column)
            self.assertEqual([sym[6], sym[18], sym[30]], column)
            self.assertEqual([sym[7], sym[19], sym[31]], ["&kp AMPS", "&kp GRAVE", "&code_blk"])

    def test_top_right_key_calls_an_agent(self):
        for base, _, _ in self.layers():
            self.assertEqual(base[11], "&td_ask_agent")
        behaviors = (CONFIG / "keymap_features/behaviors.dtsi").read_text()
        self.assertIn("bindings = <&ask_evaluator &ask_wait_what>; // hold, tap", behaviors)
        self.assertIn("bindings = <&ht_ask_agent 0 0>, <&ask_second_opinion>;", behaviors)

    def test_agent_sentences_wait_for_enter(self):
        self.assertEqual(typed_text("ask_wait_what"), "/wait-what")
        self.assertEqual(
            typed_text("ask_second_opinion"),
            "Use the second-opinion agent.",
        )
        self.assertEqual(
            typed_text("ask_evaluator"),
            "Use the evaluator agent to check this is really done.",
        )


if __name__ == "__main__":
    unittest.main()
