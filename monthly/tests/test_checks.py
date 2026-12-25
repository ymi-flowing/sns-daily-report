"""Checks on the five downloaded files, run on made-up exports in both ResMan styles."""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import make_sample_data  # noqa: E402
from monthly.build_report import key_figures, read_xlsx  # noqa: E402
from monthly.checks import CheckError, capex_by_account, check_files, report_month  # noqa: E402
from monthly.properties import load_properties  # noqa: E402

PROP = load_properties()["49thStr"]
OTHER = "The Vista At Winter Park"
FILES = {"t12": "Trailing P&L.xlsx", "bv": "Budget Variance.xlsx", "cfs": "Cash Flow Statement.xlsx",
         "dq": "Delinquency.xlsx", "gl": "General Ledger By Property.xlsx"}


class ChecksTest(unittest.TestCase):
    style = "single"
    dq = "2026-10"  # the month this style dates Delinquency for a September set

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def sample(self, name, prop=PROP.name, month="2026-09"):
        out = self.tmp / name
        make_sample_data.make(out, property_name=prop, month=month, style=self.style)
        return {k: out / f for k, f in FILES.items()}

    def files(self, without=None, dq_property=None, gl_property=None, bv_month=None, gl_month=None,
              bv_is=None, gl_is=None, bv_net_income_plus=None):
        files = self.sample("good")
        if dq_property:
            files["dq"] = self.sample("dq", prop=dq_property)["dq"]
        if gl_property:
            files["gl"] = self.sample("glp", prop=gl_property)["gl"]
        if bv_month:
            files["bv"] = self.sample("bvm", month=bv_month)["bv"]
        if gl_month:
            files["gl"] = self.sample("glm", month=gl_month)["gl"]
        if bv_is:
            shutil.copy(files[bv_is], files["bv"])
        if gl_is:
            shutil.copy(files[gl_is], files["gl"])
        if bv_net_income_plus:
            wb = openpyxl.load_workbook(files["bv"])
            ws = wb.active
            row = next(r for r in range(1, ws.max_row + 1) if ws.cell(r, 1).value == "NET INCOME")
            ws.cell(row, 9).value = round(ws.cell(row, 9).value + bv_net_income_plus, 2)
            wb.save(files["bv"])
        if without:
            del files[without]
        return files

    def check(self, **case):
        return check_files(self.files(**case), PROP, "2026-09", self.dq)

    def fails(self, **case):
        with self.assertRaises(CheckError) as cm:
            self.check(**case)
        return cm.exception

    def test_good_files_give_no_warnings(self):
        self.assertEqual(self.check(), [])

    def test_wrong_property(self):
        e = self.fails(dq_property=OTHER)
        self.assertEqual((e.kind, e.asked, e.got), ("dq", "49th St Apartments", OTHER))

    def test_wrong_month(self):
        e = self.fails(bv_month="2026-08")
        self.assertEqual((e.kind, e.asked, e.got), ("bv", "2026-09", "2026-08"))

    def test_wrong_month_in_every_required_report(self):
        for kind in ("t12", "bv", "cfs", "dq"):
            with self.subTest(kind):
                files = self.files()
                files[kind] = self.sample(f"old-{kind}", month="2026-07")[kind]
                with self.assertRaises(CheckError) as cm:
                    check_files(files, PROP, "2026-09", self.dq)
                self.assertEqual(cm.exception.kind, kind)

    def test_wrong_report_type(self):
        e = self.fails(bv_is="t12")
        self.assertEqual((e.kind, e.asked, e.got), ("bv", "Budget Variance", "T12 (Trailing Profit And Loss)"))

    def test_missing_required_file(self):
        e = self.fails(without="cfs")
        self.assertEqual((e.kind, e.got), ("cfs", "nothing"))

    def test_unreadable_required_file(self):
        files = self.files()
        files["dq"].write_text("<html>Sign in</html>", encoding="utf-8")
        with self.assertRaises(CheckError) as cm:
            check_files(files, PROP, "2026-09", self.dq)
        self.assertEqual(cm.exception.kind, "dq")

    def add_sheet(self, path, source):
        """Add the first sheet of another export to the workbook, as a second visible tab."""
        wb = openpyxl.load_workbook(path)
        ws = wb.create_sheet("Second")
        for row in openpyxl.load_workbook(source).active.iter_rows(values_only=True):
            ws.append(list(row))
        wb.save(path)

    def test_two_reports_in_a_required_file_are_refused(self):
        for kind, other in (("bv", "t12"), ("bv", "bv"), ("dq", "cfs")):
            with self.subTest(kind=kind, other=other):
                files = self.files()
                self.add_sheet(files[kind], files[other])
                with self.assertRaises(CheckError) as cm:
                    check_files(files, PROP, "2026-09", self.dq)
                self.assertEqual((cm.exception.kind, cm.exception.got), (kind, "more than one report"))
                shutil.rmtree(self.tmp / "good")

    def test_two_reports_in_the_general_ledger_are_a_warning(self):
        files = self.files()
        self.add_sheet(files["gl"], files["t12"])
        warnings = check_files(files, PROP, "2026-09", self.dq)
        self.assertEqual(warnings, ["The General Ledger holds more than one report, so it was left out."])
        self.assertNotIn("gl", files)

    def hide_a_sheet(self, path, source):
        self.add_sheet(path, source)
        wb = openpyxl.load_workbook(path)
        wb["Second"].sheet_state = "hidden"
        wb.save(path)

    def test_a_hidden_sheet_in_a_required_file_is_refused(self):
        """Hidden sheets would be stored and put into the report without anyone seeing them."""
        files = self.files()
        self.hide_a_sheet(files["bv"], files["t12"])
        with self.assertRaises(CheckError) as cm:
            check_files(files, PROP, "2026-09", self.dq)
        self.assertEqual((cm.exception.kind, cm.exception.got), ("bv", "a file with a hidden sheet"))

    def test_a_hidden_sheet_in_the_general_ledger_is_a_warning(self):
        files = self.files()
        self.hide_a_sheet(files["gl"], files["t12"])
        self.assertEqual(check_files(files, PROP, "2026-09", self.dq),
                         ["The General Ledger has a hidden sheet, so it was left out."])
        self.assertNotIn("gl", files)

    def test_missing_general_ledger_is_a_warning(self):
        self.assertEqual(len(self.check(without="gl")), 1)

    def test_wrong_general_ledger_is_dropped_with_a_warning(self):
        for case in ({"gl_property": OTHER}, {"gl_month": "2026-08"}, {"gl_is": "t12"}, {}):
            with self.subTest(case=case):
                files = self.files(**case)
                if not case:
                    files["gl"].write_bytes(b"not a workbook")
                warnings = check_files(files, PROP, "2026-09", self.dq)
                self.assertEqual(len(warnings), 1)
                self.assertNotIn("gl", files)
                self.assertNotRegex(warnings[0], r"\d")
                shutil.rmtree(self.tmp / "good")

    def test_net_income_differs_is_a_warning(self):
        self.assertEqual(self.check(bv_net_income_plus=0.02),
                         ["Net income is not the same in the T12 and the Budget Variance."])

    def test_net_income_within_a_cent_passes(self):
        self.assertEqual(self.check(bv_net_income_plus=0.01), [])
        self.assertEqual(self.check(bv_net_income_plus=-0.01), [])

    def test_delinquency_uses_its_own_month(self):
        files = self.files()
        self.assertEqual(report_month("dq", read_xlsx(files["dq"])["sheets"][0]["rows"]), self.dq)
        self.assertEqual(check_files(files, PROP, "2026-09", self.dq), [])
        with self.assertRaises(CheckError) as cm:
            check_files(files, PROP, "2026-09", "2026-11")
        self.assertEqual((cm.exception.kind, cm.exception.asked, cm.exception.got), ("dq", "2026-11", self.dq))

    def test_report_month_of_every_report(self):
        files = self.files()
        for kind in ("t12", "bv", "cfs", "gl"):
            self.assertEqual(report_month(kind, read_xlsx(files[kind])["sheets"][0]["rows"]), "2026-09", kind)

    def test_capex_by_account_is_the_month_spend(self):
        rows = read_xlsx(self.files()["cfs"])["sheets"][0]["rows"]
        self.assertEqual(capex_by_account(rows), {"1750-0030": 1500.0, "1750-0200": 4000.0})

    def test_occupancy_of_the_last_month(self):
        files = self.sample("occ")
        rows = read_xlsx(files["t12"])["sheets"][0]["rows"]
        last = lambda label: next(r for r in rows if label in r)[16]
        expected = 1 + last("4200-0010 Vacancy Loss") / last("4100-9999 Total Rental Income")
        self.assertAlmostEqual(key_figures("t12", rows)["occupancy"], expected)


class BundleStyleChecksTest(ChecksTest):
    style = "bundle"
    dq = "2026-09"


class ReportTextTest(unittest.TestCase):
    def test_month_range_over_two_months_is_no_month(self):
        rows = [["x"], [], [], ["Nov 2026 - Dec 2026 - Accrual - Accounting Book: Default"]]
        self.assertIsNone(report_month("cfs", rows))

    def test_a_year_written_once_covers_both_months(self):
        for text in ("Nov - Dec 2026", "November-December 2026 - Accrual", "Nov 1 - Dec 31, 2026"):
            self.assertIsNone(report_month("cfs", [[], [], [], [text]]), text)
        self.assertEqual(report_month("cfs", [[], [], [], ["Dec 1 - 31, 2026"]]), "2026-12")

    def test_short_and_long_month_names(self):
        for text in ("December 2026", "Dec 2026 - Dec 2026 - Accrual", "December 2026 - December 2026 - Accrual"):
            self.assertEqual(report_month("gl", [[], [], [], [text]]), "2026-12", text)

    def test_occupancy_without_rental_income(self):
        rows = [["x"], ["Account", "Sep 2026 Actual"], ["4200-0010 Vacancy Loss", -5],
                ["4100-9999 Total Rental Income", 0]]
        self.assertIsNone(key_figures("t12", rows)["occupancy"])


if __name__ == "__main__":
    unittest.main()
