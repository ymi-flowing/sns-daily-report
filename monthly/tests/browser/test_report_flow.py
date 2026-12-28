"""A draft from start to end in the browser, against the real functions and the imitation of GitHub.

The page comes with its Content-Security-Policy, so this also shows that notes, downloads and the
Excel and PDF exports work under it. All data is made up.
"""
import io
import unittest
import zipfile

import openpyxl

from monthly.tests.browser import samples
from monthly.tests.browser.base import PROP
from monthly.tests.browser.site_base import WithReport

HVAC = "6500-0020"
NOTE = "Compressor and two capacitors"


class ReportFlowTest(WithReport):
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
        page = self.signed_in()
        said = []
        page.context.on("console", lambda message: said.append(message.text))
        answer = page.goto(f"{self.site}/api/monthly_report?run={run}")
        self.assertIn("default-src 'none'", answer.headers["content-security-policy"])
        self.assertEqual(answer.headers["content-encoding"], "gzip")

        self.open_note(page)
        page.click("#note-edit")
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
        page = self.signed_in()
        page.goto(f"{self.site}/api/monthly_report?run={run}")
        self.open_note(page)
        page.click("#note-edit")
        page.fill("#note-text", NOTE)
        page.click("#note-save")
        page.wait_for_selector("#note-status:has-text('Saved')")
        page.click("[data-do=close-account]")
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
