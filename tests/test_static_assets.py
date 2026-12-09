"""Filesystem/static contracts only; no server, credentials, database or downloads.

Python stdlib drives Node's parser when Node is installed. JavaScript is checked
for syntax, never evaluated. Run: python -m unittest discover -s tests -v
"""

import ast
from html.parser import HTMLParser
import json
from pathlib import Path
import shutil
import subprocess
import unittest
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "static"


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=False)
        self.assets = []
        self.scripts = []
        self.ids = set()
        self.fragments = []
        self.inline_events = []
        self._script = None
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        attr_list = attrs
        attrs = dict(attrs)
        for key, _ in attr_list:
            if key.lower().startswith("on"):
                self.inline_events.append((tag, key, self.getpos()[0]))
        if attrs.get("id"):
            self.ids.add(attrs["id"])
        if tag == "a" and attrs.get("href", "").startswith("#"):
            self.fragments.append(attrs["href"][1:])
        if tag in ("script", "img", "source") and attrs.get("src"):
            self.assets.append(attrs["src"])
        if tag == "link" and "stylesheet" in attrs.get("rel", "").split() and attrs.get("href"):
            self.assets.append(attrs["href"])
        if tag == "script":
            self._script = {"type": attrs.get("type", "text/javascript"), "src": attrs.get("src"),
                            "line": self.getpos()[0], "body": ""}

    def handle_data(self, data):
        if self._script is not None:
            self._script["body"] += data

    def handle_endtag(self, tag):
        if tag == "script" and self._script is not None:
            self.scripts.append(self._script)
            self._script = None


class StaticAssetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Legacy page text may contain Windows-1252 punctuation. Keep syntax and
        # reference checks running without changing any page owned by another worker.
        cls.pages = {path: Page(path.read_text(encoding="utf-8-sig", errors="replace"))
                     for path in sorted(STATIC.glob("*.html"))}

    def test_all_local_script_stylesheet_and_image_references_exist(self):
        for page, parsed in self.pages.items():
            for asset in parsed.assets:
                url = urlsplit(asset)
                if url.scheme or url.netloc or not url.path:
                    continue
                with self.subTest(page=page.name, asset=asset):
                    path = unquote(url.path)
                    target = ROOT / path.lstrip("/") if path.startswith("/") else page.parent / path
                    target = target.resolve()
                    self.assertTrue(target.is_relative_to(STATIC.resolve()), "Local asset escapes the static directory")
                    self.assertTrue(target.is_file(), "Referenced local asset is missing")

    def test_primary_portals_and_single_simulator_are_present(self):
        for filename in ("index.html", "landing.html", "login.html", "dashboard.html", "consumer.html", "delivery.html", "simulator.html"):
            with self.subTest(page=filename):
                self.assertIn(STATIC / filename, self.pages)
        for filename in ("consumer_portal_backup.html", "landing.html.bak", "allocation_lab.html"):
            self.assertFalse((STATIC / filename).exists(), f"Archived duplicate is still publicly served: {filename}")

    def test_no_inline_executable_scripts_or_event_handlers_in_html(self):
        for path, parsed in self.pages.items():
            with self.subTest(page=path.name):
                self.assertEqual(parsed.inline_events, [], f"Inline on* handlers found in {path.name}")
                executable_inline = [
                    s for s in parsed.scripts
                    if not s["src"] and s["type"] in ("", "text/javascript", "application/javascript", "module")
                ]
                self.assertEqual(executable_inline, [], f"Inline executable <script> found in {path.name}")

    def test_landing_page_fragment_links_have_targets(self):
        page = self.pages[STATIC / "index.html"]
        for fragment in page.fragments:
            if fragment:
                with self.subTest(fragment=fragment):
                    self.assertIn(fragment, page.ids)

    def test_inline_json_scripts_are_valid_json(self):
        for path, parsed in self.pages.items():
            for script in parsed.scripts:
                if script["type"] in ("application/json", "application/ld+json", "importmap"):
                    with self.subTest(page=path.name, line=script["line"]):
                        json.loads(script["body"])

    def test_all_active_javascript_parses_with_node(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is unavailable; JavaScript syntax was not checked")
        scripts = []
        for path in sorted(STATIC.rglob("*.js")):
            scripts.append((str(path.relative_to(ROOT)), "module", path.read_text(encoding="utf-8-sig")))
        for path, parsed in self.pages.items():
            for script in parsed.scripts:
                if not script["src"] and script["type"] in ("", "text/javascript", "application/javascript", "module"):
                    kind = "module" if script["type"] == "module" else "commonjs"
                    scripts.append((f"{path.name}:{script['line']}", kind, script["body"]))
        self.assertTrue(scripts, "No JavaScript assets were discovered")
        for name, kind, source in scripts:
            with self.subTest(script=name):
                result = subprocess.run([node, "--check", f"--input-type={kind}"], input=source,
                                        capture_output=True, encoding="utf-8", timeout=15, check=False)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_owned_python_helpers_have_valid_syntax(self):
        for filename in ("reset_pw.py", "cleanup_bad_delivery_agents.py", "demo_seed.py", "verify_db.py"):
            with self.subTest(script=filename):
                ast.parse((ROOT / filename).read_text(encoding="utf-8-sig"), filename=filename)

    def test_patch_archive_is_non_executable_and_outside_static(self):
        archive = ROOT / "scripts" / "archive"
        self.assertTrue((archive / "README.md").is_file())
        self.assertFalse(archive.resolve().is_relative_to(STATIC.resolve()))
        self.assertFalse(list(archive.rglob("*.py")), "Historical patches must retain a non-executable text suffix")


if __name__ == "__main__":
    unittest.main()
