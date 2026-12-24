"""The downloader against the local imitation of ResMan. Nothing here reaches the real ResMan."""
from __future__ import annotations

import contextlib
import io
import unittest
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urljoin

from monthly import download_reports as dl
from monthly.properties import load_properties
from monthly.tests import make_sample_data
from monthly.tests.browser.base import browser, temp_folder
from monthly.tests.browser.resman_site import BATCH_ID, NEW_LINK, PASSWORD, REPORT_ROWS, SESSION, USER, Site

PROP = load_properties()["49thStr"]
FILES = {"t12": "Trailing P&L.xlsx", "bv": "Budget Variance.xlsx", "cfs": "Cash Flow Statement.xlsx",
         "dq": "Delinquency.xlsx", "gl": "General Ledger By Property.xlsx"}


class CurrentMonthTest(unittest.TestCase):
    def test_the_month_is_the_one_in_new_york(self):
        self.assertEqual(dl.current_month(datetime(2027, 1, 1, 3, 0, tzinfo=timezone.utc)), "2026-12")
        self.assertEqual(dl.current_month(datetime(2027, 1, 1, 6, 0, tzinfo=timezone.utc)), "2027-01")
        self.assertRegex(dl.current_month(), r"^\d{4}-\d{2}$")


class SiteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.site = Site()
        cls.addClassCleanup(cls.site.close)

    def setUp(self):
        self.site.reset()
        for name, value in {"APP_URL": self.site.app, "AUTH_URL": self.site.auth, "SIGN_IN_TIMEOUT": 0.8,
                            "FIELD_TIMEOUT": 3, "RUN_TIMEOUT": 4, "DOWNLOAD_TIMEOUT": 4}.items():
            patcher = patch.object(dl, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.context = browser().new_context()
        self.addCleanup(self.context.close)
        self.page = self.context.new_page()
        errors = []
        self.page.on("pageerror", lambda e: errors.append(str(e)))
        self.addCleanup(lambda: self.assertEqual(errors, []))
        self.said = io.StringIO()
        quiet = contextlib.redirect_stdout(self.said)
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def signed_in(self):
        name, value = SESSION.split("=")
        self.context.add_cookies([{"name": name, "value": value, "url": self.site.app}])

    def assert_fails(self, kind, message, call, *args):
        with self.assertRaises(dl.DownloadError) as caught:
            call(*args)
        self.assertEqual((caught.exception.kind, str(caught.exception)), (kind, message))
        self.assertTrue(caught.exception.__suppress_context__ or caught.exception.__context__ is None)


class SignInTest(SiteTest):
    def test_signs_in_and_ends_in_the_app(self):
        dl.sign_in(self.page, USER, PASSWORD)
        self.assertTrue(self.page.url.startswith(self.site.app + "/#/"), self.page.url)
        self.assertEqual(len(self.site.sign_in_posts), 1)
        self.assertEqual(self.page.viewport_size, {"width": 1440, "height": 1000})

    def test_wrong_password_is_tried_once(self):
        self.assert_fails("signin", "Could not sign in to ResMan", dl.sign_in, self.page, USER, "not-it")
        self.assertEqual(len(self.site.sign_in_posts), 1)
        self.assertNotIn("not-it", self.said.getvalue())

    def test_code_prompt_stops_with_a_clear_message(self):
        self.site.sign_in = "code"
        self.assert_fails("signin", "Could not sign in to ResMan", dl.sign_in, self.page, USER, PASSWORD)
        self.assertEqual(len(self.site.sign_in_posts), 1)

    def test_the_password_is_typed_only_on_the_sign_in_host(self):
        with patch.object(dl, "AUTH_URL", "http://elsewhere.test"):
            self.assert_fails("signin", "Could not sign in to ResMan", dl.sign_in, self.page, USER, PASSWORD)
        self.assertEqual(self.site.sign_in_posts, [])


class RunBatchTest(SiteTest):
    def setUp(self):
        super().setUp()
        self.signed_in()

    def run_batch(self, month="2027-02", dq_month="2027-03", prop=PROP):
        return dl.run_batch(self.page, prop, month, dq_month)

    def test_every_field_arrives_as_asked_although_the_page_remembers_others(self):
        address = self.run_batch()
        self.assertEqual(address, self.site.app + NEW_LINK)
        both = ["February 2027", "February 2027"]
        self.assertEqual(self.site.runs, [{
            "batch": BATCH_ID, "property": "49th St Apartments", "period": "February 2027",
            "start": "02/01/2027", "end": "02/28/2027",
            "reports": {**{name: both for name in REPORT_ROWS}, "Delinquency": ["March 2027", "February 2027"]},
            "boxes": [False, False, False]}])
        said = self.said.getvalue()
        self.assertNotRegex(said, r"49th|2027|http|\d")

    def test_waits_for_the_periods_of_the_chosen_property(self):
        self.site.periods_delay = 1.5  # longer than filling in the rest of the form takes
        self.run_batch()
        sent = self.site.runs[0]
        self.assertEqual((sent["period"], sent["reports"]["Delinquency"][0]), ("February 2027", "March 2027"))
        self.assertEqual((len(self.site.period_requests), self.site.answered_at_run), (1, [1]))

    def test_a_remembered_property_that_is_already_right_needs_no_periods(self):
        self.site.config["remembered"]["property"] = PROP.picker_label
        self.run_batch()
        self.assertEqual((self.site.runs[0]["period"], self.site.period_requests), ("February 2027", []))

    def after_the_read_back(self, script):
        """Change the page between the read-back and OK."""
        check = dl._check_form

        def changed(page, *args):
            check(page, *args)
            page.wait_for_function("() => " + script[0])
            page.evaluate(script[1])
        return patch.object(dl, "_check_form", changed)

    def assert_stopped_at_the_request(self, field):
        self.assert_fails("batch", f"The ResMan form does not show the right {field}, so the reports were not run",
                          self.run_batch)
        self.assertEqual(self.site.runs, [])
        self.assertEqual(self.said.getvalue().count("Filling in"), 1)  # not tried again

    def test_periods_answered_after_the_read_back_never_reach_resman(self):
        self.site.config["holdPeriods"] = True
        with self.after_the_read_back(("window.applyHeldPeriods", "applyHeldPeriods()")):
            self.assert_stopped_at_the_request("accounting period")

    def test_a_report_period_changed_after_the_read_back_never_reaches_resman(self):
        change = ("true", "setCombo(paramId(0, 'AccountingPeriodID'), 'May 2027')")
        with self.after_the_read_back(change):
            self.assert_stopped_at_the_request("Budget Variance period")

    def test_delinquency_is_found_by_its_label_wherever_it_is(self):
        self.site.config["rows"] = ["Delinquency", *[r for r in REPORT_ROWS if r != "Delinquency"]]
        self.run_batch("2024-02", "2026-12")
        sent = self.site.runs[0]
        self.assertEqual((sent["end"], sent["reports"]["Delinquency"][0], sent["reports"]["Budget Variance"][0]),
                         ("02/29/2024", "December 2026", "February 2024"))

    def test_a_field_that_does_not_take_its_value_stops_before_ok(self):
        self.site.config["frozen"] = ["ReportBatchParameters_ReportBatchCustomParameters_3__AccountingPeriodID"]
        self.assert_fails("batch", "The ResMan form does not show the right Delinquency period, so the reports were not run",
                          self.run_batch)
        self.assertEqual(self.site.runs, [])

    def test_every_field_is_read_back(self):
        batch = dl._open_form(self.page)
        with dl._PeriodRequests(self.page) as periods:
            rows = dl._fill_form(self.page, periods, PROP, "February 2027", "March 2027")
        check = lambda: dl._check_form(self.page, batch, PROP, date(2027, 2, 1), "March 2027", rows)
        check()  # as filled, the form passes
        row = "ReportBatchParameters_ReportBatchCustomParameters_{}__{}".format
        lists = [("PropertyOrGroupID", "property"), ("AccountingPeriodID", "accounting period"),
                 (row(0, "AccountingPeriodID"), "Budget Variance period"),
                 (row(1, "AccountingPeriodTwoID"), "Cash Flow Statement period"),
                 (row(3, "AccountingPeriodID"), "Delinquency period")]
        texts = [("DefaultDateRange_StartDate", "start date"), ("DefaultDateRange_EndDate", "end date")]
        boxes = [("AccountingPeriodUseForAll", '"Use for all" box'), ("DateRangeUseForAll", '"Use for all" box'),
                 *[(box, "export options") for box in ("ExportOnSeparateExcelTabs", "AddTimeStampToReportFileName",
                                                       "ExcelExportWithTransactionDetail")]]
        for cases, change in ((lists, "e => { const was = e.selectedIndex; e.selectedIndex = was ? 0 : 1; return was; }"),
                              (texts, "e => { const was = e.value; e.value = '02/02/2027'; return was; }"),
                              (boxes, "e => { const was = e.checked; e.checked = !was; return was; }")):
            prop = {id(lists): "selectedIndex", id(texts): "value", id(boxes): "checked"}[id(cases)]
            for field_id, name in cases:
                with self.subTest(field=field_id):
                    field = self.page.locator(f'[id="{field_id}"]')
                    was = field.evaluate(change)
                    self.assert_fails("batch", f"The ResMan form does not show the right {name}, so the reports were not run", check)
                    field.evaluate(f"(e, was) => e.{prop} = was", was)
        check()

    def test_another_batch_on_the_form_stops_before_ok(self):
        self.site.config["opensOtherBatch"] = "batch-1"
        self.assert_fails("batch", "The ResMan form does not show the right report batch, so the reports were not run",
                          self.run_batch)
        self.assertEqual(self.site.runs, [])

    def test_a_form_without_a_delinquency_row_stops_before_ok(self):
        self.site.config["rows"] = [r for r in REPORT_ROWS if r != "Delinquency"]
        self.assert_fails("batch", "The ResMan form has no Delinquency period, so the reports were not run", self.run_batch)
        self.assertEqual(self.site.runs, [])

    def test_missing_batch(self):
        self.site.config["batches"] = [["batch-1", "Weekly Reports"], ["batch-3", "Monthly Reports Old"]]
        self.assert_fails("batch", "ResMan has no report batch named Monthly Reports", self.run_batch)
        self.assertEqual(self.site.runs, [])

    def test_missing_property_is_not_replaced_by_a_similar_group(self):
        self.site.config["properties"] = ["49th St Apartments Group", "The Vista At Winter Park"]
        self.assert_fails("batch", "ResMan's property list does not have the property that was asked for", self.run_batch)
        self.assertEqual(self.site.runs, [])

    def test_a_month_that_is_not_in_the_list(self):
        self.assert_fails("batch", "ResMan's list of accounting periods does not have the month that was asked for",
                          self.run_batch, "1999-01")
        self.assertEqual(self.site.runs, [])

    def test_one_retry_from_a_fresh_form_then_the_address(self):
        self.site.answers = [("error",), ("link", NEW_LINK)]
        self.assertEqual(self.run_batch(), self.site.app + NEW_LINK)
        self.assertEqual(len(self.site.runs), 2)
        self.assertEqual(self.site.runs[0], self.site.runs[1])

    def test_gives_up_after_two_tries_and_uses_neither_the_old_link_nor_another_host(self):
        self.site.answers = [("text", "Your reports could not be made."),
                             ("link", "http://elsewhere.test/Documents/DownloadFolder?path=x")]
        self.assert_fails("batch", "ResMan did not finish the reports", self.run_batch)
        self.assertEqual((len(self.site.runs), self.site.downloads), (2, []))

    def test_only_a_download_address_is_accepted(self):
        for address, good in ((NEW_LINK, True), ("/Documents/SomethingElse?path=x", False),
                              ("//elsewhere.test/Documents/DownloadFolder", False)):
            self.assertEqual(dl._is_download_address(urljoin(dl.APP_URL, address)), good, address)

    def test_an_answer_that_takes_too_long(self):
        self.site.answers = [("hang",)]
        with patch.object(dl, "RUN_TIMEOUT", 0.4):
            self.assert_fails("batch", "ResMan did not finish the reports", self.run_batch)
        self.assertEqual(len(self.site.runs), 2)


class PostedFormTest(unittest.TestCase):
    """The comparison of the request with what was asked, field by field."""

    EXPECTED = {"batch": "Batch-2", "batch_names": ["ReportBatch.ReportBatchID"],
                "values": [("property", "PropertyOrGroupID", "p1"), ("Delinquency period", "Rows[3].AccountingPeriodID", "m2")],
                "dates": [("start date", "Start", date(2027, 2, 1))], "boxes": ["Tabs"]}
    GOOD = {"ReportBatch.ReportBatchID": ["batch-2"], "PropertyOrGroupID": ["p1"], "Rows[3].AccountingPeriodID": ["m2"],
            "Start": ["2/1/2027"], "Tabs": ["false"]}

    def difference(self, changes=None, url="https://x.test/run", expected=None):
        fields = {name: value for name, value in {**self.GOOD, **(changes or {})}.items() if value is not None}
        return dl._difference(url, fields, {**self.EXPECTED, **(expected or {})})

    def test_the_asked_form_passes_and_every_other_is_named(self):
        self.assertIsNone(self.difference())
        self.assertIsNone(self.difference({"Tabs": None}))
        cases = [("ReportBatch.ReportBatchID", ["batch-1"], "report batch"), ("PropertyOrGroupID", ["p2"], "property"),
                 ("PropertyOrGroupID", None, "property"), ("Rows[3].AccountingPeriodID", ["m2", "m3"], "Delinquency period"),
                 ("Start", ["02/02/2027"], "start date"), ("Start", [""], "start date"),
                 ("Tabs", ["true", "false"], "export options"), ("Tabs", ["on"], "export options")]
        for name, value, field in cases:
            with self.subTest(name=name, value=value):
                self.assertEqual(self.difference({name: value}), field)

    def test_a_batch_that_is_only_in_the_address(self):
        no_field = {"batch_names": []}
        self.assertIsNone(self.difference(url="https://x.test/run?id=BATCH-2", expected=no_field))
        self.assertEqual(self.difference(expected=no_field), "report batch")
        self.assertEqual(self.difference(url="https://x.test/run?id=batch-1", expected=no_field), "report batch")

    def test_reads_both_kinds_of_form_body(self):
        body = b'--b\r\nContent-Disposition: form-data; name="A.B"\r\n\r\n1\r\n--b\r\nContent-Disposition: form-data; name="A.B"\r\n\r\n\r\n--b--\r\n'
        self.assertEqual(dl._form_fields("multipart/form-data; boundary=b", body), {"A.B": ["1", ""]})
        self.assertEqual(dl._form_fields("application/x-www-form-urlencoded; charset=UTF-8", b"A%5B0%5D=x+y&B="),
                         {"A[0]": ["x y"], "B": [""]})


class DownloadBatchTest(SiteTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.samples = temp_folder(cls)
        make_sample_data.make(cls.samples, PROP.name)
        cls.reports = {kind: (cls.samples / name).read_bytes() for kind, name in FILES.items()}

    def setUp(self):
        super().setUp()
        self.signed_in()
        self.root = temp_folder(type(self))
        self.out = self.root / "work" / "source"

    def zipped(self, entries):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as z:
            for name, data in entries:
                z.writestr(name, data)
        return buffer.getvalue()

    def full_set(self):
        return [(f"49thStr {FILES[kind]}", data) for kind, data in self.reports.items()]

    def get(self, *files):
        self.site.files = list(files)
        return dl.download_batch(self.page, self.site.app + NEW_LINK, self.out)

    def written(self):
        return sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file())

    def test_keeps_the_excel_files_byte_for_byte_by_their_kind(self):
        extra = [("49thStr Monthly Reports.pdf", b"%PDF-"), ("notes.txt", b"hello"),
                 ("EQ.xlsx", (self.samples / "EQ Unit.xlsx").read_bytes()), ("broken.xlsx", b"not a workbook")]
        files = self.get(self.zipped(self.full_set() + extra))
        self.assertEqual(files, {kind: self.out / f"{kind}.xlsx" for kind in FILES})
        self.assertEqual({kind: path.read_bytes() for kind, path in files.items()}, self.reports)
        self.assertEqual(self.written(), sorted(f"work/source/{kind}.xlsx" for kind in FILES))

    def test_a_missing_report_is_left_to_the_checks(self):
        self.assertEqual(sorted(self.get(self.zipped(self.full_set()[:2]))), ["bv", "t12"])

    def test_names_in_the_zip_never_leave_the_folder(self):
        entries = [("../x.xlsx", self.reports["t12"]), ("..\\..\\y.xlsx", self.reports["bv"]), ("/z.xlsx", self.reports["cfs"])]
        self.get(self.zipped(entries))
        self.assertEqual(self.written(), ["work/source/bv.xlsx", "work/source/cfs.xlsx", "work/source/t12.xlsx"])

    def test_two_files_of_one_kind(self):
        data = self.zipped(self.full_set() + [("again.xlsx", self.reports["t12"])])
        self.assert_fails("download", "The ResMan download holds the same report twice", self.get, data)
        self.assertEqual(self.written(), [])

    def test_something_that_is_not_a_zip_is_tried_twice(self):
        self.assert_fails("download", "Could not download the reports from ResMan", self.get, b"<html>Sign in</html>")
        self.assertEqual(len(self.site.downloads), 2)

    def test_the_second_try_can_succeed(self):
        files = self.get(None, self.zipped(self.full_set()))
        self.assertEqual((len(files), len(self.site.downloads)), (5, 2))

    def test_an_address_elsewhere_is_not_asked(self):
        self.assert_fails("download", "Could not download the reports from ResMan",
                          dl.download_batch, self.page, "http://elsewhere.test/Documents/DownloadFolder", self.out)
        self.assertEqual(self.site.downloads, [])


if __name__ == "__main__":
    unittest.main()
