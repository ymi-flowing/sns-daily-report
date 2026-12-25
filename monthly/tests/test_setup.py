"""The Setup page's function: the EQ file, the CapEx budgets and the typed settings, over real HTTP
against the imitation of GitHub. All data is made up.
"""
import base64
import io
import json
import os
import shutil
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import openpyxl

from monthly import runs, setup_data
from monthly.github_store import REPO
from monthly.properties import load_properties
from monthly.state import data_paths
from monthly.tests.fake_github import FakeGitHub
from monthly.tests.make_sample_data import delinquency
from monthly.tests.test_report_api import STATE_RE, PAGE, sources
from monthly.tests.test_state import engine
from monthly.tests.web_base import HEADER, WebTest, cookie_at, load_function

DATA = "monthly-data"
CODE = "49thStr"
CODES = list(load_properties())
ACCOUNT = "1750-0030"


def book(sheets) -> bytes:
    """An .xlsx file with these sheets: {name: rows}."""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for row in rows:
            ws.append(row)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def eq_bytes(equity=1000000, names=("49th", "The Vista")) -> bytes:
    return book({"Sheet1": [["Name", "Equity", "Units", "Pref rate", "Pref amount"],
                            *[[name, equity + i, 100 + i, 0.05, 5000] for i, name in enumerate(names)]]})


def capex_bytes(amount=1200, columns=("49th", "East")) -> bytes:
    return book({"Summary": [[None, *columns], [f"{ACCOUNT} Appliances", *[amount] * len(columns)],
                             ["Total Capex", *[amount] * len(columns)]]})


def with_member(content: bytes, name: str, data: bytes, method=zipfile.ZIP_DEFLATED) -> bytes:
    out = io.BytesIO(content)
    with zipfile.ZipFile(out, "a") as archive:
        archive.writestr(zipfile.ZipInfo(name), data, compress_type=method)
    return out.getvalue()


class SetupTest(WebTest):
    def setUp(self):
        super().setUp()
        self.fake = FakeGitHub()
        self.addCleanup(self.fake.close)
        self.patch(mock.patch.dict(os.environ, {"GITHUB_TOKEN": self.fake.token, "GITHUB_API_URL": self.fake.url}))
        self.fake.push({"README.md": b"data\n"}, DATA)
        self.port = self.serve(load_function("monthly_setup"))
        self.cookie = {"Cookie": cookie_at(time.time())}
        self.minutes = 0
        self.patch(mock.patch.object(setup_data, "stamp", self.stamp))

    def stamp(self):
        self.minutes += 1
        return f"2026-06-01T00:{self.minutes:02d}:00.000Z"

    def post(self, body):
        status, _, answer = self.call(self.port, "POST", "/api/monthly_setup", body, {**self.cookie, **HEADER})
        return status, answer

    def upload(self, kind, content, confirm=False, year=None, file="made-up.xlsx"):
        body = {"kind": kind, "file": file, "data": base64.b64encode(content).decode(), "confirm": confirm}
        if year is not None:
            body["year"] = year
        return self.post(body)

    def saved(self, kind, content, **more):
        status, answer = self.upload(kind, content, confirm=True, **more)
        self.assertEqual(status, 200, answer)
        return answer

    def settings(self, new, was, code=CODE):
        return self.post({"code": code, "settings": new, "was": was})

    def get(self):
        status, _, answer = self.call(self.port, "GET", "/api/monthly_setup", headers=self.cookie)
        return status, answer

    def put(self, files: dict):
        self.fake.push({path: data if isinstance(data, bytes) else json.dumps(data).encode()
                        for path, data in files.items()}, DATA)

    def stored(self, path):
        data = self.fake.files(DATA).get(path)
        return None if data is None else json.loads(data)

    def head(self):
        return self.fake.head(DATA)


class Uploading(SetupTest):
    def test_without_confirm_it_shows_what_was_found_and_saves_nothing(self):
        before = self.head()
        status, answer = self.upload("eq", eq_bytes())
        self.assertEqual(status, 200, answer)
        self.assertEqual(sorted(answer), ["found", "replaces", "workbook"])
        self.assertEqual(answer["found"], {code: code in (CODE, "TV") for code in CODES})
        self.assertEqual(answer["replaces"], [])
        self.assertEqual(answer["workbook"]["file"], "made-up.xlsx")
        self.assertEqual(answer["workbook"]["sheets"][0]["rows"][1][0], "49th")
        status, answer = self.upload("capex", capex_bytes(), year=2026)
        self.assertEqual(answer["found"], {code: code in (CODE, "EAST") for code in CODES})
        self.assertEqual(self.head(), before)

    def test_confirm_saves_the_file_as_it_is_and_a_copy_in_one_commit(self):
        content, before = eq_bytes(), self.head()
        answer = self.saved("eq", content, file="C:\\fakepath/dir\\EQ\x00 \u2028Unit" + "x" * 200 + ".xlsx")
        self.assertTrue(answer["saved"])
        self.assertEqual(self.fake.files(DATA)["setup/eq-unit.xlsx"], content)
        kept = self.stored("setup/eq-unit.json")
        self.assertEqual(sorted(kept), ["at", "file", "workbook"])
        self.assertEqual(kept["at"], "2026-06-01T00:01:00.000Z")
        self.assertEqual(kept["file"], ("EQ Unit" + "x" * 200)[:120])
        self.assertEqual(kept["workbook"], answer["workbook"])
        commit = self.fake.commits[self.head()]
        self.assertEqual((commit["message"], commit["parents"]), ("Setup: EQ file", [before]))
        self.assertIn("setup/eq-unit.json", data_paths(CODE, "2026-09"))

    def test_a_budget_is_saved_for_its_year_only(self):
        first, second = capex_bytes(1), capex_bytes(2)
        self.saved("capex", first, year=2026)
        kept = self.fake.files(DATA)["setup/capex-budget-2026.json"]
        self.saved("capex", second, year=2027)
        files = self.fake.files(DATA)
        self.assertEqual((files["setup/capex-budget-2026.json"], files["setup/capex-budget-2026.xlsx"]), (kept, first))
        self.assertEqual(files["setup/capex-budget-2027.xlsx"], second)
        self.assertEqual(self.fake.commits[self.head()]["message"], "Setup: CapEx budget 2027")
        self.assertIn("setup/capex-budget-2027.json", data_paths(CODE, "2027-01"))

    def test_the_wrong_kind_of_file_is_named(self):
        before = self.head()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "dq.xlsx"
            delinquency(path, "Sample Gardens", "2026-09", "single")
            other = path.read_bytes()
        hidden = openpyxl.load_workbook(io.BytesIO(eq_bytes()))
        hidden.create_sheet("Cover")
        hidden["Sheet1"].sheet_state = "hidden"
        unseen = io.BytesIO()
        hidden.save(unseen)
        for kind, content, sentence in (
                ("eq", capex_bytes(), "This looks like a CapEx budget file. An EQ Unit file was expected."),
                ("capex", eq_bytes(), "This looks like an EQ Unit file. A CapEx budget file was expected."),
                ("eq", other, "This is not an EQ Unit file."),
                ("capex", other, "This is not a CapEx budget file."),
                ("eq", unseen.getvalue(), "This is not an EQ Unit file."),
                ("eq", eq_bytes(names=("Sample",)), "None of the nine properties is in this EQ Unit file."),
                ("capex", capex_bytes(columns=("Sample",)), "None of the nine properties has a column in this CapEx budget file.")):
            with self.subTest(sentence=sentence):
                status, answer = self.upload(kind, content, confirm=True, year=2026 if kind == "capex" else None)
                self.assertEqual((status, answer["error"]), (400, sentence))
        self.assertEqual(self.head(), before)

    def test_a_year_outside_the_range_or_in_the_wrong_place_is_refused(self):
        for kind, year in (("capex", 2019), ("capex", 2101), ("capex", None), ("capex", "2026"),
                           ("capex", 2026.5), ("capex", True), ("eq", 2026)):
            with self.subTest(kind=kind, year=year):
                status, answer = self.upload(kind, capex_bytes() if kind == "capex" else eq_bytes(), True, year)
                self.assertEqual(status, 400, answer)
        for year in (2020, 2100):
            self.saved("capex", capex_bytes(), year=year)

    def test_requests_that_are_not_shaped_right_are_refused(self):
        good = {"kind": "eq", "file": "a.xlsx", "data": base64.b64encode(eq_bytes()).decode(), "confirm": False}
        for change in ({"kind": "coc"}, {"kind": []}, {"file": 5}, {"file": "a/\x01"}, {"data": None}, {"data": "?!"},
                       {"confirm": "yes"}, {"code": CODE}):
            with self.subTest(change=list(change)):
                self.assertEqual(self.post({**good, **change})[0], 400)
        self.assertEqual(self.post({})[0], 400)

    def test_a_file_that_cannot_be_opened_is_refused_and_no_copy_is_left_on_disk(self):
        folders = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folders)
        self.patch(mock.patch.object(tempfile, "tempdir", str(folders)))
        damaged = io.BytesIO()
        with zipfile.ZipFile(damaged, "w") as archive:
            archive.writestr("[Content_Types].xml", "<not closed")
        for content in (b"not a zip", damaged.getvalue(), eq_bytes()[:200],
                        with_member(eq_bytes(), "xl/more.bin", b"0" * 100, zipfile.ZIP_BZIP2)):
            status, answer = self.upload("eq", content, confirm=True)
            self.assertEqual((status, answer["error"]), (400, "This file could not be opened."))
        self.assertEqual(self.upload("eq", eq_bytes())[0], 200)
        self.assertEqual(list(folders.iterdir()), [])

    def test_limits_on_size_unpacked_size_cells_and_what_is_kept(self):
        before = self.head()
        wide = openpyxl.load_workbook(io.BytesIO(eq_bytes()))
        wide["Sheet1"]["XFD1048576"] = 1
        far = io.BytesIO()
        wide.save(far)
        long = book({"Sheet1": [["Name", "Equity", "Units"], ["49th", 1, 1, *["y" * 30000] * 60]]})
        for content, word in ((b"0" * (3 * 1024 * 1024 + 1), "3 MB"),
                              (with_member(eq_bytes(), "xl/more.bin", bytes(50 * 1024 * 1024)), "too large"),
                              (far.getvalue(), "empty rows"),
                              (long, "too much")):
            status, answer = self.upload("eq", content, confirm=True)
            self.assertEqual(status, 400, answer)
            self.assertIn(word, answer["error"])
        self.assertEqual(self.head(), before)


class Replacing(SetupTest):
    TYPED = {"equity": {"value": 5}, "units": {"value": 6}, "prefRates": {"value": [0.07]},
             "prefAmount": {"value": 8}, "prefBasis": {"value": "actual/360"},
             "capexBudget": {"2026": {"value": {ACCOUNT: 9}}, "2027": {"value": {ACCOUNT: 10}}}}

    def test_it_lists_the_typed_values_the_upload_would_replace(self):
        self.saved("eq", eq_bytes())
        for code in (CODE, "SJ"):  # SJ is in neither file
            self.assertEqual(self.settings({"typed": self.TYPED}, {}, code)[0], 200)
        before = self.head()
        status, answer = self.upload("eq", eq_bytes(2))
        self.assertEqual(answer["replaces"], [{"code": CODE, "field": field, "value": self.TYPED[field]["value"]}
                                              for field in ("equity", "units", "prefRates", "prefAmount", "prefBasis")])
        status, answer = self.upload("capex", capex_bytes(), year=2027)
        self.assertEqual(answer["replaces"], [{"code": CODE, "field": "capexBudget", "value": {ACCOUNT: 10}}])
        self.assertEqual(self.head(), before)
        self.assertEqual(self.saved("capex", capex_bytes(), year=2027)["replaces"], answer["replaces"])

    def test_a_typed_value_that_a_newer_file_already_replaced_is_not_listed(self):
        self.assertEqual(self.settings({"typed": {"equity": {"value": 5}}}, {})[0], 200)
        self.saved("eq", eq_bytes())
        self.assertEqual(self.upload("eq", eq_bytes(2))[1]["replaces"], [])


class Saving(SetupTest):
    def test_the_server_stamps_values_that_changed_and_keeps_the_others(self):
        history = {"2026-05": {"run": "1", "amounts": {ACCOUNT: 1}}}
        self.put({f"settings/{CODE}.json": {"settings": {}, "capexHistory": history}})
        first = {"typed": {"equity": {"value": 5, "at": "1999-01-01T00:00:00Z"}, "units": {"value": 6},
                           "capexBudget": {"2026": {"value": {ACCOUNT: 9}}}}, "combineRent": False}
        status, answer = self.settings(first, {})
        self.assertEqual(status, 200, answer)
        at = "2026-06-01T00:01:00.000Z"
        stored = {"typed": {"equity": {"value": 5, "at": at}, "units": {"value": 6, "at": at},
                            "capexBudget": {"2026": {"value": {ACCOUNT: 9}, "at": at}}}, "combineRent": False}
        self.assertEqual(answer, {"settings": stored})
        self.assertEqual(self.stored(f"settings/{CODE}.json"), {"settings": stored, "capexHistory": history})
        self.assertEqual(self.fake.commits[self.head()]["message"], f"Setup: settings for {CODE}")

        second = json.loads(json.dumps(stored))
        second["typed"]["equity"] = {"value": 7, "at": at}
        second["typed"]["units"] = {"value": 6.0, "at": "2030-01-01T00:00:00Z"}
        status, answer = self.settings(second, stored)
        typed = answer["settings"]["typed"]
        self.assertEqual((typed["equity"], typed["units"]["at"], typed["capexBudget"]["2026"]["at"]),
                         ({"value": 7, "at": "2026-06-01T00:02:00.000Z"}, at, at))

    def test_null_and_an_empty_budget_remove_the_entry(self):
        _, answer = self.settings({"typed": {"equity": {"value": 5}, "units": {"value": 6},
                                             "capexBudget": {"2026": {"value": {ACCOUNT: 9}}}}}, {})
        _, answer = self.settings({"typed": {"equity": {"value": None}, "units": {"value": 6},
                                             "capexBudget": {"2026": {"value": {}}}}}, answer["settings"])
        self.assertEqual(list(answer["settings"]["typed"]), ["units"])
        self.assertEqual(self.stored(f"settings/{CODE}.json")["settings"], answer["settings"])

    def test_the_whole_shape_of_today_is_accepted_and_stored(self):
        new = {"typed": {}, "principal": {"2026-09": -12.5}, "combineRent": True,
               "projections": {"ops": {"2026-09": {"ni": -1, "ni_capex": 2.5, "ni_capex_principal": 3}}, "inv": {}},
               "leasing": {"months": {"2026-09": {"prospects": 10, "applicants": 4, "signed": 3, "renewals": 2,
                                                  "ntv": 1, "budgetOcc": 0.93}}, "prior": None, "budget": 0.65}}
        self.assertEqual(self.settings(new, {}), (200, {"settings": new}))

    def test_anything_else_is_refused_and_named(self):
        before = self.head()
        month = "2026-09"
        for new, named in (
                ({"other": 1}, "other"),
                ({"typed": {"name": {"value": 1}}}, "typed.name"),
                ({"typed": {"equity": 5}}, "typed.equity"),
                ({"typed": {"equity": {}}}, "typed.equity.value"),
                ({"typed": {"equity": {"value": 1, "by": "x"}}}, "typed.equity.by"),
                ({"typed": {"equity": {"value": "5"}}}, "typed.equity.value"),
                ({"typed": {"equity": {"value": True}}}, "typed.equity.value"),
                ({"typed": {"equity": {"value": -1}}}, "typed.equity.value"),
                ({"typed": {"equity": {"value": 1e11}}}, "typed.equity.value"),
                ({"typed": {"equity": {"value": float("nan")}}}, "typed.equity.value"),
                ({"typed": {"equity": {"value": 10 ** 400}}}, "typed.equity.value"),
                ({"typed": {"units": {"value": 1.5}}}, "typed.units.value"),
                ({"typed": {"units": {"value": 10001}}}, "typed.units.value"),
                ({"typed": {"prefRates": {"value": [1.5]}}}, "typed.prefRates.value"),
                ({"typed": {"prefRates": {"value": [0.1] * 5}}}, "typed.prefRates.value"),
                ({"typed": {"prefBasis": {"value": "365"}}}, "typed.prefBasis.value"),
                ({"typed": {"capexBudget": {"2019": {"value": {}}}}}, "typed.capexBudget.2019"),
                ({"typed": {"capexBudget": {"2026": {"value": {"1750": 1}}}}}, "typed.capexBudget.2026.value.1750"),
                ({"principal": {"2026-13": 1}}, "principal.2026-13"),
                ({"principal": {month: None}}, f"principal.{month}"),
                ({"projections": {"plan": {}}}, "projections.plan"),
                ({"projections": {"ops": {month: {"x": 1}}}}, f"projections.ops.{month}.x"),
                ({"leasing": {"months": {month: {"budgetOcc": 93}}}}, f"leasing.months.{month}.budgetOcc"),
                ({"leasing": {"prior": 59}}, "leasing.prior"),
                ({"leasing": []}, "leasing"),
                ({"combineRent": 1}, "combineRent")):
            with self.subTest(named=named, new=str(new)[:80]):
                status, answer = self.settings(new, {})
                self.assertEqual(status, 400, answer)
                self.assertTrue(answer["error"].endswith(f": {named}"), answer["error"])
        for body in ({"code": "XX", "settings": {}, "was": {}}, {"code": [], "settings": {}, "was": {}},
                     {"code": CODE, "settings": [], "was": {}}, {"code": CODE, "settings": {}, "was": None}):
            self.assertEqual(self.post(body)[0], 400, body)
        months = [f"{year}-{m:02d}" for year in range(2000, 2100) for m in range(1, 13)]
        row = {"ni": 1234567.25, "ni_capex": 1234567.25, "ni_capex_principal": 1234567.25}
        huge = {"projections": {which: {month: row for month in months} for which in ("ops", "inv")}}
        self.assertEqual(self.settings(huge, {}), (400, {"error": "These settings are too large to save."}))
        self.assertEqual(self.head(), before)

    def test_a_save_over_someone_elses_change_is_409_with_what_is_stored(self):
        _, first = self.settings({"typed": {"equity": {"value": 5}}, "combineRent": True}, {})
        stored, before = first["settings"], self.head()
        status, answer = self.settings({"combineRent": False}, {})
        self.assertEqual((status, answer["settings"]), (409, stored))
        self.assertEqual(answer["error"], "Someone else changed these settings. Check them and save again.")
        # what was asked for is what is stored already: an earlier answer may have been lost
        self.assertEqual(self.settings({"combineRent": True, "typed": {"equity": {"value": 5}}}, {}),
                         (200, {"settings": stored}))
        self.assertEqual(self.head(), before)
        # `was` may differ in the order of its keys and in the times
        was = {"combineRent": True, "typed": {"equity": {"at": "x", "value": 5}}}
        self.assertEqual(self.settings({"combineRent": False}, was)[0], 200)


class Reading(SetupTest):
    def test_it_gives_the_files_the_settings_of_all_nine_and_the_workbooks(self):
        status, answer = self.get()
        self.assertEqual((status, answer), (200, {"files": {"eq": None, "capex": {}},
                                                  "settings": {code: {} for code in CODES},
                                                  "workbooks": {"eq": None, "capex": {}}}))
        eq = self.saved("eq", eq_bytes())["workbook"]
        capex = self.saved("capex", capex_bytes(), year=2027, file="budget.xlsx")["workbook"]
        self.settings({"combineRent": False}, {}, "EAST")
        status, answer = self.get()
        self.assertEqual(answer["files"], {"eq": {"file": "made-up.xlsx", "at": "2026-06-01T00:01:00.000Z"},
                                           "capex": {"2027": {"file": "budget.xlsx", "at": "2026-06-01T00:02:00.000Z"}}})
        self.assertEqual(answer["workbooks"], {"eq": eq, "capex": {"2027": capex}})
        self.assertEqual(answer["settings"]["EAST"], {"combineRent": False})

    def test_a_file_that_is_listed_but_cannot_be_read_is_503(self):
        self.saved("eq", eq_bytes())
        self.fake.moved[f"/repos/{REPO}/contents/setup/eq-unit.json"] = f"/repos/{REPO}/contents/nothing"
        self.assertEqual(self.get()[0], 503)

    def test_without_the_data_branch_everything_is_503(self):
        del self.fake.refs[DATA]
        self.assertEqual(self.get()[0], 503)
        self.assertEqual(self.upload("eq", eq_bytes())[0], 503)
        self.assertEqual(self.upload("eq", eq_bytes(), confirm=True)[0], 503)
        self.assertEqual(self.settings({}, {})[0], 503)


class UntilTheReport(SetupTest):
    """Upload both files, type a value, upload newer files: the draft's report uses the right one each time."""

    def test_the_report_follows(self):
        reports = self.serve(load_function("monthly_report"))
        month = runs.month_choices(runs.today())[1]
        year = int(month[:4])
        run = self.fake.add_run(CODE, month)
        self.fake.finish(run)
        meta = {"code": CODE, "month": month, "run": str(run), "warnings": [], "capex": {}}
        self.fake.attach_draft(run, {"report.html": PAGE, "meta.json": json.dumps(meta).encode(),
                                     **{f"source/{kind}.xlsx": data for kind, data in sources().items()}})

        def used():
            status, _, page = self.call(reports, "GET", f"/api/monthly_report?run={run}", headers=self.cookie)
            self.assertEqual(status, 200, page)
            got = engine(json.loads(STATE_RE.search(page).group(1)))
            return got["S"]["equity"], got["S"]["capexBudget"], got["w"]

        self.assertEqual(used(), (0, {}, [f"No {year} budget", "This property is not in the EQ file"]))
        self.saved("eq", eq_bytes(1000000))
        self.saved("capex", capex_bytes(1200), year=year)
        self.assertEqual(used(), (1000000, {ACCOUNT: 1200}, []))

        typed = {"typed": {"equity": {"value": 7}, "capexBudget": {str(year): {"value": {ACCOUNT: 8}}}}}
        status, answer = self.settings(typed, {})
        self.assertEqual(status, 200, answer)
        self.assertEqual(used(), (7, {ACCOUNT: 8}, []))

        self.assertEqual([r["value"] for r in self.saved("eq", eq_bytes(2000000))["replaces"]], [7])
        self.assertEqual(used(), (2000000, {ACCOUNT: 8}, []))
        self.assertEqual(len(self.saved("capex", capex_bytes(3400), year=year)["replaces"]), 1)
        self.assertEqual(used(), (2000000, {ACCOUNT: 3400}, []))


if __name__ == "__main__":
    unittest.main()
