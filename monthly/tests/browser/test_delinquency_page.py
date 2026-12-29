"""The Delinquency page in a browser, with its real functions and an imitation of its sheet. All data is made up.

The two outside libraries are replaced: Chart keeps what it was given, and Tailwind is one rule.
"""
from __future__ import annotations

import contextlib
import io
import os
import time
import unittest
from unittest import mock

from dev_server import DevHandler
from monthly.tests.browser.base import browser
from monthly.tests.fake_sheet import SECRET, FakeSheet, resident, tabs
from monthly.tests.web_base import PASSWORD, ROOT, WebTest, cookie_at

CHART = "window.Chart=class{constructor(el,given){this.config=given;this.data=given.data}destroy(){}}"
TAILWIND = "window.tailwind={};document.head.append(Object.assign(document.createElement('style'),{textContent:'.hidden{display:none!important}'}))"
SITE_FILES = "/api/", "/delinquency.html", "/sns-logo"
CARD = {"light": "#ffffff", "dark": "#1e293b"}  # what the charts are drawn on
READABLE = 4.5  # the contrast WCAG AA asks of small text
# The colors of the texts that a chart's own code writes, by text
WRITTEN = """id => {
    const chart = STATE.charts[id], written = {};
    const ctx = {save() {}, restore() {}, fillText(text) { written[text] = this.fillStyle; }};
    const drawn = {ctx, data: chart.data, chartArea: {left: 0, right: 100, top: 0, bottom: 100},
                   getDatasetMeta: () => ({data: chart.data.datasets[0].data.map(() => ({x: 0, y: 0}))})};
    for (const plugin of chart.config.plugins) (plugin.afterDatasetsDraw || plugin.afterDraw)(drawn);
    return written;
}"""
LEGEND = """() => Object.fromEntries(STATE.charts['chart-bucket'].config.options.plugins.legend.labels.generateLabels()
    .map(label => [label.text, label.fontColor || '#000000']))"""  # Chart.js writes in black when no color is given

PEOPLE = [
    resident(residents="Cara Current", total="$100.00", notes="3DN sent"),
    resident(residents="Nils Notice", unit="102", status="NTV", total="$50.00"),
    resident(residents="Uma Eviction", unit="103", status="UE", total="$1,000.00"),
    resident(residents="Evan Evicted", unit="104", status="E", statusLabel="E", total="$3,818.30"),
    resident(residents="Fred Former", unit="105", status="F", total="$200.00", property="49th St Apartments"),
    resident(residents="Xena Cancelled", unit="106", status="X", total="$140.00"),
]


def contrast(one: str, other: str) -> float:
    """The WCAG contrast of two colors written as #rrggbb, from 1 to 21."""
    def light(color):
        parts = [int(color[at:at + 2], 16) / 255 for at in (1, 3, 5)]
        r, g, b = (p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    low, high = sorted((light(one), light(other)))
    return (high + 0.05) / (low + 0.05)


class DelinquencyPageTest(WebTest):
    def setUp(self):
        super().setUp()
        self.sheet = FakeSheet(tabs(PEOPLE))
        self.addCleanup(self.sheet.close)
        self.patch(mock.patch.dict(os.environ, {"DELINQUENCY_SHEET_URL": self.sheet.url, "DELINQUENCY_SHEET_SECRET": SECRET}))
        self.patch(contextlib.redirect_stderr(io.StringIO()))
        self.site = f"http://127.0.0.1:{self.serve(DevHandler)}"
        self.problems, self.asked = [], []

    def patch(self, patcher):
        if hasattr(patcher, "start"):
            return super().patch(patcher)
        patcher.__enter__()
        self.addCleanup(patcher.__exit__, None, None, None)

    def tearDown(self):
        self.assertEqual(self.problems, [])

    def _route(self, route):
        url = route.request.url
        if url.startswith("https://cdn.tailwindcss.com"):
            return route.fulfill(content_type="text/javascript", body=TAILWIND)
        if url.startswith("https://cdn.jsdelivr.net/npm/chart.js"):
            return route.fulfill(content_type="text/javascript", body=CHART)
        path = url.removeprefix(self.site)
        if path.startswith(SITE_FILES):
            if path.startswith("/api/"):
                self.asked.append(f"{route.request.method} {path}")
            return route.continue_()
        if not path.endswith("/favicon.ico"):
            self.problems.append(f"asked for {url}")
        route.abort()

    def open(self, query="?preview", signed_in=True, zone="America/Sao_Paulo"):
        context = browser().new_context(viewport={"width": 1440, "height": 900}, timezone_id=zone, locale="en-US")
        context.set_default_timeout(8000)
        self.addCleanup(context.close)
        context.route("**/*", self._route)
        if signed_in:
            context.add_cookies([{"name": "monthly_session", "value": cookie_at(time.time()).split("=", 1)[1], "url": self.site}])
        page = context.new_page()
        page.clock.set_fixed_time("2026-12-28T06:03:00Z")  # three hours after the sheet was filled
        page.on("pageerror", lambda e: self.problems.append(str(e)))
        page.on("dialog", lambda d: (self.problems.append(f"alert: {d.message}"), d.dismiss()))
        page.goto(f"{self.site}/delinquency.html{query}")
        return page

    def loaded(self, **options):
        page = self.open(**options)
        self.wait_for_rows(page)
        return page

    def wait_for_rows(self, page):
        page.wait_for_selector("#roster-tbody tr[data-idx]")

    def refresh(self, page):
        with page.expect_response("**/api/delinquency"):
            page.click("#refresh-btn")
        page.wait_for_selector("#refresh-btn:not([disabled])")

    def unlock(self, page, password):
        page.fill("#gate-password", password)
        page.click("#page-gate button")

    # ---- not published yet
    def test_the_card_is_up_and_nothing_is_asked(self):
        page = self.open(query="", signed_in=False)
        page.wait_for_load_state("networkidle")
        self.assertTrue(page.is_visible(".in-dev-card"))
        for hidden in ("#page-gate", "#kpi-total", "#roster-table"):
            self.assertFalse(page.is_visible(hidden), hidden)
        self.assertEqual(self.asked, [])

    def test_the_preview_shows_the_dashboard_in_place_of_the_card(self):
        page = self.loaded()
        self.assertFalse(page.is_visible(".in-dev-card"))
        self.assertTrue(page.is_visible("#roster-table"))

    def test_the_page_does_not_know_the_sheet(self):
        text = (ROOT / "delinquency.html").read_text(encoding="utf-8")
        self.assertNotIn("docs.google.com", text)
        self.assertNotIn("SHEET_ID", text)

    # ---- the password
    def test_the_password_is_asked_and_a_wrong_one_opens_nothing(self):
        page = self.open(signed_in=False)
        page.wait_for_selector("#page-gate")
        self.unlock(page, "wrong")
        page.wait_for_selector("#gate-error:not(:empty)")
        self.assertEqual(page.inner_text("#gate-error"), "That password is not right")
        self.assertEqual((self.sheet.asked, page.locator("tr[data-idx]").count()), (0, 0))

    def test_the_monthly_password_opens_the_page(self):
        page = self.open(signed_in=False)
        page.wait_for_selector("#page-gate")
        self.unlock(page, PASSWORD)
        self.wait_for_rows(page)
        self.assertFalse(page.is_visible("#page-gate"))
        self.assertEqual(page.input_value("#gate-password"), "")

    def test_someone_signed_in_is_not_asked(self):
        self.assertFalse(self.loaded().is_visible("#page-gate"))

    def test_a_sign_in_that_ended_is_asked_again(self):
        page = self.loaded()
        page.context.clear_cookies()
        self.refresh(page)
        page.wait_for_selector("#page-gate")
        self.unlock(page, PASSWORD)
        page.wait_for_selector("#page-gate", state="hidden")

    # ---- Refresh
    def test_the_filters_still_work_after_refreshing(self):
        page = self.loaded()
        for times in range(3):
            with self.subTest(refreshed=times):
                page.click("#filter-property .multi-trigger")
                self.assertTrue(page.is_visible("#filter-property .multi-panel"))
                page.click("#filter-property .multi-trigger")
                self.assertFalse(page.is_visible("#filter-property .multi-panel"))
                page.click("#toggle-3dn")
                self.assertEqual(page.inner_text("#roster-count"), "(1)")
                page.click("#toggle-3dn")
                self.assertEqual(page.inner_text("#roster-count"), "(5)")
                page.click("#toggle-group")
                self.assertEqual(page.locator("tr.group-row").count(), 2)
                page.click("#toggle-group")
                self.assertEqual(page.locator("tr.group-row").count(), 0)
            self.refresh(page)

    def test_refreshing_keeps_the_chosen_filters_and_shows_the_new_rows(self):
        page = self.loaded()
        page.click("#filter-status .multi-trigger")
        page.check("#filter-status input[value=UE]")
        self.sheet.tabs = tabs([*PEOPLE, resident(residents="Newt New", unit="107", status="UE")])
        self.refresh(page)
        self.assertEqual(page.inner_text("#roster-count"), "(2)")
        self.assertTrue(page.is_checked("#filter-status input[value=UE]"))

    def test_a_failure_is_said_on_the_page_and_what_was_there_stays(self):
        page = self.loaded()
        self.sheet.raw = b"<html>"
        self.refresh(page)
        self.assertEqual(page.inner_text("#load-error"), "The resident list could not be read. Try again in a minute.")
        self.assertEqual(page.inner_text("#roster-count"), "(5)")
        self.sheet.raw = None
        self.refresh(page)
        self.assertFalse(page.is_visible("#load-error"))

    # ---- the time of the data
    def test_midnight_reads_as_midnight(self):
        self.assertEqual(self.loaded().inner_text("#window-chip"), "Data as of Dec 28, 12:03 AM · 3h ago")

    def test_someone_in_florida_sees_their_own_time(self):
        self.assertEqual(self.loaded(zone="America/New_York").inner_text("#window-chip"),
                         "Data as of Dec 27, 10:03 PM · 3h ago")

    # ---- the numbers
    def test_the_totals_follow_daily_kpis(self):
        page = self.loaded()
        shown = {name: page.inner_text(f"#kpi-{name}") for name in ("total", "current", "ue", "formers")}
        self.assertEqual(shown, {"total": "$5,168.30", "current": "$150.00", "ue": "$1,000.00", "formers": "$4,018.30"})
        self.assertEqual(page.inner_text("#kpi-formers-sub"), "2 residents")
        self.assertNotIn("Xena", page.content())

    def test_an_evicted_resident_is_named_so(self):
        self.assertEqual(self.loaded().get_attribute(".pill-e", "title"), "Evicted")

    def test_no_collection_rate_until_there_are_payments(self):
        page = self.loaded()
        for gone in ("Collection Rate", "Charges vs Collected", "chart-cash", "kpi-cr"):
            self.assertNotIn(gone, page.content())
        self.assertEqual(page.locator(".kpi-card").count(), 6)
        self.assertEqual(sorted(page.evaluate("Object.keys(STATE.charts)")),
                         ["chart-balhist", "chart-bucket", "chart-latehist", "chart-property", "chart-top10"])

    # ---- the charts
    def assert_readable(self, theme, texts):
        self.assertTrue(texts)
        for text, color in texts.items():
            with self.subTest(theme=theme, text=text, color=color):
                self.assertGreaterEqual(contrast(color, CARD[theme]), READABLE)

    def in_both_themes(self):
        page = self.loaded()
        yield "light", page
        page.click("#theme-toggle")
        yield "dark", page

    def test_the_names_under_the_bucket_mix_can_be_read(self):
        for theme, page in self.in_both_themes():
            texts = page.evaluate(LEGEND)
            self.assertEqual(list(texts), ["Current · 2", "Under Eviction · 1", "Formers · 2"])
            self.assert_readable(theme, texts)

    def test_the_amounts_written_on_the_charts_can_be_read(self):
        for theme, page in self.in_both_themes():
            for chart in ("chart-balhist", "chart-latehist", "chart-bucket"):
                self.assert_readable(theme, page.evaluate(WRITTEN, chart))


if __name__ == "__main__":
    unittest.main()
