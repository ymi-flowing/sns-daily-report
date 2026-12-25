"""The Setup page's function: the EQ file, the CapEx budgets and the typed settings, over real HTTP
against the imitation of GitHub. All data is made up.
"""
import base64
import datetime as dt
import gzip
import http.client
import io
import json
import os
import re
import shutil
import tempfile
import time
import tracemalloc
import unittest
import urllib.parse
import zipfile
from pathlib import Path
from unittest import mock

import openpyxl
import openpyxl.styles

from monthly import runs, setup_data
from monthly.build_report import read_upload, read_xlsx
from monthly.github_store import REPO
from monthly.properties import load_properties
from monthly.state import data_paths, only_property
from monthly.tests.fake_github import FakeGitHub
from monthly.tests import make_sample_data
from monthly.tests.make_sample_data import delinquency
from monthly.tests.test_report_api import STATE_RE, PAGE, sources
from monthly.tests.test_state import base_state, engine
from monthly.tests.web_base import HEADER, WebTest, cookie_at, load_function

DATA = "monthly-data"
CODE = "49thStr"
CODES = list(load_properties())
ACCOUNT = "1750-0030"
CANNOT_OPEN = "This file could not be opened."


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


def rewritten(content: bytes, member: str, change) -> bytes:
    """The file with one of its parts changed by change(text)."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(content)) as old, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as new:
        for name in old.namelist():
            data = old.read(name)
            new.writestr(name, change(data.decode()).encode() if name == member else data)
    return out.getvalue()


def with_rows(rows: str) -> bytes:
    """An EQ file whose sheet holds this XML after its own rows."""
    return rewritten(eq_bytes(), "xl/worksheets/sheet1.xml", lambda xml: xml.replace("</sheetData>", rows + "</sheetData>"))


def many_sheets(xml: str, count: int) -> str:
    """workbook.xml with count entries that all point at the first sheet's part."""
    one = re.search(r"<sheet [^>]*/>", xml)[0]
    more = "".join(one.replace('name="Sheet1"', f'name="S{i}"').replace('sheetId="1"', f'sheetId="{i}"')
                   for i in range(2, count + 1))
    return xml.replace(one, one + more)


def reencoded(content: bytes, member: str, change) -> bytes:
    """The file with the bytes of one part changed by change(bytes); a new part is made from b""."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(content)) as old, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as new:
        for name in [*old.namelist(), *([] if member in old.namelist() else [member])]:
            data = old.read(name) if name in old.namelist() else b""
            new.writestr(name, change(data) if name == member else data)
    return out.getvalue()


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

    def upload(self, kind, content, confirm=False, year=None, file="made-up.xlsx", seen="not-seen"):
        body = {"kind": kind, "file": file, "data": base64.b64encode(content).decode(), "confirm": confirm}
        if year is not None:
            body["year"] = year
        if confirm:
            body["seen"] = seen
        return self.post(body)

    def confirmed(self, kind, content, **more):
        """A preview, then its confirmation."""
        status, preview = self.upload(kind, content, **more)
        self.assertEqual(status, 200, preview)
        return self.upload(kind, content, confirm=True, seen=preview["seen"], **more)

    def saved(self, kind, content, **more):
        status, answer = self.confirmed(kind, content, **more)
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
        self.assertEqual(sorted(answer), ["found", "lost", "replaces", "seen", "workbook"])
        self.assertEqual(answer["lost"], [])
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
        self.assertEqual(kept["file"], ("EQ Unit" + "x" * 200)[:115] + ".xlsx")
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
                       {"confirm": "yes"}, {"code": CODE},
                       {"confirm": True}, {"confirm": True, "seen": 5}):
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
                              (with_member(eq_bytes(), "xl/more.bin", bytes(10 * 1024 * 1024)), "once unpacked"),
                              (far.getvalue(), "empty rows"),
                              (with_rows('<row r="1000000000000"><c><v>1</v></c></row>'), "empty rows"),
                              (long, "too much")):
            status, answer = self.upload("eq", content)
            self.assertEqual(status, 400, answer)
            self.assertIn(word, answer["error"])
        self.assertEqual(self.head(), before)

    def test_small_files_that_would_fill_the_memory(self):
        merged = rewritten(eq_bytes(), "xl/worksheets/sheet1.xml", lambda xml: xml.replace(
            "</sheetData>", '</sheetData><mergeCells count="1"><mergeCell ref="A5:XFD1048576"/></mergeCells>'))
        status, answer = self.upload("eq", merged)  # merged ranges are not built at all
        self.assertEqual((status, answer["found"][CODE]), (200, True))

        small = "<row>" + "<c/>" * 3200 + "</row>"
        for content, word in ((rewritten(eq_bytes(), "xl/workbook.xml", lambda xml: many_sheets(xml, 2000)), "too many sheets"),
                              (with_rows(small * 1000), "once unpacked"),  # 3.2 million cells
                              (with_rows("<row>" + "<c/>" * 1_000_000 + "</row>"), "empty rows")):
            started = time.monotonic()
            status, answer = self.upload("eq", content)
            self.assertEqual(status, 400, answer)
            self.assertIn(word, answer["error"])
            self.assertLess(time.monotonic() - started, 5)

    def assert_refused_before_anything_is_built(self, content, sentence):
        """Whatever the speed of the computer: nothing is read by openpyxl, and memory stays small."""
        body = {"kind": "eq", "file": "a.xlsx", "data": base64.b64encode(content).decode()}
        with mock.patch.object(setup_data, "read_upload", side_effect=AssertionError("it was read")):
            tracemalloc.start()
            try:
                status, answer = self.post(body)
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
        self.assertEqual((status, answer.get("error")), (400, sentence))
        self.assertLess(peak, 100 * 1024 * 1024)

    def test_parts_that_would_fill_the_memory_when_built(self):
        sheet, good = "xl/worksheets/sheet1.xml", eq_bytes()

        def entity(data):
            row = b"<row>" + b"&a;" * 2000 + b"</row>"
            return (b'<!DOCTYPE worksheet [<!ENTITY a "' + b"<c/>" * 1000 + b'">]>'
                    + data.replace(b"</sheetData>", row + b"</sheetData>"))

        styles = reencoded(good, "xl/styles.xml",
                           lambda data: data.replace(b"</cellXfs>", b"<xf/>" * 1_800_000 + b"</cellXfs>"))
        one_part = rewritten(reencoded(good, sheet, lambda d: d.replace(b"</worksheet>", b"<a/>" * 100_000 + b"</worksheet>")),
                             "xl/workbook.xml", lambda xml: many_sheets(xml, 60))
        many_tags = reencoded(good, sheet, lambda d: d.replace(b"</worksheet>", b"<a/>" * 700_000 + b"</worksheet>"))
        too_much = "This file holds too much to be used. Remove the sheets that are not needed and try again."
        for content, sentence in (
                (reencoded(good, sheet, entity), CANNOT_OPEN),
                (reencoded(good, "docProps/core.xml", lambda d: b"<!DOCTYPE x>" + d), CANNOT_OPEN),
                (reencoded(good, "xl/other.xml", lambda d: b'<!ENTITY a "b">'), CANNOT_OPEN),
                (reencoded(good, sheet, lambda d: d.decode().encode("utf-16")), CANNOT_OPEN),
                (reencoded(good, sheet, lambda d: d.decode().encode("utf-16-le")), CANNOT_OPEN),
                (reencoded(good, sheet, lambda d: (" " + d.decode()).encode("utf-16-be")), CANNOT_OPEN),
                (styles, too_much), (many_tags, too_much),
                (one_part, "This file has two tabs that point to the same sheet. Save it again in Excel and try again.")):
            with self.subTest(sentence=sentence, size=len(content)):
                self.assert_refused_before_anything_is_built(content, sentence)

    def test_the_binary_parts_excel_adds_are_not_taken_for_utf16(self):
        printer = "Printer".encode("utf-16-le") + bytes(200)  # how a printer settings part starts
        status, answer = self.upload("eq", reencoded(eq_bytes(), "xl/printerSettings/printerSettings1.bin",
                                                     lambda data: printer))
        self.assertEqual(status, 200, answer)

    def test_a_long_pref_rate_text_is_refused_at_once(self):
        for text in ("1" * 30000 + "x", "1 " * 15000):
            content = book({"Sheet1": [["Name", "Equity", "Units", "Pref rate"], ["49th", 1, 1, text]]})
            started = time.monotonic()
            status, answer = self.upload("eq", content)
            self.assertEqual((status, answer.get("error")),
                             (400, "The pref rate of 49th St Apartments in this file is not right."))
            self.assertLess(time.monotonic() - started, 8)  # it took over 20 seconds

    def test_a_long_file_name_keeps_its_ending(self):
        self.saved("eq", eq_bytes(), file="x" * 200 + ".XLSX")
        self.assertEqual(self.stored("setup/eq-unit.json")["file"], "x" * 115 + ".XLSX")

    def test_two_visible_eq_tabs_are_refused(self):
        rows = [["Name", "Equity", "Units"], ["49th", 1, 1]]
        status, answer = self.upload("eq", book({"One": rows, "Two": rows}))
        self.assertEqual((status, answer["error"]),
                         (400, "This file has several EQ Unit tabs. Delete all but one and try again."))

    def test_an_upload_of_the_file_in_use_says_so(self):
        self.assertNotIn("same", self.saved("eq", eq_bytes()))
        status, preview = self.upload("eq", eq_bytes())
        self.assertIs(preview["same"], True)
        self.assertIs(self.upload("eq", eq_bytes(), confirm=True, seen=preview["seen"])[1]["same"], True)
        self.assertNotIn("same", self.upload("eq", eq_bytes(2))[1])

    def test_an_upload_is_read_as_the_tool_reads_a_file(self):
        with tempfile.TemporaryDirectory() as folder:
            make_sample_data.make(Path(folder))
            wb = openpyxl.Workbook()
            ws = wb.active
            ws["C3"], ws["A6"], ws["B7"] = "#N/A", dt.datetime(2026, 9, 1), True
            ws["H20"].font = openpyxl.styles.Font(bold=True)
            wb.create_sheet("Away").sheet_state = "hidden"
            wb.save(Path(folder) / "odd.xlsx")
            for path in sorted(Path(folder).glob("*.xlsx")):
                with self.subTest(file=path.name):
                    self.assertEqual(read_upload(path.read_bytes(), path.name, 10 ** 6, 10 ** 7), read_xlsx(path))

    def test_the_same_file_again_changes_nothing(self):
        content = eq_bytes()
        first = self.saved("eq", content)
        self.assertEqual(self.settings({"typed": {"equity": {"value": 5}}}, {})[0], 200)
        before = self.head()
        status, preview = self.upload("eq", content)
        self.assertEqual((preview["replaces"], preview["lost"]), ([], []))
        for seen in (preview["seen"], "from an answer that was lost"):
            status, answer = self.upload("eq", content, confirm=True, seen=seen)
            self.assertEqual((status, answer["saved"], answer["workbook"]), (200, True, first["workbook"]))
        self.assertEqual(self.head(), before)

    def test_properties_the_new_file_no_longer_has_are_named(self):
        self.saved("eq", eq_bytes(names=("49th", "The Vista", "San Jose")))
        self.assertEqual(self.upload("eq", eq_bytes(2))[1]["lost"], ["SJ"])

    def test_of_several_budget_tabs_only_one_called_summary_will_do(self):
        def budget(amount):
            return [[None, "49th"], [f"{ACCOUNT} Appliances", amount], ["Total Capex", amount]]

        status, answer = self.upload("capex", book({"One": budget(1), "Two": budget(2)}), year=2026)
        self.assertEqual((status, answer["error"]),
                         (400, "This file has several budget tabs. Name the one to use Summary and try again."))
        for sheets, amount in (({"One": budget(1), "summary": budget(2)}, 2), ({"Only": budget(3)}, 3)):
            workbook = self.saved("capex", book(sheets), year=2026)["workbook"]
            state = base_state(load_properties()[CODE], None, only_property(workbook, "capex", load_properties()[CODE]))
            state["eq"] = None
            self.assertEqual(engine(state)["S"]["capexBudget"], {ACCOUNT: amount})


class Numbers(SetupTest):
    """Every property in a file must have figures the report can read."""

    HEADS = ["Name", "Equity", "Units", "Pref rate", "Pref amount"]

    def eq(self, *row):
        return book({"Sheet1": [self.HEADS, ["49th", 9000000, 286, 0.05, 1000], ["The Morgan", *row]]})

    def test_a_property_without_good_figures_is_refused_and_named(self):
        morgan = "The Morgan At Ocala Apartments"
        before = self.head()
        for row, sentence in (
                ((None, 10), f"{morgan} has no equity in this file."),
                (("TBD", 10), f"The equity of {morgan} in this file is not right."),
                (("1.2M", 10), f"The equity of {morgan} in this file is not right."),
                ((-5, 10), f"The equity of {morgan} in this file is not right."),
                ((True, 10), f"The equity of {morgan} in this file is not right."),
                ((1e11, 10), f"The equity of {morgan} in this file is not right."),
                ((5, None), f"{morgan} has no units in this file."),
                ((5, 10.5), f"The units of {morgan} in this file are not right."),
                ((5, 10001), f"The units of {morgan} in this file are not right."),
                ((5, 10, "TBD"), f"The pref rate of {morgan} in this file is not right."),
                ((5, 10, -0.05), f"The pref rate of {morgan} in this file is not right."),
                ((5, 10, "0.5%"), f"The pref rate of {morgan} in this file is not right."),
                ((5, 10, 150), f"The pref rate of {morgan} in this file is not right."),
                ((5, 10, "1 2 3 4 5"), f"The pref rate of {morgan} in this file is not right."),
                ((5, 10, 0.05, "1.2M"), f"The pref amount of {morgan} in this file is not right."),
                ((5, 10, 0.05, -1), f"The pref amount of {morgan} in this file is not right.")):
            with self.subTest(row=row):
                status, answer = self.upload("eq", self.eq(*row))
                self.assertEqual((status, answer.get("error")), (400, sentence))
        self.assertEqual(self.head(), before)

    def test_what_is_accepted_is_what_the_engine_reads(self):
        prop = load_properties()["MOC"]
        for row, want in (((5000000, 10), (5000000, 10, [], 0)),
                          (("$5,000,000", "1,200", "6% & 6.5%", "$2,000"), (5000000, 1200, [0.06, 0.065], 2000)),
                          ((0, 0, "0.06 and 0.065", None), (0, 0, [0.06, 0.065], 0)),
                          ((7.5, 3.0, 6, 0), (7.5, 3, [0.06], 0)),
                          ((1, 1, "", ""), (1, 1, [], 0))):
            with self.subTest(row=row):
                status, answer = self.upload("eq", self.eq(*row))
                self.assertEqual(status, 200, answer)
                state = base_state(prop, only_property(answer["workbook"], "eq", prop), None)
                state["capex"] = None
                got = engine(state)["S"]
                self.assertEqual((got["equity"], got["units"], got["prefRates"], got["prefAmount"]), want)

    def test_a_budget_column_needs_amounts_and_only_numbers(self):
        def budget(account, project=None):
            return book({"Summary": [[None, "49th", "East"], [f"{ACCOUNT} Appliances", account, 1],
                                     ["1750-0200 HVAC", None, 1], ["Total", "n/a", 2], ["Project"],
                                     ["A", project, None], ["Total Capex", "n/a", 2]]})

        for content, sentence in (
                (budget(None, 5), "49th St Apartments has no budget amount in this file."),
                (budget("1,200"), "The budget of 49th St Apartments in this file is not a number in row 2."),
                (budget(5, "TBD"), "The budget of 49th St Apartments in this file is not a number in row 6."),
                (budget(True), "The budget of 49th St Apartments in this file is not a number in row 2."),
                (budget(1e11), "The budget of 49th St Apartments in this file is not a number in row 2.")):
            status, answer = self.upload("capex", content, year=2026)
            self.assertEqual((status, answer.get("error")), (400, sentence))
        self.assertEqual(self.upload("capex", budget(0, 7), year=2026)[0], 200)

    def test_a_pref_rate_of_1_is_asked_about(self):
        sentence = ("The pref rate of The Morgan At Ocala Apartments in this file is 1. "
                    "Do you mean 1% or 100%? For 1%, type 0.01.")
        for rate in (1, "1", 1.0, "6% & 1"):
            with self.subTest(rate=rate):
                status, answer = self.upload("eq", self.eq(5, 10, rate))
                self.assertEqual((status, answer.get("error")), (400, sentence))
        for rate in (0.01, "100%", 100):
            self.assertEqual(self.upload("eq", self.eq(5, 10, rate))[0], 200, rate)

    def test_an_amount_the_report_would_not_read_is_refused_and_its_row_named(self):
        def budget(*rows):
            return book({"Summary": [[None, "49th"], *rows]})

        account, end = [f"{ACCOUNT} Appliances", 5], ["Total Capex", 5]
        named = 'has an amount for 49th St Apartments, but "{}" is not an account, a project or a total.'
        for content, sentence in (
                (budget(account, ["1750-0200", 7], end), "Row 3 of the budget " + named.format("1750-0200")),
                (budget(["1750\u20130175 Flooring", 7], account, end),
                 "Row 2 of the budget " + named.format("1750\u20130175 Flooring")),
                (budget(account, ["Project B", 7], end), "Row 3 of the budget " + named.format("Project B")),
                (budget(account, ["Total"], ["Docks", "1,200"], end), "Row 4 of the budget " + named.format("Docks")),
                (budget(account, end, ["1750-0250 Lights", 7]),
                 "Row 4 of the budget " + named.format("1750-0250 Lights")),
                (budget(account, [None, 7], end), "Row 3 of the budget has an amount for 49th St Apartments but no label.")):
            with self.subTest(sentence=sentence):
                status, answer = self.upload("capex", content, year=2026)
                self.assertEqual((status, answer.get("error")), (400, sentence))
        fine = budget(account, ["A note"], [None, 0], ["Total", 5], ["Project"], ["Roof", 7], ["Total Projects", 7],
                      ["Total Capex", 12])
        self.assertEqual(self.upload("capex", fine, year=2026)[0], 200)


class Replacing(SetupTest):
    TYPED = {"equity": {"value": 5}, "units": {"value": 6}, "prefRates": {"value": [0.07]},
             "prefAmount": {"value": 8}, "prefBasis": {"value": "actual/360"},
             "capexBudget": {"2026": {"value": {ACCOUNT: 9}}, "2027": {"value": {ACCOUNT: 10}}}}

    def typed_in(self, code=CODE):
        return self.stored(f"settings/{code}.json")["settings"]["typed"]

    def type_in(self, *codes):
        for code in codes:
            status, answer = self.settings({"typed": self.TYPED, "combineRent": False}, {}, code)
            self.assertEqual(status, 200, answer)

    def test_confirm_removes_the_typed_values_it_lists_in_the_same_commit(self):
        history = {"2026-05": {"run": "1", "amounts": {ACCOUNT: 1}}}
        self.put({f"settings/{CODE}.json": {"settings": {}, "capexHistory": history}})
        self.saved("eq", eq_bytes())
        self.type_in(CODE, "SJ")  # SJ is in neither file
        before, sj = self.head(), self.stored("settings/SJ.json")
        status, preview = self.upload("eq", eq_bytes(2))
        fields = ("equity", "units", "prefRates", "prefAmount", "prefBasis")
        self.assertEqual(preview["replaces"],
                         [{"code": CODE, "field": f, "value": self.TYPED[f]["value"]} for f in fields])
        self.assertEqual(self.head(), before)

        answer = self.saved("eq", eq_bytes(2))
        self.assertEqual(answer["replaces"], preview["replaces"])
        self.assertEqual(self.fake.commits[self.head()]["parents"], [before])
        self.assertEqual(list(self.typed_in()), ["capexBudget"])
        kept = self.stored(f"settings/{CODE}.json")
        self.assertEqual((kept["capexHistory"], kept["settings"]["combineRent"]), (history, False))
        self.assertEqual(self.stored("settings/SJ.json"), sj)

        answer = self.saved("capex", capex_bytes(), year=2027)
        self.assertEqual(answer["replaces"], [{"code": CODE, "field": "capexBudget", "value": {ACCOUNT: 10}}])
        self.assertEqual(list(self.typed_in()["capexBudget"]), ["2026"])
        self.saved("capex", capex_bytes(), year=2026)
        self.assertEqual(self.typed_in(), {})

    def assert_refused_with_a_fresh_preview(self, kind, content, preview):
        before = self.head()
        status, answer = self.upload(kind, content, confirm=True, seen=preview["seen"])
        self.assertEqual(status, 409, answer)
        self.assertEqual(answer["error"], "Something changed since you checked this file. "
                                          "Check it again and confirm.")
        self.assertEqual(self.head(), before)
        fresh = self.upload(kind, content)[1]
        self.assertEqual({k: v for k, v in answer.items() if k != "error"}, fresh)
        return answer

    def test_a_value_typed_since_the_preview_is_409(self):
        preview = self.upload("eq", eq_bytes())[1]
        self.assertEqual(self.settings({"typed": {"equity": {"value": 5}}}, {})[0], 200)
        answer = self.assert_refused_with_a_fresh_preview("eq", eq_bytes(), preview)
        self.assertEqual(answer["replaces"], [{"code": CODE, "field": "equity", "value": 5}])
        self.assertEqual(self.upload("eq", eq_bytes(), confirm=True, seen=answer["seen"])[0], 200)

    def test_a_colleagues_upload_since_the_preview_is_409(self):
        preview = self.upload("eq", eq_bytes())[1]
        self.saved("eq", eq_bytes(7))
        self.assert_refused_with_a_fresh_preview("eq", eq_bytes(), preview)

    def test_a_preview_confirms_only_what_it_showed(self):
        preview = self.upload("eq", eq_bytes())[1]
        before = self.head()
        status, answer = self.upload("eq", eq_bytes(2), confirm=True, seen=preview["seen"])
        self.assertEqual((status, self.head()), (409, before))
        self.assertEqual(self.upload("eq", eq_bytes(2), confirm=True, seen=answer["seen"])[0], 200)
        preview = self.upload("capex", capex_bytes(), year=2026)[1]
        before = self.head()
        self.assertEqual(self.upload("capex", capex_bytes(), confirm=True, seen=preview["seen"], year=2027)[0], 409)
        self.assertEqual(self.head(), before)

    def test_the_branch_moving_during_confirm(self):
        content = eq_bytes()  # made again a second later, its bytes would differ
        preview = self.upload("eq", content)[1]
        self.fake.on_next("PATCH", "/git/refs/", lambda: self.fake.push({"other.txt": b"x"}, DATA))
        status, answer = self.upload("eq", content, confirm=True, seen=preview["seen"])
        self.assertEqual(status, 200, answer)
        self.assertIn("other.txt", self.fake.files(DATA))

        preview = self.upload("eq", eq_bytes(2))[1]
        theirs = {"settings": {"typed": {"units": {"value": 4, "at": "2026-07-01T00:00:00Z"}}}}
        self.fake.on_next("PATCH", "/git/refs/", lambda: self.put({f"settings/{CODE}.json": theirs}))
        status, answer = self.upload("eq", eq_bytes(2), confirm=True, seen=preview["seen"])
        self.assertEqual((status, answer["replaces"]), (409, [{"code": CODE, "field": "units", "value": 4}]))
        self.assertEqual(self.stored(f"settings/{CODE}.json"), theirs)
        self.assertEqual(self.fake.files(DATA)["setup/eq-unit.xlsx"], content)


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
        self.assertEqual(answer, {"settings": stored, "files": {"eq": None, "capex": {}}})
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
        self.assertEqual(self.settings(new, {}), (200, {"settings": new, "files": {"eq": None, "capex": {}}}))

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
        self.saved("eq", eq_bytes(names=("The Vista",)))  # says nothing about this property
        before = self.head()
        files = {"eq": {"file": "made-up.xlsx", "at": "2026-06-01T00:02:00.000Z"}, "capex": {}}
        self.assertEqual(self.settings({"combineRent": True, "typed": {"equity": {"value": 5}}}, {}),
                         (200, {"settings": stored, "files": files}))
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

    def test_it_is_compressed_when_that_is_accepted(self):
        self.saved("eq", eq_bytes())
        plain = self.get()[1]
        for accept, encoding in (("br, gzip", "gzip"), ("gzip;q=0", None)):
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            self.addCleanup(conn.close)
            conn.request("GET", "/api/monthly_setup", headers={**self.cookie, "Accept-Encoding": accept})
            answer = conn.getresponse()
            data = answer.read()
            self.assertEqual((answer.status, answer.headers["Content-Encoding"], answer.headers["Vary"]),
                             (200, encoding, "Accept-Encoding"))
            self.assertEqual(json.loads(gzip.decompress(data) if encoding else data), plain)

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


class Downloading(SetupTest):
    def download(self, query, **headers):
        return self.call(self.port, "GET", f"/api/monthly_setup?{query}", headers={**self.cookie, **headers})

    def test_the_file_in_use_comes_back_as_it_was_uploaded_under_its_name(self):
        eq, budget = eq_bytes(), capex_bytes()
        name = 'EQ "Unit" \u05e9\u05dc\u05d5\u05dd.xlsx'
        self.saved("eq", eq_bytes(9))
        self.saved("eq", eq, file=name)
        self.saved("capex", budget, year=2027, file="budget.xlsx")
        for query, content, stored in (("file=eq", eq, name), ("file=capex&year=2027", budget, "budget.xlsx")):
            status, headers, body = self.download(query, **{"Accept-Encoding": "gzip"})
            self.assertEqual((status, body, headers["Content-Encoding"]), (200, content, None))
            self.assertEqual(headers["Content-Type"],
                             "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            plain = re.sub(r'[^ -~]|["\\]', "_", stored)
            self.assertEqual(headers["Content-Disposition"],
                             f'attachment; filename="{plain}"; filename*=UTF-8\'\'{urllib.parse.quote(stored, safe="")}')

    def test_a_file_that_was_never_uploaded_is_404(self):
        self.assertEqual(self.download("file=eq")[::2], (404, {"error": "There is no EQ file yet."}))
        self.saved("capex", capex_bytes(), year=2026)
        self.assertEqual(self.download("file=capex&year=2027")[::2], (404, {"error": "There is no 2027 budget yet."}))

    def test_wrong_parameters_are_400(self):
        for query in ("file=other", "file=", "year=2027", "file=capex", "file=capex&year=2019", "file=capex&year=02027",
                      "file=capex&year=x", "file=eq&year=2027", "file=eq&more=1"):
            with self.subTest(query=query):
                self.assertEqual(self.download(query)[0], 400)

    def test_a_listed_file_that_cannot_be_read_is_503(self):
        self.saved("eq", eq_bytes())
        for name in ("eq-unit.xlsx", "eq-unit.json"):
            self.fake.moved = {f"/repos/{REPO}/contents/setup/{name}": f"/repos/{REPO}/contents/nothing"}
            self.assertEqual(self.download("file=eq")[0], 503, name)

    def test_it_needs_a_signed_in_person(self):
        self.saved("eq", eq_bytes())
        self.assertEqual(self.call(self.port, "GET", "/api/monthly_setup?file=eq")[0], 401)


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

        # the same number as before, typed again, counts again
        status, answer = self.settings({"typed": {"equity": {"value": 7}}}, self.get()[1]["settings"][CODE])
        self.assertEqual(status, 200, answer)
        self.assertEqual(used(), (7, {ACCOUNT: 3400}, []))


if __name__ == "__main__":
    unittest.main()
