"""The app's own Excel files: made, downloaded, edited and imported again, over real HTTP against the
imitation of GitHub. All data is made up.
"""
import copy
import datetime as dt
import io
import json
import re
import subprocess
import unittest
from unittest import mock

import openpyxl
from openpyxl.utils import coordinate_to_tuple, get_column_letter

from monthly import runs
from monthly.build_report import read_upload
from monthly.github_store import DataStore
from monthly.properties import load_properties
from monthly.setup_files import ACCOUNTS, capex_file, eq_file
from monthly.setup_import import to_known_layout
from monthly.state import load_state
from monthly.tests.test_setup import DATA, SetupTest, book, capex_bytes, eq_bytes, rewritten
from monthly.tests.test_state import ENGINE
from monthly.web import HttpError

PROPS = load_properties()
NAMES = [prop.name for prop in PROPS.values()]
VISTA, MORGAN = PROPS["TV"].name, PROPS["MOC"].name
EQ_TAB, CAPEX_TAB, HELP_TAB = "Equity and pref", "CapEx budget", "How to fill this in"
FIRST_EQ, FIRST_ACCOUNT = 6, 7  # the first rows under the headings
LAST_ACCOUNT = FIRST_ACCOUNT + 23
NOW = dt.datetime(2026, 12, 26, 3, 0, tzinfo=dt.timezone.utc)  # still Dec 25 in New York

ROWS = {code: {"equity": 1000000 + i, "units": 100 + i, "prefRates": [], "prefAmount": 0, "prefBasis": "30/360"}
        for i, code in enumerate(PROPS)}
ROWS["TV"].update(prefRates=[0.0575], prefAmount=250000.5)
ROWS["MOC"].update(prefRates=[0.06, 0.065], prefAmount=400000, prefBasis="actual/360")
DATA_2026 = {"accounts": {"1750-0030": {code: 100.25 + i for i, code in enumerate(PROPS)}, "1750-0200": {"TV": 0}},
             "names": {}, "projects": {"Roof": {"TV": 5000}, "Pool": {"TV": 70.125, "MOC": 1}}}


def sheet(content, tab=None):
    wb = openpyxl.load_workbook(io.BytesIO(content))
    return wb[tab] if tab else wb.worksheets[0]


def edited(content: bytes, change) -> bytes:
    """The file after change(its first sheet), as a person could leave it."""
    wb = openpyxl.load_workbook(io.BytesIO(content))
    change(wb.worksheets[0])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def with_cells(content: bytes, **cells) -> bytes:
    return edited(content, lambda ws: [ws.__setitem__(cell, value) for cell, value in cells.items()])


def with_results(content: bytes, result) -> bytes:
    """The file as Excel saves it: every formula with a result (here a wrong one, to show it is not read)."""
    return rewritten(content, "xl/worksheets/sheet1.xml",
                     lambda xml: re.sub(r"(</f>)<v\s*/>|(</f>)<v></v>", f"</f><v>{result}</v>", xml))


def read(content: bytes, name="made-up.xlsx"):
    return read_upload(content, name, 10 ** 6, 10 ** 7)


def engines(states: list) -> list:
    """What buildSettings of engine.js makes of each state."""
    script = ("const E=require(process.argv[1]);const s=JSON.parse(require('fs').readFileSync(0,'utf8'));"
              "process.stdout.write(JSON.stringify(s.map(E.buildSettings)))")
    run = subprocess.run(["node", "-e", script, str(ENGINE)], input=json.dumps(states), capture_output=True,
                         encoding="utf-8", check=True)
    return json.loads(run.stdout)


class TheFiles(unittest.TestCase):
    def test_a_blank_eq_file_has_the_nine_properties_and_no_number(self):
        ws = sheet(eq_file(None))
        self.assertEqual(ws.title, EQ_TAB)
        self.assertEqual([" ".join(c.value.split()) for c in ws[FIRST_EQ - 1]],
                         ["Property", "Equity", "Units", "Pref rate 1", "Pref rate 2", "Pref amount", "Pref calculated",
                          "Pref per month (By days: for 30 days)"])
        rows = list(ws.iter_rows(min_row=FIRST_EQ, values_only=True))
        self.assertEqual([row[0] for row in rows], NAMES)
        self.assertEqual({v for row in rows for v in row[1:7]}, {None})
        self.assertTrue(all(row[7].startswith("=") for row in rows))

    def test_a_blank_budget_has_every_account_and_property_and_no_number(self):
        ws = sheet(capex_file(2027, None))
        self.assertEqual((ws.title, ws["A4"].value, ws["B4"].value), (CAPEX_TAB, "Year", 2027))
        self.assertEqual([c.value for c in ws[FIRST_ACCOUNT - 1]], ["Account", *NAMES])
        self.assertEqual([c.value for c in ws[FIRST_ACCOUNT - 2]], [None, *[p.capex_column for p in PROPS.values()]])
        labels = [ws.cell(r, 1).value for r in range(FIRST_ACCOUNT, ws.max_row + 1)]
        self.assertEqual(len(ACCOUNTS), 24)
        self.assertEqual(labels, [*[f"{code} {name}" for code, name in ACCOUNTS.items()], "Total accounts", "Projects",
                                  "A", "B", "C", "D", "Total projects", "Total CapEx"])
        for row in ws.iter_rows(min_row=FIRST_ACCOUNT, min_col=2):
            for cell in row:
                self.assertTrue(cell.value is None or str(cell.value).startswith("="), cell.coordinate)
        self.assertEqual([ws.cell(r, 3).value for r in (31, 37, 38)], ["=SUM(C7:C30)", "=SUM(C33:C36)", "=C31+C37"])

    def test_only_the_cells_to_fill_in_can_be_changed(self):
        columns = [get_column_letter(c) for c in range(2, 11)]
        want = {EQ_TAB: {f"{c}{r}" for c in "BCDEFG" for r in range(FIRST_EQ, FIRST_EQ + 9)},
                CAPEX_TAB: {"B4", *[f"{c}{r}" for c in columns for r in (*range(7, 31), *range(33, 37))],
                            *[f"A{r}" for r in range(33, 37)]}, HELP_TAB: set()}
        for content in (eq_file(None), eq_file(ROWS), capex_file(2026, None), capex_file(2026, DATA_2026)):
            for ws in openpyxl.load_workbook(io.BytesIO(content)):
                self.assertTrue(ws.protection.sheet)
                self.assertIsNone(ws.protection.password)
                free = {c.coordinate for row in ws.iter_rows() for c in row if not c.protection.locked}
                self.assertEqual(free, want[ws.title])

    def test_every_cell_to_fill_in_is_checked_by_excel_with_a_short_message(self):
        for content in (eq_file(None), capex_file(2026, None)):
            ws = sheet(content)
            rules = ws.data_validations.dataValidation
            for row in ws.iter_rows():
                for cell in row:
                    if not cell.protection.locked:
                        self.assertEqual(sum(cell.coordinate in rule.sqref for rule in rules), 1, cell.coordinate)
            for rule in rules:
                self.assertTrue(rule.showErrorMessage and rule.error)
                # Excel calls a file with longer ones damaged
                self.assertLessEqual(max(len(rule.errorTitle or ""), len(rule.promptTitle or "")), 32)
                self.assertLessEqual(max(len(rule.error), len(rule.prompt or "")), 255)

    def test_they_print_on_one_page_wide_with_the_headings_in_view(self):
        for content, corner in ((eq_file(None), "B6"), (capex_file(2026, None), "B7")):
            ws = sheet(content)
            self.assertEqual((ws.freeze_panes, ws.page_setup.orientation, ws.page_setup.fitToWidth,
                              ws.sheet_properties.pageSetUpPr.fitToPage), (corner, "landscape", 1, True))

    def test_more_accounts_and_projects_than_usual_get_their_own_rows(self):
        data = {"accounts": {"1750-0120": {"TV": 5}, "1750-0270": {"TV": 6}}, "names": {"1750-0120": "Irrigation"},
                "projects": {name: {"TV": i} for i, name in enumerate(("B", "Roof", "Pool", "Gym", "=1+1"), start=1)}}
        content = capex_file(2026, data)
        ws = sheet(content)
        labels = [ws.cell(r, 1).value for r in range(FIRST_ACCOUNT, ws.max_row + 1)]
        self.assertEqual((labels[11], labels[25]), ("1750-0120 Irrigation", "1750-0270 Other"))
        self.assertEqual(labels[28:33], ["B", "Roof", "Pool", "Gym", "=1+1"])
        column = [p.code for p in PROPS.values()].index("TV") + 1
        rows = to_known_layout(read(content), "capex", 2026)["sheets"][0]["rows"]
        self.assertEqual({row[0]: row[1] for row in rows if row[0] and row[1:] not in ([], [None])},
                         {"1750-0120 Irrigation": 5, "1750-0270 Other": 6, "B": 1, "Roof": 2, "Pool": 3, "Gym": 4, "=1+1": 5})
        self.assertEqual(ws.cell(FIRST_ACCOUNT + 11, column + 1).value, 5)
        few = sheet(capex_file(2026, {"accounts": {}, "names": {}, "projects": {"C": {"TV": 1}, "Roof": {}}}))
        self.assertEqual([few.cell(r, 1).value for r in range(33, 37)], ["C", "Roof", "D", "A"])


class RoundTrip(SetupTest):
    """Download the current numbers, import them unchanged: nothing changes for any property."""

    MONTH = "2026-09"

    def setUp(self):
        super().setUp()
        self.patch(mock.patch.object(runs, "now", lambda: NOW))

    def download(self, query):
        status, headers, body = self.call(self.port, "GET", f"/api/monthly_setup?{query}", headers=self.cookie)
        self.assertEqual(status, 200, body)
        return body

    def used(self):
        """What the reports of all nine use, by the page's own code."""
        store = DataStore(runs.github())
        states = [load_state(store, {"code": code, "month": self.MONTH, "run": "1"}, "draft") for code in PROPS]
        keys = ("equity", "units", "prefRates", "prefRate", "prefAmount", "prefBasis", "capexBudget", "capexProjects")
        return {code: {k: s.get(k) for k in keys} for code, s in zip(PROPS, engines(states))}

    def fill(self):
        """Today's two layouts for all nine, and typed values for some."""
        heads = ["Name", "Equity", "Units", "Pref rate", "Pref amount", "Principal paid monthly",
                 "Principal paid (30 days)", "Principal paid (31 days)"]
        pref = {"TV": (0.0525, 310111.25, 1356.74, None, None), "EAST": ("0.0625 & 0.0675", 530333.45, None, 57.5, 59.4),
                "ROP": (7, 90000, 525, None, None), "ORT": ("6.25%", 80000.1, None, 1, 1), "SJ": (0, 0)}
        self.saved("eq", book({"Sheet1": [[], heads, *[
            [prop.eq_name, 1000000.55 + i, 100 + i, *pref.get(code, ())] for i, (code, prop) in enumerate(PROPS.items())]]}))
        codes = ["49th", "MP", "TV", "MOC", "MUSO", "ORT", "SJ", "AP", "ROP", "East"]
        labels = [f"{code} {name}" for code, name in ACCOUNTS.items()]
        self.saved("capex", book({"Summary": [
            ["INVESTING ACTIVITIES"], [None, *codes],
            *[[label, *[None if (r + c) % 3 == 0 else 0 if (r + c) % 7 == 0 else 1000.126 * r + c for c in range(10)]]
              for r, label in enumerate(labels)],
            ["Total", *[1] * 10], [], ["Project"], ["A", 5000, 1, 7.125], ["Roof work", None, 1, 8, None, 0], ["C"], ["D", *[3] * 10],
            ["Total Projects"], [], ["Total Capex"]]}), year=2026)
        typed = {"TV": {"equity": 7.25, "units": 8, "prefRates": [0.04, 0.05], "prefAmount": 9, "prefBasis": "actual/360",
                        "capexBudget": {"1750-0030": 4.5, "1750-0270": 6}},
                 "MOC": {"prefRates": [0.0625], "prefAmount": 1000.1}, "MUSO": {"prefBasis": "actual/360"},
                 "EAST": {"prefBasis": "30/360"}}
        for code, values in typed.items():
            entries = {k: {"value": v} for k, v in values.items() if k != "capexBudget"}
            if "capexBudget" in values:
                entries["capexBudget"] = {"2026": {"value": values["capexBudget"]}}
            status, answer = self.settings({"typed": entries}, {}, code)
            self.assertEqual(status, 200, answer)

    def test_a_round_trip_changes_nothing_for_any_property(self):
        self.fill()
        before = self.used()
        self.assertEqual((before["TV"]["equity"], before["TV"]["prefRates"], before["EAST"]["prefRates"]),
                         (7.25, [0.04, 0.05], [0.0625, 0.0675]))
        self.assertEqual((before["ORT"]["prefBasis"], before["EAST"]["prefBasis"]), ("actual/360", "30/360"))
        self.assertEqual(before["MOC"]["capexProjects"], {"D": 3})
        eq = self.download("download=eq&numbers=current")
        budget = self.download("download=capex&year=2026&numbers=current")
        # straight from the server, then as Excel saves them: with results, which are wrong here
        for change in (lambda content: content, lambda content: with_results(content, 98765)):
            content = change(eq)
            answer = self.saved("eq", content)
            self.assertEqual(self.fake.files(DATA)["setup/eq-unit.xlsx"], content)
            self.assertEqual(answer["found"], dict.fromkeys(PROPS, True))
            self.saved("capex", change(budget), year=2026)
            self.assertEqual(self.used(), before)
        self.assertEqual({code: s["typed"] for code, s in self.get()[1]["settings"].items() if s},
                         {code: {} for code in ("TV", "MOC", "MUSO", "EAST")})
        again = [sheet(self.download(q)) for q in ("download=eq&numbers=current", "download=capex&year=2026&numbers=current")]
        for old, new in zip((eq, budget), again):
            self.assertEqual(list(sheet(old).values), list(new.values))

    def test_typed_values_count_by_the_rule_of_the_reports(self):
        late, early = "2027-01-01T00:00:00Z", "2025-01-01T00:00:00Z"
        self.saved("eq", eq_bytes(names=("49th", "The Vista")))
        self.saved("capex", capex_bytes(columns=("49th", "TV")), year=2026)
        for code, at in (("49thStr", early), ("TV", late), ("SJ", early)):  # SJ is in neither file
            typed = {"equity": {"value": 5, "at": at}, "units": {"value": 6, "at": at},
                     "capexBudget": {"2026": {"value": {"1750-0200": 7}, "at": at}}}
            self.put({f"settings/{code}.json": {"settings": {"typed": typed}}})
        before = self.used()
        self.assertEqual([before[code]["equity"] for code in ("49thStr", "TV", "SJ", "AP")], [1000000, 5, 5, 0])
        ws = sheet(self.download("download=eq&numbers=current"))
        rows = {row[0]: row[1:3] for row in ws.iter_rows(min_row=FIRST_EQ, values_only=True)}
        self.assertEqual([rows[PROPS[c].name] for c in ("49thStr", "TV", "SJ", "AP")],
                         [(1000000, 100), (5, 6), (5, 6), (None, None)])
        ws = sheet(self.download("download=capex&year=2026&numbers=current"))
        amounts = {label: row for label, *row in ws.iter_rows(min_row=FIRST_ACCOUNT, max_row=LAST_ACCOUNT, values_only=True)}
        at = {code: i for i, code in enumerate(PROPS)}
        self.assertEqual([amounts["1750-0030 Appliances"][at[c]] for c in ("49thStr", "TV", "SJ", "AP")], [1200, None, None, None])
        self.assertEqual([amounts["1750-0200 HVAC Replacement"][at[c]] for c in ("49thStr", "TV", "SJ", "AP")], [None, 7, 7, None])

    def test_without_a_file_what_is_typed_is_filled_and_the_rest_is_blank(self):
        self.settings({"typed": {"prefRates": {"value": [0.05]}, "prefAmount": {"value": 1200},
                                 "capexBudget": {"2027": {"value": {"1750-0030": 9}}}}}, {}, "SJ")
        ws = sheet(self.download("download=eq&numbers=current"))
        rows = {row[0]: row[1:7] for row in ws.iter_rows(min_row=FIRST_EQ, values_only=True)}
        self.assertEqual(rows.pop(PROPS["SJ"].name), (None, None, 0.05, None, 1200, "Monthly"))
        self.assertEqual(set(rows.values()), {(None,) * 6})
        for year, want in ((2026, []), (2027, [9])):
            ws = sheet(self.download(f"download=capex&year={year}&numbers=current"))
            values = [v for row in ws.iter_rows(min_row=FIRST_ACCOUNT, min_col=2, values_only=True) for v in row]
            self.assertEqual([v for v in values if isinstance(v, (int, float))], want)

    def test_more_rates_than_the_file_has_room_for(self):
        self.settings({"typed": {"prefRates": {"value": [0.01, 0.02, 0.03]}}}, {}, "TV")
        status, _, answer = self.call(self.port, "GET", "/api/monthly_setup?download=eq&numbers=current", headers=self.cookie)
        self.assertEqual((status, answer["error"]), (400, f"{VISTA} has 3 pref rates and the file has room for two. "
                                                          "Combine them in its settings first."))

    def test_the_names_of_the_downloads(self):
        kind = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        for query, name in (("download=eq&numbers=current", "EQ and pref - current - 2026-12-25.xlsx"),
                            ("download=eq&numbers=blank", "EQ and pref - blank.xlsx"),
                            ("download=capex&year=2027&numbers=blank", "CapEx budget 2027 - blank.xlsx"),
                            ("download=capex&year=2026&numbers=current", "CapEx budget 2026 - current - 2026-12-25.xlsx")):
            status, headers, body = self.call(self.port, "GET", f"/api/monthly_setup?{query}", headers=self.cookie)
            self.assertEqual((status, headers["Content-Type"]), (200, kind))
            self.assertIn(f'filename="{name}"', headers["Content-Disposition"])
            self.assertIn("December 25, 2026", sheet(body)["A2"].value)

    def test_wrong_parameters_and_strangers(self):
        for query in ("download=other&numbers=blank", "download=eq", "download=eq&numbers=all", "download=capex&numbers=blank",
                      "download=capex&year=2019&numbers=blank", "download=capex&year=x&numbers=blank",
                      "download=eq&numbers=blank&year=2026", "download=eq&numbers=blank&more=1", "download=eq&file=eq&numbers=blank"):
            with self.subTest(query=query):
                self.assertEqual(self.call(self.port, "GET", f"/api/monthly_setup?{query}", headers=self.cookie)[0], 400)
        self.assertEqual(self.call(self.port, "GET", "/api/monthly_setup?download=eq&numbers=blank")[0], 401)


class Importing(SetupTest):
    def rows(self, kind, content, year=None):
        status, answer = self.upload(kind, content, year=year)
        self.assertEqual(status, 200, answer)
        return answer["workbook"]["sheets"][0]["rows"], answer

    def test_the_basis_and_two_rates_are_written_as_the_engine_reads_them(self):
        rows, answer = self.rows("eq", eq_file(ROWS))
        self.assertEqual(rows[0], ["Name", "Equity", "Units", "Pref rate", "Pref amount", "Principal paid monthly",
                                   "Principal paid (30 days)", "Principal paid (31 days)"])
        self.assertEqual([row[0] for row in rows[1:]], [prop.eq_name for prop in PROPS.values()])
        vista, morgan = (next(row for row in rows if row[0] == PROPS[code].eq_name) for code in ("TV", "MOC"))
        self.assertEqual((vista[3], len(vista)), (0.0575, 6))
        self.assertEqual((morgan[3], morgan[5]), ("0.06 & 0.065", None))
        self.assertEqual([type(v) for v in morgan[6:]], [float, float])
        self.assertEqual(answer["found"], dict.fromkeys(PROPS, True))

    def test_a_property_left_blank_is_not_in_the_file(self):
        content = edited(eq_file(ROWS), lambda ws: [ws.cell(FIRST_EQ + 1, c).__setattr__("value", None) for c in range(2, 8)])
        rows, answer = self.rows("eq", content)
        self.assertEqual([code for code, there in answer["found"].items() if not there], ["TV"])
        self.assertNotIn(PROPS["TV"].eq_name, [row[0] for row in rows])
        data = copy.deepcopy(DATA_2026)
        for amounts in (*data["accounts"].values(), *data["projects"].values()):
            amounts.pop("TV", None)
        rows, answer = self.rows("capex", capex_file(2026, data), 2026)
        self.assertEqual([code for code, there in answer["found"].items() if not there], ["TV"])
        self.assertNotIn("TV", rows[0])

    def test_todays_two_layouts_go_through_as_they_are(self):
        for kind, content in (("eq", eq_bytes()), ("capex", capex_bytes())):
            workbook = read(content)
            self.assertIs(to_known_layout(workbook, kind, 2026), workbook)

    def test_numbers_typed_as_text_that_are_clear(self):
        content = with_cells(eq_file(ROWS), B7="1,200,000", C7=" 1,050 ", D7="5%", E7="0.065", F7="$ 5,000.50", G7="by days")
        rows, _ = self.rows("eq", content)
        self.assertEqual(rows[2][:5], [PROPS["TV"].eq_name, 1200000, 1050, "0.05 & 0.065", 5000.5])
        self.assertEqual(len(rows[2]), 8)
        rows, _ = self.rows("capex", with_cells(capex_file(2026, DATA_2026), B4="2026", B7="$1,200", B8="7"), 2026)
        self.assertEqual((rows[1][1], rows[2][1]), (1200, 7))

    def assert_refused(self, kind, content, sentence, year=None):
        with self.subTest(sentence=sentence):
            status, answer = self.upload(kind, content, year=year)
            self.assertEqual((status, answer.get("error")), (400, sentence))

    def assert_each_refused(self, kind, content, cases, year=None):
        """cases: ({cell: value}, sentence). The cells are changed as they are read, which is quicker."""
        good = read(content)
        for cells, sentence in cases:
            with self.subTest(cells=cells):
                workbook = copy.deepcopy(good)
                rows = workbook["sheets"][0]["rows"]
                for cell, value in cells.items():
                    r, c = coordinate_to_tuple(cell)
                    rows += [[] for _ in range(r - len(rows))]
                    rows[r - 1] += [None] * (c - len(rows[r - 1]))
                    rows[r - 1][c - 1] = value
                with self.assertRaises(HttpError) as refused:
                    to_known_layout(workbook, kind, year)
                self.assertEqual((refused.exception.status, str(refused.exception)), (400, sentence))

    def test_an_eq_file_that_is_not_clear_is_refused_and_the_cell_is_named(self):
        good, again = eq_file(ROWS), " Download the file again and fill in that one."
        percent = "must be a percentage from 0% to 100%, such as 6%."
        self.assert_each_refused("eq", good, (
                ({"A7": "The Vista"}, 'Cell A7 holds "The Vista", which is not the full name of a property in the app.'),
                ({"A8": VISTA}, f"{VISTA} is there twice, in cells A7 and A8."),
                ({"B7": "TBD"}, f'Cell B7 (equity of {VISTA}) holds "TBD", which is not a number.'),
                ({"B7": "1.2M"}, f'Cell B7 (equity of {VISTA}) holds "1.2M", which is not a number.'),
                ({"B7": "1,20"}, f'Cell B7 (equity of {VISTA}) holds "1,20", which is not a number.'),
                ({"B7": "5%"}, f'Cell B7 (equity of {VISTA}) holds "5%", which is not a number.'),
                ({"B7": True}, f'Cell B7 (equity of {VISTA}) holds "TRUE", which is not a number.'),
                ({"B7": {"__date": "2026-05-01"}}, f'Cell B7 (equity of {VISTA}) holds "2026-05-01", which is not a number.'),
                ({"B7": "#REF!"}, f'Cell B7 (equity of {VISTA}) holds "#REF!", which is not a number.'),
                ({"B7": -1}, f"Cell B7 (equity of {VISTA}) must be 0 or more."),
                ({"B7": 1e11}, f"Cell B7 (equity of {VISTA}) is too large."),
                ({"C7": 10.5}, f"Cell C7 (units of {VISTA}) must be a whole number."),
                ({"D7": 1.5}, f"Cell D7 (pref rate 1 of {VISTA}) {percent}"),
                ({"D7": "6"}, f"Cell D7 (pref rate 1 of {VISTA}) {percent}"),
                ({"D7": 1}, f"Cell D7 (pref rate 1 of {VISTA}) holds 1. Do you mean 1% or 100%? For 1%, type 1%."),
                ({"E7": " 1 "}, f"Cell E7 (pref rate 2 of {VISTA}) holds 1. Do you mean 1% or 100%? For 1%, type 1%."),
                ({"E7": "$5"}, f"Cell E7 (pref rate 2 of {VISTA}) {percent}"),
                ({"E7": -0.01}, f"Cell E7 (pref rate 2 of {VISTA}) {percent}"),
                ({"D7": None}, f"{VISTA} has a pref amount but no pref rate. Fill in cell D7 or empty cell F7."),
                ({"F7": None}, f"{VISTA} has a pref rate but no pref amount. Fill in cell F7 or empty the rate."),
                ({"G7": "Yearly"}, f"Cell G7 (pref calculated of {VISTA}) must be Monthly or By days."),
                ({"G7": None}, f"Cell G7 (pref calculated of {VISTA}) must be Monthly or By days."),
                ({"D5": "Rate"}, f'Cell D5 holds "Rate", which is not a heading of this file.{again}'),
                ({"D5": None}, f'The heading "Pref rate 1" is missing in row 5.{again}'),
                ({"J7": "a remark"}, "Cell J7 is outside the table. Fill in only the light yellow cells."),
                ({"A15": "Total", "B15": 5}, 'Cell A15 holds "Total", which is not the full name of a property in the app.'),
                ({"B15": 5}, "Cell A15 is empty, and there are numbers in its row.")))
        self.assert_refused("eq", with_cells(good, B7=dt.datetime(2026, 5, 1)),
                            f'Cell B7 (equity of {VISTA}) holds "2026-05-01", which is not a number.')
        self.assert_refused("eq", with_cells(good, B7=None), f"{VISTA} has no equity in this file.")
        self.assert_refused("eq", with_cells(good, C7=None), f"{VISTA} has no units in this file.")
        self.assert_refused("eq", edited(good, lambda ws: ws.delete_rows(7)),
                            f"The row of {VISTA} is missing.{again}")
        self.assert_refused("eq", eq_file(None), "This file has no numbers yet. Fill it in and import it again.")
        wb = openpyxl.load_workbook(io.BytesIO(good))
        wb.copy_worksheet(wb.worksheets[0])
        out = io.BytesIO()
        wb.save(out)
        self.assert_refused("eq", out.getvalue(), "This file has the table on two tabs. Delete one of them and try again.")

    def test_a_budget_that_is_not_clear_is_refused_and_the_cell_is_named(self):
        good, again = capex_file(2026, DATA_2026), " Download the file again and fill in that one."
        account, first = "1750-0020 Tile/Vinyl Replacement", NAMES[0]
        self.assert_each_refused("capex", good, (
                ({"C6": "Sample Gardens"}, 'Cell C6 holds "Sample Gardens", which is not the full name of a property in the app.'),
                ({"D6": VISTA}, f"{VISTA} is there twice, in cells C6 and D6."),
                ({"C6": None}, f"The column of {VISTA} is missing.{again}"),
                ({"B4": 2027}, "This file is for 2027 (cell B4), and you chose 2026. Choose 2027 or change the cell."),
                ({"B4": None}, "Cell B4 must hold the year of the budget, such as 2026."),
                ({"B4": "next"}, "Cell B4 must hold the year of the budget, such as 2026."),
                ({"A8": "1750-0020 Tiles"}, f'Cell A8 holds "1750-0020 Tiles". It should be "{account}".'),
                ({"A8": "Tiles"}, 'Cell A8 holds "Tiles", which is not a 1750 account.'),
                ({"A8": "1100-0000 Tiles"}, 'Cell A8 holds "1100-0000 Tiles", which is not a 1750 account.'),
                ({"A8": "1750-0025 Tile/Vinyl Replacement"}, f'The row "{account}" is missing.{again}'),
                ({"A9": account}, f'"{account}" is there twice, in cells A8 and A9.'),
                ({"A8": None, "B8": 5}, "Cell A8 is empty, and there are numbers in its row."),
                ({"A8": None}, f'The row "{account}" is missing.{again}'),
                ({"B8": "TBD"}, f'Cell B8 ({account}, {first}) holds "TBD", which is not a number.'),
                ({"B8": -5}, f"Cell B8 ({account}, {first}) must be 0 or more."),
                ({"C33": "5k"}, f'Cell C33 (project Roof, {VISTA}) holds "5k", which is not a number.'),
                ({"A34": " roof "}, 'Two projects are called "roof", in cells A33 and A34. Give them different names.'),
                ({"A33": None}, "Cell A33 is empty, and there are numbers in its row."),
                ({"A33": "Project roof"}, 'The project name in cell A33 cannot start with "Project", "Total" or an account '
                                          "number. Use a plain name, such as Roof."),
                ({"A33": "Total roof"}, 'The project name in cell A33 cannot start with "Project", "Total" or an account '
                                        "number. Use a plain name, such as Roof."),
                ({"A31": "Sum"}, f'The row "Total accounts" is missing.{again}'),
                ({"C32": 5}, "Cell C32 is outside the table. Fill in only the light yellow cells."),
                ({"L31": 5}, "Cell L31 is outside the table. Fill in only the light yellow cells."),
                ({"L8": 5}, "Cell L8 is outside the table. Fill in only the light yellow cells."),
                ({"A40": "1750-0270 Docks", "B40": 5}, "Cell A40 is outside the table. Fill in only the light yellow cells.")), 2026)
        self.assert_refused("capex", with_cells(good, B8="TBD"),
                            f'Cell B8 ({account}, {first}) holds "TBD", which is not a number.', 2026)
        self.assert_refused("capex", edited(good, lambda ws: ws.delete_rows(8)), f'The row "{account}" is missing.{again}', 2026)
        self.assert_refused("capex", capex_file(2026, None), "This file has no numbers yet. Fill it in and import it again.", 2026)
        # two projects of the same name are fine while one of them has no amount
        self.rows("capex", with_cells(good, A35="Roof"), 2026)

    def test_a_rate_written_as_100_percent_is_clear(self):
        rows, _ = self.rows("eq", with_cells(eq_file(ROWS), D7="100%"))
        self.assertEqual(rows[2][3], 1)

    def test_the_other_of_the_two_files_is_named(self):
        self.assert_refused("eq", capex_file(2026, DATA_2026), "This looks like a CapEx budget file. An EQ Unit file was expected.")
        self.assert_refused("capex", eq_file(ROWS), "This looks like an EQ Unit file. A CapEx budget file was expected.", 2026)

    def test_a_new_year_can_be_started_from_the_numbers_of_this_one(self):
        self.saved("capex", with_cells(capex_file(2026, DATA_2026), B4=2027), year=2027)
        self.assertEqual(list(self.get()[1]["files"]["capex"]), ["2027"])


if __name__ == "__main__":
    unittest.main()
