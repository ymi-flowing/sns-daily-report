"""Every field of the run form, one way or another wrong: none of it may reach ResMan.

Also the answer that never comes, so that the two download test files take about as long.
"""
from __future__ import annotations

import unittest
from datetime import date
from unittest.mock import patch

from monthly import download_reports as dl
from monthly.tests.browser.download_base import PROP, RunTest
from monthly.tests.browser.resman_site import BATCH_ID, REPORT_ROWS, TWO_PERIODS


class FormTest(RunTest):
    def test_periods_answered_after_the_read_back_never_reach_resman(self):
        self.site.config["holdPeriods"] = True
        with self.after_the_read_back(("window.applyHeldPeriods", "applyHeldPeriods()")):
            self.assert_stopped_at_the_request("accounting period")

    def test_a_report_period_changed_after_the_read_back_never_reaches_resman(self):
        change = ("true", "setCombo(paramId(0, 'AccountingPeriodID'), 'May 2027')")
        with self.after_the_read_back(change):
            self.assert_stopped_at_the_request("Budget Variance period")

    def test_a_second_period_that_stays_wrong_stops_the_run(self):
        self.site.config["frozen"] = ["ReportBatchParameters_ReportBatchCustomParameters_2__AccountingPeriodTwoID"]
        self.assert_stops("Trailing Profit and Loss period")

    def filled_form(self):
        """The form as the downloader fills it, and its read-back."""
        batch = dl._open_form(self.page)
        with dl._PeriodRequests(self.page) as periods:
            rows = dl._fill_form(self.page, periods, PROP, date(2027, 2, 1), "March 2027")
        check = lambda: dl._check_form(self.page, batch, PROP, date(2027, 2, 1), "March 2027", rows)
        check()  # as filled, the form passes
        return check

    def test_a_second_period_that_is_not_seen_or_not_there_stops_the_run(self):
        check = self.filled_form()
        field = "ReportBatchParameters_ReportBatchCustomParameters_{}__AccountingPeriodTwoID".format
        hide = "(id, how) => document.getElementById(id + 'Input').closest('div').style.display = how"
        for name in TWO_PERIODS:
            row = REPORT_ROWS.index(name)
            message = f"The ResMan form does not show the right {name} period, so the reports were not run"
            with self.subTest(name=name, change="not seen"):
                self.page.evaluate(f"([id]) => ({hide})(id, 'none')", [field(row)])
                self.assert_fails("batch", message, check)
                self.page.evaluate(f"([id]) => ({hide})(id, '')", [field(row)])
                check()
        with self.subTest(change="not there at all"):
            self.page.evaluate("id => document.getElementById(id).closest('div').replaceChildren()", field(row))
            self.assert_fails("batch", message, dl._check_form, self.page, BATCH_ID, PROP, date(2027, 2, 1),
                              "March 2027", dl._report_rows(self.page))

    def test_a_second_period_changed_after_the_read_back_never_reaches_resman(self):
        with self.after_the_read_back(("true", "setCombo(paramId(2, 'AccountingPeriodTwoID'), 'May 2027')")):
            self.assert_stopped_at_the_request("Trailing Profit and Loss period")

    def test_a_second_period_nobody_sees_is_still_compared(self):
        self.site.config["unseenTwo"] = ["Budget Variance"]
        with self.after_the_read_back(("true", "setCombo(paramId(0, 'AccountingPeriodTwoID'), 'May 2027')")):
            self.assert_stopped_at_the_request("Budget Variance period")

    def test_the_batch_changed_after_the_read_back_never_reaches_resman(self):
        with self.after_the_read_back(("true", "setCombo('ReportBatchID', 'Weekly Reports')")):
            self.assert_stopped_at_the_request("report batch")

    def test_a_report_of_the_wrong_type_stops_the_run(self):
        self.site.config["types"] = {"General Ledger By Property": "Period"}
        self.assert_stops("General Ledger By Property type")

    def test_a_failed_answer_to_the_periods_request_stops_the_run(self):
        self.site.periods_status = 500
        self.assert_fails("batch", "ResMan did not send the list of accounting periods", self.run_batch)
        self.assert_nothing_sent()

    def test_a_page_closed_just_before_ok(self):
        check = dl._check_form

        def closed(page, *args):
            check(page, *args)
            page.close()
        with patch.object(dl, "_check_form", closed):
            with self.assertRaises(dl.DownloadError):
                self.run_batch()
        self.assert_nothing_sent()

    def test_an_answer_that_takes_too_long(self):
        self.site.answers = [("hang",)]
        with patch.object(dl, "RUN_TIMEOUT", 0.4):
            self.assert_fails("batch", "ResMan did not finish the reports", self.run_batch)
        self.assertEqual(len(self.site.runs), 2)

    def test_a_field_that_does_not_take_its_value_stops_before_ok(self):
        self.site.config["frozen"] = ["ReportBatchParameters_ReportBatchCustomParameters_3__AccountingPeriodID"]
        self.assert_fails("batch", "The ResMan form does not show the right Delinquency period, so the reports were not run",
                          self.run_batch)
        self.assert_nothing_sent()

    def test_every_field_is_read_back(self):
        self.site.config["unseenTwo"] = ["Budget Variance"]
        check = self.filled_form()
        row = "ReportBatchParameters_ReportBatchCustomParameters_{}__{}".format
        lists = [("ReportBatchID", "report batch"), ("PropertyOrGroupID", "property"),
                 ("AccountingPeriodID", "accounting period"),
                 (row(0, "AccountingPeriodTwoID"), "Budget Variance period"),
                 (row(2, "AccountingPeriodTwoID"), "Trailing Profit and Loss period"),
                 (row(4, "AccountingPeriodTwoID"), "General Ledger By Property period"),
                 (row(0, "AccountingPeriodID"), "Budget Variance period"),
                 (row(1, "AccountingPeriodTwoID"), "Cash Flow Statement period"),
                 (row(3, "AccountingPeriodID"), "Delinquency period"),
                 (row(0, "Type"), "Budget Variance type"), (row(1, "Type"), "Cash Flow Statement type"),
                 (row(2, "Type"), "Trailing Profit and Loss type"), (row(3, "Type"), "Delinquency type")]
        texts = [("DefaultDateRange_StartDate", "start date"), ("DefaultDateRange_EndDate", "end date"),
                 (row(1, "StartDate"), "Cash Flow Statement dates"), (row(1, "EndDate2"), "Cash Flow Statement dates"),
                 (row(3, "StartDateInput"), "Delinquency dates"), (row(4, "EndDate"), "General Ledger By Property dates")]
        boxes = [(box, "export options") for box in ("ExportOnSeparateExcelTabs", "AddTimeStampToReportFileName",
                                                     "ExcelExportWithTransactionDetail")]
        for cases, change in ((lists, "e => { const was = e.selectedIndex; e.selectedIndex = was ? 0 : 1; return was; }"),
                              (texts, "e => { const was = e.value; e.value = '02/02/2027'; return was; }"),
                              (boxes, "e => { const was = e.checked; e.checked = !was; return was; }")):
            prop = {id(lists): "selectedIndex", id(texts): "value", id(boxes): "checked"}[id(cases)]
            for field_id, name in cases:
                with self.subTest(field=field_id):
                    field = self.page.locator(f'[id="{field_id}"]').first
                    was = field.evaluate(change)
                    self.assert_fails("batch", f"The ResMan form does not show the right {name}, so the reports were not run", check)
                    field.evaluate(f"(e, was) => e.{prop} = was", was)
        for row_number, name in ((0, "Budget Variance"), (2, "Trailing Profit and Loss")):
            with self.subTest(twin=name):  # the hidden input of the same id and name is sent too
                twin = self.page.locator(f'input.type-twin[id="{row(row_number, "Type")}"]')
                was = twin.evaluate("e => { const was = e.value; e.value = 'PeriodRange'; return was; }")
                self.assert_fails("batch", f"The ResMan form does not show the right {name} type, so the reports were not run",
                                  check)
                twin.evaluate("(e, was) => e.value = was", was)
        check()

    def test_a_type_twin_changed_after_the_read_back_never_reaches_resman(self):
        with self.after_the_read_back(("true", "document.querySelector('input.type-twin').value = 'PeriodRange'")):
            self.assert_stopped_at_the_request("Budget Variance type")

    def test_row_dates_changed_after_the_read_back_never_reach_resman(self):
        change = "document.getElementById(paramId(3, 'StartDateInput')).value = '03/01/2027'"
        with self.after_the_read_back(("true", change)):
            self.assert_stopped_at_the_request("Delinquency dates")

    def test_another_batch_on_the_form_stops_before_ok(self):
        self.site.config["opensOtherBatch"] = "batch-1"
        self.assert_fails("batch", "The ResMan form does not show the right report batch, so the reports were not run",
                          self.run_batch)
        self.assert_nothing_sent()

    def test_a_form_without_a_delinquency_row_stops_before_ok(self):
        self.site.config["rows"] = [r for r in REPORT_ROWS if r != "Delinquency"]
        self.assert_fails("batch", "The ResMan form has no Delinquency period, so the reports were not run", self.run_batch)
        self.assert_nothing_sent()


class PostedFormTest(unittest.TestCase):
    """The comparison of the request with what was asked, field by field."""

    EXPECTED = {"values": [("report batch", "ReportBatchID", {"b2"}), ("property", "PropertyOrGroupID", {"p1"}),
                           ("Budget Variance period", "Rows[0].TwoID", {"", "m2"})],
                "dates": [("start date", "Start", date(2027, 2, 1))], "boxes": ["Tabs"],
                "row_dates": (date(2027, 2, 1), date(2027, 2, 28), {"1": "Cash Flow Statement"})}
    GOOD = {"ReportBatchID": ["b2"], "PropertyOrGroupID": ["p1"], "Rows[0].TwoID": ["m2"], "Start": ["2/1/2027"], "Tabs": ["false"]}

    def difference(self, changes=None):
        fields = {name: value for name, value in {**self.GOOD, **(changes or {})}.items() if value is not None}
        return dl._difference(fields, self.EXPECTED)

    def test_the_asked_form_passes_and_every_other_is_named(self):
        self.assertIsNone(self.difference())
        for allowed in ({"Tabs": None}, {"Rows[0].TwoID": [""]}, {"Rows[0].TwoID": None}):
            self.assertIsNone(self.difference(allowed), allowed)
        cases = [("ReportBatchID", ["b1"], "report batch"), ("ReportBatchID", None, "report batch"),
                 ("PropertyOrGroupID", ["p2"], "property"), ("PropertyOrGroupID", None, "property"),
                 ("PropertyOrGroupID", ["p1", "p2"], "property"), ("Rows[0].TwoID", ["m3"], "Budget Variance period"),
                 ("Start", ["02/02/2027"], "start date"), ("Start", [""], "start date"),
                 ("Tabs", ["true", "false"], "export options"), ("Tabs", ["on"], "export options")]
        for name, value, field in cases:
            with self.subTest(name=name, value=value):
                self.assertEqual(self.difference({name: value}), field)

    def test_every_date_of_a_report_row_is_of_the_report_month(self):
        dotted = "ReportBatchParameters.ReportBatchCustomParameters[1].{}".format
        underscored = "ReportBatchParameters_ReportBatchCustomParameters_1__{}".format
        for name, good in ((dotted("StartDate"), "02/01/2027"), (dotted("StartDate2"), "02/01/2027"),
                           (dotted("EndDate2"), "02/28/2027"), (underscored("EndDateInput"), "02/28/2027")):
            self.assertIsNone(self.difference({name: [good]}), name)
            self.assertIsNone(self.difference({name: [""]}), name)  # empty carries no other month
            for bad in ("01/01/2027", "soon"):
                self.assertEqual(self.difference({name: [good, bad]}), "Cash Flow Statement dates", (name, bad))

    def test_reads_both_kinds_of_form_body(self):
        body = b'--b\r\nContent-Disposition: form-data; name="A.B"\r\n\r\n1\r\n--b\r\nContent-Disposition: form-data; name="A.B"\r\n\r\n\r\n--b--\r\n'
        self.assertEqual(dl._form_fields("multipart/form-data; boundary=b", body), {"A.B": ["1", ""]})
        self.assertEqual(dl._form_fields("application/x-www-form-urlencoded; charset=UTF-8", b"A%5B0%5D=x+y&B="),
                         {"A[0]": ["x y"], "B": [""]})


if __name__ == "__main__":
    unittest.main()
