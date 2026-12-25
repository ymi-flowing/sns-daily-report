"""The downloader against the local imitation of ResMan. Nothing here reaches the real ResMan.

Signing in, running the batch and downloading; the checks of single fields are in test_download_form.py.
"""
from __future__ import annotations

import io
import re
import unittest
import zipfile
from datetime import datetime, timezone
from unittest.mock import patch
from urllib.parse import urljoin

from monthly import download_reports as dl
from monthly.tests import make_sample_data
from monthly.tests.browser.base import temp_folder
from monthly.tests.browser.download_base import PROP, RunTest, SiteTest
from monthly.tests.browser.resman_site import BATCH_ID, NEW_LINK, PASSWORD, REPORT_ROWS, USER

FILES = {"t12": "Trailing P&L.xlsx", "bv": "Budget Variance.xlsx", "cfs": "Cash Flow Statement.xlsx",
         "dq": "Delinquency.xlsx", "gl": "General Ledger By Property.xlsx"}


class CurrentMonthTest(unittest.TestCase):
    def test_the_month_is_the_one_in_new_york(self):
        self.assertEqual(dl.current_month(datetime(2027, 1, 1, 3, 0, tzinfo=timezone.utc)), "2026-12")
        self.assertEqual(dl.current_month(datetime(2027, 1, 1, 6, 0, tzinfo=timezone.utc)), "2027-01")
        self.assertRegex(dl.current_month(), r"^\d{4}-\d{2}$")


class SignInTest(SiteTest):
    def test_signs_in_and_ends_in_the_app(self):
        dl.sign_in(self.page, USER, PASSWORD)
        self.assertTrue(self.page.url.startswith(self.site.app + "/#/"), self.page.url)
        self.assertEqual(len(self.site.sign_in_posts), 1)
        self.assertEqual(self.page.viewport_size, {"width": 1440, "height": 1000})

    def assert_stopped(self, where, password=PASSWORD):
        """The message starts as ever and says where the sign-in stopped, in a fixed sentence."""
        with self.assertRaises(dl.DownloadError) as caught:
            dl.sign_in(self.page, USER, password)
        self.assertEqual((caught.exception.kind, str(caught.exception)), ("signin", f"Could not sign in to ResMan. {where}."))
        self.assertTrue(str(caught.exception).startswith("Could not sign in to ResMan"))
        self.assertTrue(caught.exception.__suppress_context__ or caught.exception.__context__ is None)

    def test_wrong_password_is_tried_once(self):
        self.assert_stopped("ResMan stayed on the sign-in page", "not-it")
        self.assertEqual(len(self.site.sign_in_posts), 1)
        self.assertNotIn("not-it", self.said.getvalue())

    def test_code_prompt_stops_with_a_clear_message(self):
        self.site.sign_in = "code"
        self.assert_stopped("ResMan asked for something else after the password")
        self.assertEqual(len(self.site.sign_in_posts), 1)

    def test_a_site_that_does_not_answer(self):
        with patch.object(dl, "APP_URL", "http://127.0.0.1:1"):
            self.assert_stopped("ResMan did not open")
        self.assertEqual(self.site.sign_in_posts, [])

    def test_the_password_is_typed_only_on_the_sign_in_host(self):
        with patch.object(dl, "AUTH_URL", "http://elsewhere.test"):
            self.assert_stopped("ResMan did not show its sign-in page")
        self.assertEqual(self.site.sign_in_posts, [])


class RunBatchTest(RunTest):
    def test_every_field_arrives_as_asked_although_the_page_remembers_others(self):
        address = self.run_batch()
        self.assertEqual(address, self.site.app + NEW_LINK)
        self.assertEqual(self.site.runs, [{
            "batch": BATCH_ID, "property": "49th St Apartments", "period": "February 2027",
            "start": "02/01/2027", "end": "02/28/2027",
            "reports": self.reports("February 2027", "March 2027"),
            "boxes": [False, False, False]}])
        said = self.said.getvalue()
        self.assertNotRegex(said, r"49th|2027|http|\d")
        posted = self.site.posted[0]
        param = "ReportBatchParameters.ReportBatchCustomParameters[{}].{}".format
        self.assertEqual([posted[param(i, "Type")] for i in range(5)],
                         [["Period", "Period"], ["PeriodRange"], ["MultiIndividualPeriods"] * 2, ["PDRPeriod"], ["PeriodRange"]])
        # the dates "Use for all" copies into the rows are the report month's, Delinquency's too
        dates = {name: values for name, values in posted.items() if re.search(r"Parameters\w*.*(Start|End)Date", name)}
        self.assertEqual(len(dates), 12)
        for name, values in dates.items():
            self.assertEqual(values, ["02/01/2027" if "Start" in name else "02/28/2027"], name)

    def test_row_dates_that_do_not_follow_are_set_seen_or_not(self):
        row = "ReportBatchParameters_ReportBatchCustomParameters_{}__{}".format
        self.site.config.update(frozen=[row(1, "StartDate2"), row(3, "StartDateInput"), row(4, "EndDate")],
                                shownRowDates=["General Ledger By Property"])
        self.run_batch()
        posted = self.site.posted[0]
        param = "ReportBatchParameters.ReportBatchCustomParameters[{}].{}".format
        self.assertEqual((posted[param(1, "StartDate2")], posted[row(3, "StartDateInput")], posted[param(4, "EndDate")]),
                         (["02/01/2027"], ["02/01/2027"], ["02/28/2027"]))

    def test_an_unexpected_error_says_where_and_never_what(self):
        def broken(page):
            raise ValueError("made-up secret from the page")
        with patch.object(dl, "_open_form", broken):
            self.assert_fails("batch", "Could not fill in the ResMan report form", self.run_batch)
        said = self.said.getvalue()
        self.assertRegex(said, r"(?m)^ValueError in run_batch, line \d+ of download_reports\.py$")
        self.assertNotIn("secret", said)

    def test_waits_for_the_periods_of_the_chosen_property(self):
        self.site.periods_delay = 0.9  # longer than filling in the rest of the form takes
        self.run_batch()
        sent = self.site.runs[0]
        self.assertEqual((sent["period"], sent["reports"]["Delinquency"][0]), ("February 2027", "March 2027"))
        self.assertEqual((len(self.site.period_requests), self.site.answered_at_run), (1, [1]))

    def test_a_remembered_property_that_is_already_right_needs_no_periods(self):
        self.site.config["remembered"]["property"] = PROP.picker_label
        self.run_batch()
        self.assertEqual((self.site.runs[0]["period"], self.site.period_requests), ("February 2027", []))

    def test_a_slow_page_still_gets_a_correct_run(self):
        self.site.config.update(periodRequestDelay=150, copyDelay=400, dateDelay=1000, ownPeriodUnticks=True)
        with patch.object(dl, "SETTLE_TIMEOUT", 4), patch.object(dl, "QUIET", 0.6):
            self.run_batch()
        sent = self.site.runs[0]
        self.assertEqual((sent["period"], sent["start"], sent["end"], sent["reports"]),
                         ("February 2027", "02/01/2027", "02/28/2027", self.reports("February 2027", "March 2027")))

    def test_fields_the_page_does_not_fill_are_filled(self):
        """The month was already chosen, and the page copies it only when it changes."""
        self.site.config.update(copyOnlyOnChange=True)
        self.site.config["remembered"].update(property=PROP.picker_label, month="February 2027")
        self.run_batch(dq_month="2027-03")
        sent = self.site.runs[0]
        self.assertEqual((sent["start"], sent["end"], sent["reports"]),
                         ("02/01/2027", "02/28/2027", self.reports("February 2027", "March 2027")))
        self.site.config["remembered"].update(month="June 2025")

    def test_a_page_closed_during_the_wait(self):
        self.site.answers = [("hang",)]
        wait = self.page.wait_for_timeout

        def close_once_it_arrived(ms):
            wait(ms)
            if self.site.runs:
                self.page.close()
        with patch.object(self.page, "wait_for_timeout", close_once_it_arrived), self.assertRaises(dl.DownloadError):
            self.run_batch()
        self.assertEqual(len(self.site.runs), 1)

    def test_every_public_function_raises_only_download_errors(self):
        with self.assertRaises(dl.DownloadError):
            self.run_batch("not a month")
        with self.assertRaises(dl.DownloadError):
            dl.current_month("not a time")
        self.page.close()
        for call, args in ((dl.sign_in, (self.page, USER, PASSWORD)), (dl.run_batch, (self.page, PROP, "2027-02", "2027-03")),
                           (dl.download_batch, (self.page, self.site.app + NEW_LINK, None))):
            with self.subTest(call=call.__name__), self.assertRaises(dl.DownloadError):
                call(*args)

    def test_delinquency_is_found_by_its_label_wherever_it_is(self):
        self.site.config["rows"] = ["Delinquency", *[r for r in REPORT_ROWS if r != "Delinquency"]]
        self.run_batch("2024-02", "2026-12")
        sent = self.site.runs[0]
        self.assertEqual((sent["end"], sent["reports"]["Delinquency"][0], sent["reports"]["Budget Variance"][0]),
                         ("02/29/2024", "December 2026", "February 2024"))

    def test_missing_batch(self):
        self.site.config["batches"] = [["batch-1", "Weekly Reports"], ["batch-3", "Monthly Reports Old"]]
        self.assert_fails("batch", "ResMan has no report batch named Monthly Reports", self.run_batch)
        self.assert_nothing_sent()

    def test_missing_property_is_not_replaced_by_a_similar_group(self):
        self.site.config["properties"] = ["49th St Apartments Group", "The Vista At Winter Park"]
        self.assert_fails("batch", "ResMan's property list does not have the property that was asked for", self.run_batch)
        self.assert_nothing_sent()

    def test_a_month_that_is_not_in_the_list(self):
        self.assert_fails("batch", "ResMan's list of accounting periods does not have the month that was asked for",
                          self.run_batch, "1999-01")
        self.assert_nothing_sent()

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


class SignedOutTest(RunTest):
    def test_a_lost_session_is_said_as_such_not_as_a_form_problem(self):
        self.context.clear_cookies()
        self.assert_fails("batch", "ResMan asked to sign in again", self.run_batch)
        self.assert_nothing_sent()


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

    def test_reports_of_an_earlier_download_are_removed(self):
        self.out.mkdir(parents=True)
        for name in ("gl.xlsx", "dq.xlsx", "keep.txt"):
            (self.out / name).write_bytes(b"old")
        self.get(self.zipped(self.full_set()[:2]))
        self.assertEqual(self.written(), ["work/source/bv.xlsx", "work/source/keep.txt", "work/source/t12.xlsx"])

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

    def test_a_failed_try_says_where_it_failed_and_never_the_message(self):
        self.assert_fails("download", "Could not download the reports from ResMan", self.get, b"<html>Sign in</html>")
        said = self.said.getvalue().splitlines()
        self.assertEqual(len(said), 4, said)
        self.assertRegex(said[1], r"^BadZipFile in _reports_in, line \d+ of download_reports\.py$")
        self.assertEqual((said[2], said[3]), ("The download did not work, trying once more", said[1]))

    def test_an_error_answer_from_resman_is_said_in_one_sentence(self):
        self.get(None, self.zipped(self.full_set()))
        self.assertEqual(self.said.getvalue().splitlines(), [
            "Downloading the reports", "ResMan answered the download with an error",
            "The download did not work, trying once more"])

    def test_a_lost_session_is_not_tried_again(self):
        self.context.clear_cookies()
        self.assert_fails("download", "ResMan asked to sign in again", self.get, self.zipped(self.full_set()))
        self.assertEqual((len(self.site.downloads), self.written()), (1, []))

    def test_an_address_elsewhere_is_not_asked(self):
        self.assert_fails("download", "Could not download the reports from ResMan",
                          dl.download_batch, self.page, "http://elsewhere.test/Documents/DownloadFolder", self.out)
        self.assertEqual(self.site.downloads, [])


if __name__ == "__main__":
    unittest.main()
