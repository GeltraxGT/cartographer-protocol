"""Slice C demo tests: self-contained, honestly labelled, key ids present."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HTML_PATH = ROOT / "web" / "index.html"
JS_PATH = ROOT / "web" / "map.js"

KEY_IDS = [
    "loading", "app", "grid", "status", "log", "tick",
    "coverage", "accuracy", "unknown", "phantom", "probes",
    "mapped", "stale", "static-coverage", "static-accuracy",
    "churn", "churn-value", "explorer-toggle", "explorer-budget",
    "explorer-budget-value", "pause", "step", "reset",
]


class TestDemo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = HTML_PATH.read_text(encoding="utf-8") if HTML_PATH.exists() else ""
        cls.js = JS_PATH.read_text(encoding="utf-8") if JS_PATH.exists() else ""

    def test_files_exist(self):
        self.assertTrue(HTML_PATH.is_file(), "web/index.html missing")
        self.assertTrue(JS_PATH.is_file(), "web/map.js missing")

    def test_no_external_resources(self):
        for name, text in (("index.html", self.html), ("map.js", self.js)):
            self.assertIsNone(
                re.search(r"""(?:src|href)\s*=\s*["'](?:https?:)?//""", text),
                f"{name} references an external src/href",
            )
            self.assertNotIn("http://", text, f"{name} contains an http URL")
            self.assertNotIn("https://", text, f"{name} contains an https URL")
        # The only script/style sources are local: map.js and inline CSS.
        self.assertIn('<script src="map.js"></script>', self.html)
        self.assertNotIn("fetch(", self.js)
        self.assertNotIn("XMLHttpRequest", self.js)

    def test_honest_simulation_label(self):
        self.assertIn("in-browser simulation", self.html)
        self.assertIn("not</em> the Python core", self.html)

    def test_key_element_ids_present(self):
        for element_id in KEY_IDS:
            self.assertIn(f'id="{element_id}"', self.html,
                          f"missing element id {element_id!r}")

    def test_controls_and_states_in_words(self):
        # Controls required by the contract.
        self.assertIn('id="churn" type="range"', self.html)
        self.assertIn('id="explorer-toggle" type="checkbox"', self.html)
        self.assertIn('id="explorer-budget" type="range"', self.html)
        # States named in words/symbols, not colour alone.
        for word in ("Mapped", "Unknown territory", "Stale", "Phantom",
                     "Not yet seen", "Probed dead"):
            self.assertIn(word, self.html)
        for symbol in ("●", "?", "◐", "✕", "○", "†"):
            self.assertIn(symbol, self.html + self.js)
        # Static-docs contrast counters beside the live ones.
        self.assertIn("Static docs coverage", self.html)
        self.assertIn("Static docs accuracy", self.html)

    def test_accessibility_hooks(self):
        self.assertIn("prefers-reduced-motion", self.html)
        self.assertIn("prefers-reduced-motion", self.js)
        self.assertIn('id="loading"', self.html)
        self.assertIn('role="status"', self.html)
        self.assertIn("keydown", self.js)  # keyboard support

    def test_js_mirrors_the_rules(self):
        for token in ("Zipf", "churn", "unknown", "dead", "probes",
                      "STALE_AFTER", "staticDocs", "explorer"):
            self.assertIn(token, self.js)


if __name__ == "__main__":
    unittest.main()
