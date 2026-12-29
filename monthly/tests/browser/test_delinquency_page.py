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
    resident(residents="Cara Current", total="$100.00", previousBalance="$150.00", netChange="-$50.00", notes="3DN sent"),
    resident(residents="Nils Notice", unit="102", status="NTV", statusLabel="Notice to Vacate", total="$50.00"),
    resident(residents="Uma Eviction", unit="103", status="UE", statusLabel="Under Eviction", total="$1,000.00", previousBalance="$400.00",
             netChange="$600.00", timesLate="7", moveOutDate="01/31/27", notes="Filed 11/16.\nCourt <b>1/12</b>"),
    resident(residents="Evan Evicted", unit="104", status="E", statusLabel="E", total="$3,818.30"),
    resident(residents="Fred Former", unit="105", status="F", statusLabel="Former", total="$200.00", property="49th St Apartments"),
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

    def open(self, query="", signed_in=True, zone="America/Sao_Paulo"):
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

    # ---- published
    def test_the_page_is_the_dashboard(self):
        for query in ("", "?preview"):  # the second is the address it had before it was published
            with self.subTest(query):
                page = self.loaded(query=query)
                self.assertTrue(page.is_visible("#roster-table"))
                self.assertNotIn("In Development", page.content())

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
                page.click("#toggle-no3dn")
                self.assertEqual(page.inner_text("#roster-count"), "(4)")
                page.click("#toggle-no3dn")
                self.assertEqual(page.inner_text("#roster-count"), "(5)")
                page.click("#toggle-group")
                self.assertEqual(page.locator("tr.group-row").count(), 2)
                page.click("#toggle-group")
                self.assertEqual(page.locator("tr.group-row").count(), 0)
            self.refresh(page)

    def test_refreshing_keeps_the_chosen_filters_and_shows_the_new_rows(self):
        page = self.loaded()
        page.click("#filter-status .multi-trigger")
        page.check("#filter-status input[value='Under Eviction']")
        self.sheet.tabs = tabs([*PEOPLE, resident(residents="Newt New", unit="107", status="UE")])
        self.refresh(page)
        self.assertEqual(page.inner_text("#roster-count"), "(2)")
        self.assertTrue(page.is_checked("#filter-status input[value='Under Eviction']"))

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
    def test_the_totals(self):
        page = self.loaded()
        shown = {name: page.inner_text(f"#kpi-{name}") for name in ("total", "current", "ue", "formers")}
        self.assertEqual(shown, {"total": "$5,168.30", "current": "$150.00", "ue": "$1,000.00", "formers": "$4,018.30"})
        self.assertEqual(page.inner_text("#kpi-formers-sub"), "2 residents")

    def test_a_status_goes_by_the_sheets_own_name_and_everyone_is_in_a_group(self):
        given = {"C": "Current", "NTV": "Notice to Vacate", "PR": "Pre-Rent", "P": "Applicant", "X": "X", "NEW": "Something New", "UE": "Under Eviction", "E": "E", "F": "Former"}
        self.sheet.tabs = tabs([resident(residents=f"Person {code}", status=code, statusLabel=name) for code, name in given.items()])
        page = self.loaded()
        page.click("#roster-table thead button:has-text('Status')")
        shown = dict(row.locator("td").all_inner_texts()[3:1:-1] for row in page.locator("#roster-table tr[data-idx]").all())
        self.assertEqual(shown, {f"Person {code}": name for code, name in given.items()})
        self.assertEqual(self.names(page), [f"Person {code}" for code in ("C", "NTV", "PR", "P", "X", "NEW", "UE", "E", "F")])
        self.assertEqual([page.inner_text(f"#kpi-{name}-sub") for name in ("total", "current", "ue", "formers")],
                         ["9 residents", "6 residents", "1 residents", "2 residents"])
        self.assertEqual(self.offered(page, "status"), ["Current", "Notice to Vacate", "Pre-Rent", "Applicant", "X", "Something New", "Under Eviction", "Formers", "E"])
        self.choose(page, "status", "P")
        self.assertEqual((self.names(page), self.chosen(page, "status")), (["Person P"], "Applicant"))
        self.click_row(page, "Person P")
        self.assertIn("Applicant", page.inner_text("#resident-panel"))

    def test_no_collection_rate_until_there_are_payments(self):
        page = self.loaded()
        for gone in ("Collection Rate", "Charges vs Collected", "chart-cash", "kpi-cr"):
            self.assertNotIn(gone, page.content())
        self.assertEqual(page.locator(".kpi-card").count(), 6)
        self.assertEqual(sorted(page.evaluate("Object.keys(STATE.charts)")),
                         ["chart-balhist", "chart-bucket", "chart-latehist", "chart-property", "chart-top10"])

    # ---- the table
    def names(self, page, table="#roster-table"):
        return page.locator(f"{table} tr[data-idx] td:nth-child(4)").all_inner_texts()

    def click_row(self, page, name, table="#roster-table"):
        page.click(f"{table} tr[data-idx]:has-text('{name}')")

    def test_the_columns_and_their_order(self):
        page = self.loaded()
        heads = [text.strip(" ▼▲").lower() for text in page.locator("#roster-table thead th").all_inner_texts()]
        self.assertEqual(heads, ["property", "unit", "status", "resident", "balance", "previous", "change", "move out", "notes"])
        rows = {cells[3]: cells for cells in (row.locator("td").all_inner_texts() for row in page.locator("#roster-table tr[data-idx]").all())}
        self.assertEqual(rows["Uma Eviction"], ["AP", "103", "Under Eviction", "Uma Eviction", "$1,000.00", "$400.00", "▲ $600.00", "01/31/27", "Filed 11/16. Court <b>1/12</b>"])
        self.assertEqual({name: cells[2] for name, cells in rows.items() if name != "Uma Eviction"},
                         {"Cara Current": "Current", "Nils Notice": "Notice to Vacate", "Evan Evicted": "E", "Fred Former": "Former"})
        self.assertEqual(rows["Cara Current"][4:8], ["$100.00", "$150.00", "▼ $50.00", "—"])
        self.assertEqual(rows["Fred Former"][0], "49thStr")

    def test_the_totals_under_the_table(self):
        self.assertEqual([text for text in self.loaded().locator("#roster-table tfoot td").all_inner_texts() if text],
                         ["TOTAL", "5 residents", "$5,168.30", "$550.00", "▲ $550.00"])

    def test_sorting_by_any_column_but_the_notes(self):
        page = self.loaded()
        self.assertEqual(self.names(page)[0], "Evan Evicted")
        for head, first in (("Unit", "Cara Current"), ("Unit", "Fred Former"), ("Resident", "Cara Current"), ("Change", "Uma Eviction"), ("Move out", "Uma Eviction"),
                            ("Status", "Cara Current"), ("Status", "Fred Former")):
            page.click(f"#roster-table thead button:has-text('{head}')")
            self.assertEqual(self.names(page)[0], first, head)
        self.assertEqual(page.locator("#roster-table thead button").count(), 8)

    # ---- the side popup
    def test_a_click_on_a_line_shows_everything_about_the_resident(self):
        page = self.loaded()
        self.assertFalse(page.is_visible("#resident-panel"))
        page.hover("#roster-table tr[data-idx]:has-text('Uma Eviction')")
        self.assertFalse(page.is_visible("#resident-panel"))
        self.click_row(page, "Uma Eviction")
        text = page.inner_text("#resident-panel")
        for shown in ("Uma Eviction", "Under Eviction", "Arbor Place Apartments", "103", "$1,000.00", "$400.00", "▲ $600.00", "(555) 010-0000",
                      "7", "01/01/26", "12/31/26", "01/31/27", "No 3DN", "Filed 11/16.\nCourt <b>1/12</b>"):
            self.assertIn(shown, text)
        self.assertEqual(page.get_attribute("#resident-panel a", "href"), "tel:5550100000")
        self.assertEqual(page.locator("tr.selected").all_inner_texts()[0].split("\t")[3].strip(), "Uma Eviction")

    def test_the_popup_follows_the_clicked_line_and_closes(self):
        page = self.loaded()
        for close in (lambda: page.keyboard.press("Escape"), lambda: page.click("#resident-panel [aria-label=Close]"), lambda: page.click("h1")):
            self.click_row(page, "Uma Eviction")
            self.click_row(page, "Cara Current")
            self.assertIn("Cara Current", page.inner_text("#resident-panel"))
            self.assertNotIn("Uma", page.inner_text("#resident-panel"))
            close()
            page.wait_for_selector("#resident-panel", state="hidden")
            self.assertEqual(page.locator("tr.selected").count(), 0)

    def test_the_popup_opens_from_the_keyboard(self):
        page = self.loaded()
        page.focus("#roster-table tr[data-idx]:has-text('Uma Eviction')")
        page.keyboard.press("Enter")
        self.assertTrue(page.is_visible("#resident-panel"))
        page.keyboard.press("Escape")
        self.assertIn("Uma Eviction", page.evaluate("document.activeElement.innerText"))

    # ---- the filters
    def choose(self, page, name, *values):
        page.click(f"#filter-{name} .multi-trigger")
        for value in values:
            page.click(f"#filter-{name} label:has(input[value='{value}'])")
        page.keyboard.press("Escape")
        self.assertFalse(page.is_visible(f"#filter-{name} .multi-panel"))

    def offered(self, page, name):
        return [text.strip() for text in page.locator(f"#filter-{name} .multi-item").all_text_contents()]

    def chosen(self, page, name):
        return page.inner_text(f"#filter-{name} .multi-trigger .value")

    def test_the_dropdowns_are_on_top_and_the_search_with_the_checkboxes_under_them(self):
        page = self.loaded()
        self.assertEqual([text.split("\n")[0].lower() for text in page.locator(".multi-trigger").all_inner_texts()], ["region", "property", "status", "balance"])
        box = {name: page.locator(name).bounding_box() for name in ("#filter-region", "#filter-balband", "#search", "#toggle-no3dn", "#toggle-group", "#reset-filters")}
        middle = {name: at["y"] + at["height"] / 2 for name, at in box.items()}
        self.assertAlmostEqual(middle["#filter-region"], middle["#filter-balband"], delta=1)
        self.assertGreater(box["#search"]["y"], box["#filter-region"]["y"] + box["#filter-region"]["height"])
        for beside in ("#toggle-no3dn", "#toggle-group", "#reset-filters"):
            self.assertAlmostEqual(middle["#search"], middle[beside], delta=1)
        self.assertLess(box["#search"]["x"], box["#toggle-no3dn"]["x"])

    def test_the_region_filter_also_shortens_the_list_of_properties(self):
        page = self.loaded()
        self.assertEqual(self.offered(page, "region"), ["Jacksonville", "Tampa"])
        self.assertEqual(self.offered(page, "property"), ["49thStr — 49th St Apartments", "AP — Arbor Place Apartments"])
        self.choose(page, "property", "Arbor Place Apartments")
        self.choose(page, "region", "Tampa")
        self.assertEqual((self.names(page), self.offered(page, "property")), (["Fred Former"], ["49thStr — 49th St Apartments"]))
        self.assertEqual((self.chosen(page, "region"), self.chosen(page, "property")), ("Tampa", "All"))
        self.refresh(page)
        self.assertEqual((self.names(page), self.offered(page, "property")), (["Fred Former"], ["49thStr — 49th St Apartments"]))
        page.click("#reset-filters")
        self.assertEqual((len(self.names(page)), len(self.offered(page, "property")), self.chosen(page, "region")), (5, 2, "All"))

    def test_one_status_filter_for_the_groups_and_what_is_in_them(self):
        page = self.loaded()
        self.assertEqual(self.offered(page, "status"), ["Current", "Notice to Vacate", "Under Eviction", "Formers", "E"])
        for values, found, said in ((["Current"], ["Cara Current", "Nils Notice"], "Current"), (["NTV"], ["Nils Notice"], "Notice to Vacate"),
                                    (["Under Eviction", "E"], ["Evan Evicted", "Uma Eviction"], "Under Eviction, E")):
            with self.subTest(values):
                self.choose(page, "status", *values)
                self.assertEqual((self.names(page), self.chosen(page, "status")), (found, said))
                page.click("#reset-filters")

    def test_the_word_bucket_is_gone(self):
        self.assertNotIn("bucket", self.loaded().inner_text("body").lower())

    def test_reset_waits_until_there_is_something_to_reset(self):
        page = self.loaded()
        self.assertTrue(page.is_disabled("#reset-filters"))
        page.click("#toggle-no3dn")
        self.assertFalse(page.is_disabled("#reset-filters"))
        page.click("#reset-filters")
        self.assertTrue(page.is_disabled("#reset-filters"))

    # ---- search and No 3DN
    def test_searching_a_resident_or_a_unit(self):
        page = self.loaded()
        for typed, found in (("uma", ["Uma Eviction"]), ("105", ["Fred Former"]), ("  EV 10 ", ["Evan Evicted", "Uma Eviction"]), ("arbor", [])):
            page.fill("#search", typed)
            page.wait_for_function("typed => STATE.filters.search === typed", arg=typed)
            self.assertEqual(self.names(page), found, typed)
        self.assertEqual(page.inner_text("#kpi-total"), "$0.00")
        page.click("#reset-filters")
        self.assertEqual((page.input_value("#search"), len(self.names(page))), ("", 5))

    def test_no_3dn_is_said_of_the_notes_only(self):
        notes = {"none": "", "sent": "3DN sent 12/5", "stuck": "owes 1056" + "3DN: 12/5", "spaced": "3 DN 12/5", "typo": "3ND posted 12/16", "words": "gave three day notice",
                 "days": "will pay in 13 days", "number": "unit 3D"}
        self.sheet.tabs = tabs([resident(residents=name, notes=text) for name, text in notes.items()])
        page = self.loaded()
        page.click("#toggle-no3dn")
        self.assertEqual(sorted(self.names(page)), ["days", "none", "number"])

    # ---- the charts
    def click_chart(self, page, chart, index, dataset=0):
        page.evaluate("""([id, index, datasetIndex]) => { const chart = STATE.charts[id];
            chart.config.options.onClick({x: 200, y: 50, native: null}, [{index, datasetIndex}], chart); }""", [chart, index, dataset])

    def test_a_chart_opens_a_table_and_does_not_filter_the_report(self):
        page = self.loaded()
        for chart, index, dataset, title, found in (
                ("chart-property", 0, 1, "AP · Under Eviction", ["Uma Eviction"]),
                ("chart-bucket", 2, 0, "Formers", ["Evan Evicted", "Fred Former"]),
                ("chart-balhist", 1, 0, "Balance $100–500", ["Fred Former", "Cara Current"]),
                ("chart-latehist", 3, 0, "Late 6–10 times", ["Uma Eviction"])):
            with self.subTest(chart):
                self.click_chart(page, chart, index, dataset)
                self.assertEqual(page.inner_text("#drill-title"), title)
                self.assertEqual(self.names(page, "#drill-table"), found)
                self.assertEqual(page.locator("#drill-table thead th").count(), 9)
                self.assertEqual((page.inner_text("#roster-count"), page.inner_text("#kpi-total")), ("(5)", "$5,168.30"))
                page.keyboard.press("Escape")
                self.assertFalse(page.is_visible("#drill-modal"))

    def test_the_name_of_a_property_on_its_chart_opens_all_its_residents(self):
        page = self.loaded()
        page.evaluate("""() => { const chart = STATE.charts['chart-property'];
            Object.assign(chart, {chartArea: {left: 100, top: 20, bottom: 300}, scales: {y: {getValueForPixel: () => 0}}});
            const event = {type: 'click', x: 40, y: 50, native: {target: document.body}};
            chart.config.plugins[0].afterEvent(chart, {event: {...event, y: 10}});  // beside the legend: nothing
            if (STATE.drill) throw new Error('opened too soon');
            chart.config.plugins[0].afterEvent(chart, {event}); }""")
        self.assertEqual((page.inner_text("#drill-title"), len(self.names(page, "#drill-table"))), ("AP", 4))

    def test_a_table_of_a_chart_keeps_the_filters_and_sorts_by_itself(self):
        page = self.loaded()
        page.click("#toggle-no3dn")
        self.click_chart(page, "chart-bucket", 0)
        self.assertEqual(self.names(page, "#drill-table"), ["Nils Notice"])
        page.keyboard.press("Escape")
        self.click_chart(page, "chart-bucket", 2)
        page.click("#drill-table thead button:has-text('Balance')")
        self.assertEqual(self.names(page, "#drill-table"), ["Fred Former", "Evan Evicted"])
        self.assertEqual(self.names(page)[0], "Evan Evicted")

    def test_a_line_of_a_charts_table_opens_the_side_popup_over_it(self):
        page = self.loaded()
        self.click_chart(page, "chart-bucket", 1)
        self.click_row(page, "Uma Eviction", "#drill-table")
        self.assertIn("Uma Eviction", page.inner_text("#resident-panel"))
        page.click("#resident-panel h2")  # it is on top: a click reaches it
        page.keyboard.press("Escape")
        self.assertEqual((page.is_visible("#resident-panel"), page.is_visible("#drill-modal")), (False, True))
        page.keyboard.press("Escape")
        self.assertFalse(page.is_visible("#drill-modal"))

    def test_the_page_behind_a_charts_table_is_blurred(self):
        page = self.loaded()
        self.click_chart(page, "chart-bucket", 0)
        self.assertIn("blur(", page.evaluate("getComputedStyle(document.getElementById('drill-modal')).backdropFilter"))

    def test_a_bar_of_the_top_ten_opens_its_resident(self):
        page = self.loaded()
        self.click_chart(page, "chart-top10", 1)
        self.assertIn("Uma Eviction", page.inner_text("#resident-panel"))
        self.assertFalse(page.is_visible("#drill-modal"))

    def test_the_balance_bars_say_their_part_of_all_residents(self):
        texts = list(self.loaded().evaluate(WRITTEN, "chart-balhist"))
        self.assertEqual([text for text in texts if "%" in text], ["20%", "40%"])  # one resident of five, or two

    def test_only_the_right_end_of_a_propertys_bar_is_round(self):
        # AP owes in all three parts, or in two of them without its formers; 49thStr in the last one only
        rounded = """() => STATE.charts['chart-property'].data.datasets.map(part => part.borderRadius.map(r => r && `${r.topLeft},${r.topRight},${r.bottomRight},${r.bottomLeft}`))"""
        page = self.loaded()
        self.assertEqual(page.evaluate(rounded), [[0, 0], [0, 0], ["0,4,4,0", "0,4,4,0"]])
        self.choose(page, "status", "Current", "Under Eviction")
        self.assertEqual(page.evaluate(rounded), [[0], ["0,4,4,0"], [0]])

    def test_the_properties_go_by_their_codes_on_the_chart(self):
        self.assertEqual(self.loaded().evaluate("STATE.charts['chart-property'].data.labels"), ["AP", "49thStr"])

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
