"""/api/delinquency: the resident list from its sheet, only for people who signed in. All data is made up."""
from __future__ import annotations

import contextlib
import io
import json
import os
import time
import unittest
from unittest import mock

import delinquency_data
from monthly import web
from monthly.tests.fake_sheet import SECRET, FakeSheet, resident, tabs
from monthly.tests.web_base import WebTest, cookie_at, load_function


class PageDataTest(unittest.TestCase):
    def names(self, *rows):
        return [r["residents"] for r in delinquency_data.page_data(tabs(rows))["residents"]]

    def test_a_resident_keeps_what_the_sheet_shows(self):
        data = delinquency_data.page_data(tabs([resident(unit="03B2", total="$1,950.01", notes='says "Friday", maybe')]))
        self.assertEqual(data["residents"], [{
            "code": "AP", "region": "Jacksonville", "property": "Arbor Place Apartments", "unit": "03B2", "residents": "Ann Sample", "phone": "(555) 010-0000",
            "status": "C", "statusLabel": "Current", "leaseStartDate": "01/01/26", "leaseEndDate": "12/31/26",
            "moveOutDate": "", "netChange": "$0.00", "previousBalance": "$0.00", "total": "$1,950.01",
            "timesLate": "2", "notes": 'says "Friday", maybe'}])

    def test_the_three_properties_left_out_never_leave_the_server(self):
        hidden = [resident(property=p, residents="Hidden") for p in ("AN3 Investments", "The River Apartments", "Marbella Park")]
        self.assertEqual(self.names(*hidden, resident()), ["Ann Sample"])

    def test_nobody_is_left_out_for_their_status(self):
        statuses = ["C", "NTV", "PR", "UE", "E", "F", "X", "P", "NEW", ""]
        given = delinquency_data.page_data(tabs([resident(status=s, residents=f"Person {s}") for s in statuses]))["residents"]
        self.assertEqual([r["status"] for r in given], statuses)

    def test_a_row_written_twice_counts_once(self):
        self.assertEqual(self.names(resident(), resident(), resident(unit="102")), ["Ann Sample", "Ann Sample"])

    def test_a_property_goes_by_its_code_or_by_its_name_when_it_has_none(self):
        given = tabs([resident(property=p) for p in ("The Villas at Ortega", "THE VILLAS AT  ORTEGA", "New Place")])
        self.assertEqual([(r["code"], r["region"]) for r in delinquency_data.page_data(given)["residents"]],
                         [("ORT", "Jacksonville"), ("ORT", "Jacksonville"), ("New Place", "Other")])

    def test_empty_rows_are_skipped(self):
        self.assertEqual(self.names(resident(), {}), ["Ann Sample"])

    def test_columns_are_found_by_name_in_any_order(self):
        given = tabs([resident()])
        given["Residents"] = [row[::-1] for row in given["Residents"]]
        self.assertEqual(delinquency_data.page_data(given)["residents"][0]["unit"], "101")

    def test_a_missing_column_is_an_error_and_not_a_page_of_zeros(self):
        given = tabs([resident()])
        given["Residents"][0][given["Residents"][0].index("total")] = "Balance"
        with self.assertRaises(web.HttpError) as caught:
            delinquency_data.page_data(given)
        self.assertEqual(caught.exception.status, 503)

    def test_an_empty_resident_tab_is_an_error(self):
        with self.assertRaises(web.HttpError):
            delinquency_data.page_data({"Del": [], "Residents": []})


class AsOfTest(unittest.TestCase):
    def as_of(self, *stamps):
        return delinquency_data.page_data(tabs([resident()], stamps))["asOf"]

    def test_midnight_is_not_noon(self):
        self.assertEqual(self.as_of("12/28/2026, 12:03 AM"), "2026-12-28T00:03:00-03:00")
        self.assertEqual(self.as_of("12/28/2026, 12:03 PM"), "2026-12-28T12:03:00-03:00")
        self.assertEqual(self.as_of("1/2/2026, 1:05 PM"), "2026-01-02T13:05:00-03:00")

    def test_the_narrow_space_newer_programs_write_before_am(self):
        self.assertEqual(self.as_of("12/28/2026, 12:03\u202fAM"), "2026-12-28T00:03:00-03:00")

    def test_the_latest_one_counts(self):
        self.assertEqual(self.as_of("12/27/2026, 11:59 PM", "12/28/2026, 12:02 AM"), "2026-12-28T00:02:00-03:00")

    def test_unreadable_times_are_no_time(self):
        self.assertIsNone(self.as_of("yesterday", ""))

    def test_a_property_left_out_does_not_make_the_page_look_fresh(self):
        given = tabs([resident()], ["12/20/2026, 12:02 AM"])
        given["Del"].append(["Marbella Park", "Current", "$1.00", "1", "12/28/2026, 12:02 AM", "x"])
        self.assertEqual(delinquency_data.page_data(given)["asOf"], "2026-12-20T00:02:00-03:00")


class FunctionTest(WebTest):
    def setUp(self):
        super().setUp()
        self.sheet = FakeSheet(tabs([resident()]))
        self.addCleanup(self.sheet.close)
        self.patch(mock.patch.dict(os.environ, {"DELINQUENCY_SHEET_URL": self.sheet.url, "DELINQUENCY_SHEET_SECRET": SECRET}))
        self.port = self.serve(load_function("delinquency"))
        self.log = io.StringIO()

    def get(self, signed_in=True):
        with contextlib.redirect_stderr(self.log):
            return self.call(self.port, "GET", headers={"Cookie": cookie_at(time.time())} if signed_in else {})

    def refused(self, status):
        """The page's sentence for this failure. Neither it nor the log may give anything away."""
        got, _, body = self.get()
        self.assertEqual(got, status)
        self.assertEqual(list(body), ["error"])
        for private in (SECRET, self.sheet.url, self.sheet.book, "Ann Sample"):
            self.assertNotIn(private, body["error"] + self.log.getvalue())
        return body["error"]

    def test_nobody_gets_anything_without_signing_in(self):
        now = time.time()
        for which, cookie in {"none": {}, "wrong": {"Cookie": "monthly_session=9999999999." + "0" * 64},
                              "expired": {"Cookie": cookie_at(now - web.MAX_AGE - 1)}}.items():
            for method in ("GET", "POST", "DELETE", "HEAD", "PUT"):
                with self.subTest(f"{method}, cookie {which}"):
                    status, _, body = self.call(self.port, method, body={}, headers={"X-Monthly": "1", **cookie})
                    self.assertEqual(status, 401)
                    self.assertNotIn("Ann Sample", json.dumps(body, default=str))
        self.assertEqual(self.sheet.asked, 0)

    def test_the_monthly_password_opens_it(self):
        status, headers, body = self.get()
        self.assertEqual((status, body["residents"][0]["residents"]), (200, "Ann Sample"))
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIsNone(headers["Access-Control-Allow-Origin"])

    def test_not_set_up_yet(self):
        for name in ("DELINQUENCY_SHEET_URL", "DELINQUENCY_SHEET_SECRET"):
            with self.subTest(name), mock.patch.dict(os.environ, {name: " "}):
                self.assertIn("not set up", self.refused(500))
                self.assertIn(name, self.log.getvalue())

    def test_values_pasted_with_a_line_break_still_work(self):
        pasted = {"DELINQUENCY_SHEET_URL": f"\ufeff{self.sheet.url}\n", "DELINQUENCY_SHEET_SECRET": f"{SECRET}\r\n"}
        with mock.patch.dict(os.environ, pasted):
            self.assertEqual(self.get()[0], 200)

    def test_a_wrong_secret(self):
        with mock.patch.dict(os.environ, {"DELINQUENCY_SHEET_SECRET": "another"}):
            self.refused(503)

    def test_a_sheet_that_answers_with_a_web_page(self):
        self.sheet.raw = b"<html>Sign in to Google</html>"
        self.refused(503)

    def test_a_sheet_that_answers_with_something_else(self):
        for raw in (b"[]", b'{"ok":true}', b'{"ok":true,"tabs":{"Residents":7}}', b'{"ok":true,"tabs":{"Residents":[7]}}'):
            with self.subTest(raw):
                self.sheet.raw = raw
                self.refused(503)

    def test_a_sheet_that_cannot_be_reached(self):
        self.sheet.close()
        self.refused(503)

    # ---- the sheet itself, without its script
    def without_the_script(self, address=None):
        return mock.patch.dict(os.environ, {"DELINQUENCY_SHEET_URL": address or self.sheet.book, "DELINQUENCY_SHEET_SECRET": ""})

    def test_the_sheet_itself_gives_the_same_as_its_script(self):
        self.sheet.tabs = tabs([resident(unit="03B2", residents="Zo\u00eb Sample", notes='says "Friday", maybe\nor not'), resident(property="Marbella Park")])
        by_the_script = self.get()[2]
        with self.without_the_script():
            status, _, body = self.get()
        self.assertEqual((status, body), (200, by_the_script))
        self.assertEqual((len(body["residents"]), body["asOf"]), (1, "2026-12-28T00:03:00-03:00"))

    def test_the_sheets_address_as_the_browser_shows_it(self):
        for end in ("/", "/edit", "/edit#gid=1145142014", "/edit?gid=1145142014#gid=1145142014", "/edit?usp=sharing"):
            with self.subTest(end), self.without_the_script(self.sheet.book + end):
                self.assertEqual(self.get()[0], 200)

    def test_a_sheet_that_asks_to_sign_in(self):
        self.sheet.raw = b"<html>Sign in to Google</html>"
        with self.without_the_script():
            self.refused(503)

    def test_the_sheet_itself_cannot_be_reached(self):
        self.sheet.close()
        with self.without_the_script():
            self.refused(503)


if __name__ == "__main__":
    unittest.main()
