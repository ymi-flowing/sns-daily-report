"""The site around the Monthly page: the menu item on the older pages and the Vercel settings."""
from __future__ import annotations

import json
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAGES = ("dashboard_live.html", "renewals.html", "Expenses.html", "delinquency.html", "Audit.html")
GENERATOR = "generate_dashboard.py"  # writes dashboard_live.html again every few hours
MENU = re.compile(r'<nav class="app-tabs".*?</nav>', re.S)
# the menu item, with the line break and indentation in front of it
ITEM = re.compile(r'\n[ \t]*<a href="monthly\.html".*?</a>', re.S)
# the rule that puts the six items in two rows on a narrow screen (braces are doubled in the generator)
NARROW = re.compile(r"\n[ \t]*/\* six items:[^\n]*\n[ \t]*@media \(max-width: 720px\) \{+\n(?:[^\n]*\n){2}[ \t]*\}+")


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def git(*args: str) -> str | None:
    """What git answers, or None if there is no git here or it does not know."""
    try:
        done = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, encoding="utf-8", timeout=60)
    except OSError:
        return None
    return done.stdout if done.returncode == 0 else None


class MenuTest(unittest.TestCase):
    def test_each_menu_has_one_monthly_link_after_audit(self):
        for name in (*PAGES, GENERATOR):
            with self.subTest(name):
                text = read(name)
                self.assertEqual(text.count('href="monthly.html"'), 1)
                menu = MENU.search(text)[0]
                links = re.findall(r'<a href="([^"]+)"', menu)
                self.assertEqual(links[links.index("Audit.html") + 1:], ["monthly.html"])
                self.assertRegex(ITEM.search(menu)[0],
                                 r'<a href="monthly\.html" class="app-tab" title="Monthly Reports">\n'
                                 r'[ \t]*<svg fill="none" stroke="currentColor" viewBox="0 0 24 24"><path [^\n]*/></svg>\n'
                                 r'[ \t]*Monthly\n[ \t]*</a>$')

    def test_the_item_is_indented_like_the_one_before(self):
        for name in (*PAGES, GENERATOR):
            with self.subTest(name):
                menu = MENU.search(read(name))[0]
                indents = [re.findall(rf'\n([ \t]*)<a href="{page}"', menu) for page in ("Audit.html", "monthly.html")]
                self.assertEqual(indents[0], indents[1])

    def test_the_pages_differ_from_main_only_in_the_menu(self):
        """Against the point the branch left main at, so that the bot's later refreshes do not count."""
        base = git("merge-base", "HEAD", "origin/main")
        if base is None:
            self.skipTest("NOT CHECKED: git or origin/main is not available here")
        for name in (*PAGES, GENERATOR):
            with self.subTest(name):
                before = git("show", f"{base.strip()}:{name}")
                self.assertIsNotNone(before)
                if 'href="monthly.html"' in before:
                    self.skipTest("NOT CHECKED: main has the menu item already")
                after, found = ITEM.subn("", read(name))
                after, narrow = NARROW.subn("", after)
                self.assertEqual((found, narrow), (1, 1))
                self.assertEqual(after, before)


class VercelTest(unittest.TestCase):
    def setUp(self):
        self.config = json.loads(read("vercel.json"))

    def test_the_monthly_address_and_the_data_branch(self):
        self.assertIn({"source": "/monthly", "destination": "/monthly.html"}, self.config["rewrites"])
        self.assertEqual(self.config["git"], {"deploymentEnabled": {"monthly-data": False}})
        self.assertNotIn("functions", self.config)  # the project's default time limit holds

    def test_what_was_there_before_is_unchanged(self):
        self.assertEqual([r for r in self.config["rewrites"] if r["source"] != "/monthly"], [
            {"source": "/", "destination": "/dashboard_live.html"},
            {"source": "/renewals", "destination": "/renewals.html"},
            {"source": "/audit", "destination": "/Audit.html"},
            {"source": "/delinquency", "destination": "/delinquency.html"}])
        self.assertEqual(self.config["headers"], [{"source": "/api/(.*)", "headers": [
            {"key": "Access-Control-Allow-Origin", "value": "*"},
            {"key": "Access-Control-Allow-Methods", "value": "GET, POST, OPTIONS"}]}])
        self.assertEqual((self.config["buildCommand"], self.config["outputDirectory"], self.config["framework"]),
                         ("", ".", None))


if __name__ == "__main__":
    unittest.main()
