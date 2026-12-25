"""A draft from start to end in the browser, against the real functions and the imitation of GitHub.

The page comes with its Content-Security-Policy, so this also shows that notes, downloads and the
Excel and PDF exports work under it. All data is made up.
"""
import io
import json
import os
import time
import unittest
import zipfile
from unittest import mock

import openpyxl

from monthly import runs
from monthly.build_report import read_xlsx
from monthly.tests.browser import samples
from monthly.tests.browser.base import AT, CDN, PROP, BrowserTest, built, make_state, temp_folder
from monthly.tests.fake_github import FakeGitHub
from monthly.tests.web_base import WebTest, cookie_at, load_function
from monthly.web import MonthlyHandler

HVAC = "6500-0020"
NOTE = "Compressor and two capacitors"


def app():
    """One server for the functions, as the site has: the page calls them on its own address."""
    functions = {name: load_function(f"monthly_{name}") for name in ("report", "notes", "final")}

    def function(request):
        return functions[request.path.split("?")[0].removeprefix("/api/monthly_")]

    class App(MonthlyHandler):
        def get(self, query):
            return function(self).get(self, query)

        def post(self, body):
            return function(self).post(self, body)

    return App


class ReportFlowTest(BrowserTest, WebTest):
    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_folder(cls)
        cls.files = samples.make_reports(cls.tmp / "in", PROP.name)
        make_state(cls.tmp)  # writes the made-up setup files
        cls.setup_files = {"eq-unit": "eq.xlsx", f"capex-budget-{samples.MONTH[:4]}": "capex.xlsx"}

    def setUp(self):
        BrowserTest.setUp(self)
        WebTest.setUp(self)
        self.fake = FakeGitHub()
        self.addCleanup(self.fake.close)
        self.patch(mock.patch.dict(os.environ, {"GITHUB_TOKEN": self.fake.token, "GITHUB_API_URL": self.fake.url}))
        self.site = f"http://127.0.0.1:{self.serve(app())}"

    def _serve(self, route, html):
        url = route.request.url
        if url.startswith((self.site + "/", "blob:", "data:")):
            return route.continue_()
        if url.startswith(CDN):
            return self._library(route)
        self.outside.append(url)
        return route.abort()

    def draft_on_github(self) -> int:
        """A run that is over, with the report as the run builds it, and the setup files on the data branch."""
        setups = {f"setup/{name}.json": json.dumps({"at": AT, "file": file, "workbook": read_xlsx(self.tmp / file)}).encode()
                  for name, file in self.setup_files.items()}
        self.fake.push(setups, "monthly-data")
        run = self.fake.add_run(PROP.code, samples.MONTH)
        self.fake.finish(run)
        blank = {"mode": "view", "property": {"code": PROP.code, "name": PROP.name, "region": PROP.region,
                                              "eqName": PROP.eq_name, "capexColumn": PROP.capex_column},
                 "month": samples.MONTH, "run": str(run), "warnings": [], "notes": {}, "settings": {},
                 "capexHistory": {}, "eq": None, "capex": None}
        meta = {"code": PROP.code, "month": samples.MONTH, "run": str(run), "warnings": [], "capex": {"1750-0010": 2100}, "built_at": AT,
                "figures": {"noi": 1000, "net_income": 500, "occupancy": 0.9, "delinquency": 40}}
        saved = {"report.html": built(self.tmp, self.files.values(), blank).encode(), "meta.json": json.dumps(meta).encode()}
        saved.update({f"source/{kind}.xlsx": path.read_bytes() for kind, path in self.files.items()})
        self.fake.attach_draft(run, saved)
        return run

    def download(self, page, item):
        page.click("#download")
        with page.expect_download(timeout=45000) as got:
            page.click(f"#download-menu >> text={item}")
        target = self.tmp / got.value.suggested_filename
        got.value.save_as(target)
        return target.name, target.read_bytes()

    def open_note(self, page):
        page.click('#tabs [data-tab="t12"]')
        row = page.locator(f'tr:has([data-note-cell="{HVAC}"])')
        if not row.is_visible():
            page.click("[data-do=expand]")
        row.hover()
        row.locator("[data-note-cell] button").click()

    def test_open_a_draft_save_a_note_reload_and_download(self):
        run = self.draft_on_github()
        page = self.new_page()
        said = []
        page.context.on("console", lambda message: said.append(message.text))
        page.context.add_cookies([{"name": "monthly_session", "value": cookie_at(time.time()).split("=", 1)[1],
                                   "url": self.site}])
        answer = page.goto(f"{self.site}/api/monthly_report?run={run}")
        self.assertIn("default-src 'none'", answer.headers["content-security-policy"])
        self.assertEqual(answer.headers["content-encoding"], "gzip")

        self.open_note(page)
        page.fill("#note-text", NOTE)
        page.click("#note-save")
        page.wait_for_selector("#note-status:has-text('Saved')")  # wait_for_function needs eval, which is not allowed
        self.assertFalse(page.is_visible("#outdated"))
        page.reload()
        page.wait_for_selector("#view > *")
        self.assertIn(NOTE, page.inner_text(f'[data-note-cell="{HVAC}"]'))

        name, view = self.download(page, "Report (HTML)")
        self.assertEqual(name, f"{PROP.name} - {samples.MONTH} - Report.html")
        self.assertIn(b'"mode":"view"', view)
        self.assertIn(NOTE.encode(), view)
        name, data = self.download(page, "Everything (.zip)")
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertEqual(archive.read(f"{PROP.name} - {samples.MONTH} - T12.xlsx"), self.files["t12"].read_bytes())
        self.assertEqual(self.download(page, "Delinquency")[1], self.files["dq"].read_bytes())
        self.assertTrue(openpyxl.load_workbook(io.BytesIO(self.download(page, "Report (Excel)")[1])).sheetnames)
        self.assertTrue(self.download(page, "Report (PDF)")[1].startswith(b"%PDF"))
        self.assertEqual([line for line in said if "Content Security Policy" in line], [])

        # only the three libraries themselves may be loaded from cdnjs
        self.assertEqual(page.evaluate("""new Promise(done=>{ const s=document.createElement('script');
            s.src='https://cdnjs.cloudflare.com/ajax/libs/jquery/3.7.1/jquery.min.js';
            s.onload=()=>done('loaded'); s.onerror=()=>done('refused'); document.head.append(s); })"""), "refused")
        # the policy is in force: the page cannot call an address of another site
        self.assertEqual(page.evaluate("fetch('https://example.com/').then(()=>'sent',()=>'refused')"), "refused")
        self.assertIn("Content Security Policy", " ".join(said))

    def test_mark_a_draft_final_and_open_it_again(self):
        run = self.draft_on_github()
        page = self.new_page()
        page.context.add_cookies([{"name": "monthly_session", "value": cookie_at(time.time()).split("=", 1)[1],
                                   "url": self.site}])
        page.goto(f"{self.site}/api/monthly_report?run={run}")
        self.open_note(page)
        page.fill("#note-text", NOTE)
        page.click("#note-save")
        page.wait_for_selector("#note-status:has-text('Saved')")
        page.click("[data-do=close-side]")
        page.click("#mark-final")
        page.fill("#final-name", "<b>Dana</b>")
        page.click("#final-save")
        page.wait_for_selector("#meta .chip.good")

        page.goto(f"{self.site}/api/monthly_report?final={PROP.code}/{samples.MONTH}/v1")
        page.wait_for_selector("#view > *")
        self.assertRegex(page.inner_text("#meta .chip.good"), r"^Final v1, by <b>Dana</b>, [A-Z][a-z]{2} \d{1,2}, 20\d\d$")
        self.assertEqual(page.locator("#mark-final").count(), 0)
        self.open_note(page)
        self.assertEqual((page.input_value("#note-text"), page.is_editable("#note-text")), (NOTE, False))
        self.assertEqual(page.locator("#note-save").count(), 0)
        self.assertIn("This report is final, so notes can't be changed.", page.inner_text("body"))


if __name__ == "__main__":
    unittest.main()
