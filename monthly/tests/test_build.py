"""Run with:  python -m unittest discover -s monthly/tests -v

Builds a report from made-up sample files (monthly/tests/make_sample_data.py) and checks that
every file is recognised, nothing required is missing, the data is embedded in the page,
and the key figures read from each report match what was written.
"""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import build_report  # noqa: E402
import make_sample_data  # noqa: E402


class BuildReportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.expected = make_sample_data.make(cls.tmp / "in")
        cls.out = cls.tmp / "report.html"
        cls.res = build_report.build([str(cls.tmp / "in")], str(cls.out), quiet=True)
        cls.html = cls.out.read_text(encoding="utf-8")

    def test_detects_every_file(self):
        kinds = {}
        for f in sorted((self.tmp / "in").iterdir()):
            wb = build_report.read_xlsx(f)
            kinds[f.name] = [build_report.detect(s["rows"]) for s in wb["sheets"]]
        self.assertEqual(kinds["Trailing P&L.xlsx"], ["t12"])
        self.assertEqual(kinds["Budget Variance.xlsx"], ["bv"])
        self.assertEqual(kinds["Cash Flow Statement.xlsx"], ["cfs"])
        self.assertEqual(kinds["Delinquency.xlsx"], ["dq"])
        self.assertEqual(kinds["General Ledger By Property.xlsx"], ["gl"])
        self.assertEqual(kinds["EQ Unit.xlsx"], ["propbook"])
        self.assertEqual(kinds["Capex Budget - Data.xlsx"], ["capexbudget"])

    def test_nothing_required_missing(self):
        self.assertEqual(self.res["missing"], [])

    def test_missing_is_reported(self):
        out = self.tmp / "partial.html"
        res = build_report.build([str(self.tmp / "in" / "Cash Flow Statement.xlsx")], str(out), quiet=True)
        self.assertEqual(len(res["missing"]), 3)

    def test_page_is_complete_document_with_embedded_data(self):
        self.assertTrue(self.html.startswith("<!doctype html>"))
        m = re.search(r'<script id="embedded-data" type="application/json">(.*?)</script>', self.html, re.S)
        self.assertIsNotNone(m)
        data = json.loads(m.group(1).replace("<\\/", "</"))
        self.assertEqual(len(data["workbooks"]), 7)
        self.assertTrue(data["reset"])
        # dates travel as {"__date": ...}
        self.assertIn('"__date":"2026-09-15"', m.group(1))
        # the page's own engine is present
        for fn in ("function parseT12", "function processWorkbooks", "function wbFromEmbedded", "function exportPdf"):
            self.assertIn(fn, self.html)

    def test_key_figures(self):
        fig = {f["kind"]: f for f in self.res["figures"]}
        for k in ("total_income", "net_operating_income", "net_income", "net_income_12mo"):
            self.assertAlmostEqual(fig["t12"][k], self.expected["t12"][k], places=2)
        self.assertAlmostEqual(fig["bv"]["net_income_budget"], self.expected["bv"]["net_income_budget"], places=2)
        self.assertEqual(fig["dq"]["accounts"], self.expected["dq"]["accounts"])
        self.assertAlmostEqual(fig["dq"]["total"], self.expected["dq"]["total"], places=2)
        for k, v in self.expected["cfs"].items():
            self.assertAlmostEqual(fig["cfs"][k], v, places=2)


if __name__ == "__main__":
    unittest.main()
