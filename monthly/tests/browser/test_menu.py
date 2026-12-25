"""The menu of the older pages with the Monthly item in it: every item can be seen, on a phone too.

The pages are opened as files with nothing from the internet; the menu's look is in each page itself.
"""
from __future__ import annotations

import unittest

from monthly.tests.browser import base
from monthly.tests.test_site import PAGES, ROOT

BOXES = """() => [...document.querySelectorAll('nav.app-tabs .app-tab')].map(a => {
  const r = a.getBoundingClientRect(); return {left: r.left, right: r.right, top: Math.round(r.top)}; })"""


class MenuLayoutTest(unittest.TestCase):
    def boxes(self, name, width):
        context = base.browser().new_context(viewport={"width": width, "height": 800})
        self.addCleanup(context.close)
        context.route(lambda url: url.startswith("http"), lambda route: route.abort())
        page = context.new_page()
        page.goto((ROOT / name).as_uri(), wait_until="domcontentloaded")
        return page.evaluate(BOXES)

    def test_every_item_is_on_the_screen(self):
        for name in PAGES:
            for width, rows in ((360, 2), (390, 2), (641, 2), (720, 2), (721, 1), (1280, 1)):
                with self.subTest(name=name, width=width):
                    boxes = self.boxes(name, width)
                    self.assertEqual(len(boxes), 6)
                    self.assertGreaterEqual(min(b["left"] for b in boxes), 0)
                    self.assertLessEqual(max(b["right"] for b in boxes), width)
                    self.assertEqual(len({b["top"] for b in boxes}), rows)


if __name__ == "__main__":
    unittest.main()
