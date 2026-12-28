"""The Excel and PDF files the page makes."""
import re
import unittest
import zlib

import openpyxl

from .base import PROP, BrowserTest, built, make_state, samples, temp_folder, with_state

SNAPSHOT = "as of Oct 25, 2026"  # the day in the Delinquency export's "Printed" line
GAP = "CapEx for July and August is not known yet, so this return is too high."  # no Cash Flow Statement of those months
SHEETS = ["Summary", "T12", "Budget vs Actual", "Cash Flow", "Delinquency", "Chart data"]
# Keeps the color in the corner of every picture that goes into the PDF, and how many of its dots have the color of a filled bar.
WATCH_PICTURES = """window.corners=[]; window.filled=[]; const real=HTMLCanvasElement.prototype.toDataURL; HTMLCanvasElement.prototype.toDataURL=function(...a){
  if(a[0]==="image/jpeg"){ const d=this.getContext("2d").getImageData(0,0,this.width,this.height).data; let n=0;
    for(let i=0;i<d.length;i+=4)if(d[i]===8&&d[i+1]===145&&d[i+2]===178)n++; filled.push(n); corners.push([d[0],d[1],d[2]]); } return real.apply(this,a); };"""


def pdf_text(data):
    """The text commands of a PDF whose streams are compressed."""
    out = b""
    for stream in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", data, re.S):
        try:
            out += zlib.decompress(stream)
        except zlib.error:
            pass
    return out.decode("latin-1")


class ExportTest(BrowserTest):
    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_folder(cls)
        cls.files = samples.make_reports(cls.tmp / "in", PROP.name, heading=True)
        cls.state = make_state(cls.tmp, notes={"6500-0020": "=1+1 is a note"})
        cls.html = built(cls.tmp, cls.files.values(), cls.state)

    def export(self, page, item):
        page.click("#download")
        with page.expect_download(timeout=45000) as got:
            page.click(f"#download-menu >> text={item}")
        target = self.tmp / got.value.suggested_filename
        got.value.save_as(target)
        return target

    def test_excel(self):
        for page in (self.open_served(self.html), self.open_file(with_state(self.html, {**self.state, "mode": "view"}), self.tmp)):
            path = self.export(page, "Report (Excel)")
            self.assertEqual(path.name, f"{PROP.name} - Report {samples.MONTH}.xlsx")
            wb = openpyxl.load_workbook(path)
            self.assertEqual(wb.sheetnames, SHEETS)
            t12 = {row[1].value: row for row in wb["T12"].iter_rows()}
            lines = {label: amounts for label, amounts, _ in samples.lines()}
            self.assertAlmostEqual(t12["NET INCOME"][13].value, lines["NET INCOME"][-1], places=2)
            self.assertEqual(t12["HVAC Supplies/Repairs"][15].value, "=1+1 is a note")
            self.assertEqual(t12["HVAC Supplies/Repairs"][15].data_type, "s")
            self.assertIn("Carpet Cleaning x 3 ($360)", t12["Carpet Cleaning"][15].value)
            residents = [r for r in wb["Delinquency"].iter_rows(values_only=True) if r[2] and str(r[2]).startswith("Example Resident")]
            self.assertEqual(len(residents), len(samples.RESIDENTS))
            self.assertIn(SNAPSHOT, wb["Delinquency"]["A5"].value)
            self.assertTrue(any(SNAPSHOT in str(r[0]) for r in wb["Summary"].iter_rows(values_only=True)))
            budget = [r[1] for r in wb["Budget vs Actual"].iter_rows(values_only=True)]
            self.assertEqual(budget[budget.index("Q3.2026, actual") + 1], GAP)
            capex = [r[0] for r in wb["Cash Flow"].iter_rows(values_only=True) if str(r[0]).startswith("1750")]
            self.assertEqual(capex, sorted({c for c, *_ in samples.INVESTING} | {c for c, *_ in samples.CAPEX_BUDGET}))

    def test_pdf(self):
        page = self.open_served(self.html, init=WATCH_PICTURES, storage={"monthly-theme": "dark"})
        path = self.export(page, "Report (PDF)")
        self.assertEqual(path.name, f"{PROP.name} - Report {samples.MONTH}.pdf")
        data = path.read_bytes()
        pages = re.findall(rb"/Type\s*/Page\b", data)
        self.assertGreaterEqual(len(pages), 6)
        self.assertEqual({tuple(float(n) for n in m.split()) for m in re.findall(rb"/MediaBox\s*\[([^\]]+)\]", data)}, {(0, 0, 792, 612)})
        text = pdf_text(data)
        self.assertIn(SNAPSHOT, text)
        titles = re.findall(r"\((Summary|T12|Budget vs\. Actual|Cash Flow|Delinquency|Charts) ", text)
        self.assertEqual(len(titles), len(pages))
        self.assertGreater(page.evaluate("filled")[titles.index("Cash Flow")], 500)  # the bars of the CapEx used
        corners = page.evaluate("corners")
        self.assertEqual(len(corners), len(pages))
        self.assertTrue(all(min(c) > 200 for c in corners), corners)
        self.assertTrue(page.evaluate("document.documentElement.classList.contains('dark')"))
        self.assertEqual(page.locator("iframe").count(), 0)

    def test_pdf_holds_whole_tables_with_every_row(self):
        """Looks at what is photographed for the PDF, with a stand-in for the library that takes the pictures."""
        page = self.open_served(self.html, width=390, init="""window.shots=[]; window.html2canvas=async(el,o)=>{ const box=el.getBoundingClientRect();
            shots.push({cut:[...el.querySelectorAll("table")].filter(t=>t.getBoundingClientRect().right>t.parentElement.getBoundingClientRect().right+1).length, hidden:[...el.querySelectorAll("tr[hidden]:not(.none)")].length,
              accounts:el.querySelectorAll("tr.acc").length, remarks:[...el.querySelectorAll("tr.remark")].map(r=>r.innerText.trim()), notes:[...el.querySelectorAll(".note span:first-child")].filter(n=>n.scrollWidth>n.clientWidth).length});
            const c=document.createElement("canvas"); c.width=box.width*o.scale; c.height=box.height*o.scale; return c; };""")
        self.export(page, "Report (PDF)")
        shots = page.evaluate("shots")
        self.assertEqual(len(shots), 6)
        for shot in shots:
            self.assertEqual((shot["cut"], shot["hidden"], shot["notes"]), (0, 0, 0))
        accounts = sum(len(group[2]) for group in samples.INCOME + samples.EXPENSE + samples.NONOP)
        self.assertEqual(shots[1]["accounts"], accounts - 1)  # Rent is part of Gross Potential Rent
        self.assertEqual(shots[2]["accounts"], accounts)
        self.assertEqual(shots[2]["remarks"], [GAP, GAP])

    def test_libraries_are_only_loaded_when_needed(self):
        page = self.open_served(self.html)
        self.assertEqual(page.locator("script[src],link[href]").count(), 0)
        self.export(page, "Report (Excel)")
        self.assertEqual(page.locator("script[src]").evaluate_all("all=>all.map(s=>[s.integrity.slice(0,7),s.crossOrigin])"), [["sha512-", "anonymous"]])

    def test_a_library_that_does_not_load_is_said(self):
        page = self.open_served(self.html, blocked=("https://cdnjs.cloudflare.com/",))
        for item in ("Report (Excel)", "Report (PDF)"):
            page.click("#download")
            page.click(f"#download-menu >> text={item}")
            page.wait_for_function("document.querySelector('#message').textContent.includes('internet connection')")
        self.assertTrue(page.is_enabled("#download"))


if __name__ == "__main__":
    unittest.main()
