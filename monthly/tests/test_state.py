"""The state a report carries: set_state, state_rev and only_property, on made-up data."""
import copy
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import make_sample_data  # noqa: E402
from monthly.build_report import build, read_xlsx  # noqa: E402
from monthly.properties import load_properties  # noqa: E402
from monthly.state import only_property, script_json, set_state, state_rev  # noqa: E402

ENGINE = Path(__file__).resolve().parents[1] / "engine.js"
PROPS = load_properties()
TV = PROPS["TV"]
NASTY = '</script><b>שלום & "x"'
REPORTS = ("Trailing P&L.xlsx", "Budget Variance.xlsx", "Cash Flow Statement.xlsx", "Delinquency.xlsx",
           "General Ledger By Property.xlsx")
STATE_RE = re.compile(r'<script id="report-state" type="application/json">(.*?)</script>', re.S)

# Every figure is different and recognisable, so a leak cannot hide behind a coincidence.
EQ_ROWS = [  # name, equity, units, pref rate, pref amount, monthly principal
    ("The Vista", 11222333.44, 211, 0.0525, 310111.25, 1356.74),
    ("49th", 22333444.55, 322, 0.0575, 420222.35, 2013.56),
    ("The Village", 33444555.66, 433, "0.0625 & 0.0675", 530333.45, None),
    ("San Jose", 44555666.77, 544, None, None, None),
]
CAPEX_COLUMNS = ["49th", "TV", "East"]
CAPEX_ROWS = [  # label, then one amount per column above
    ("1750-0030 Appliances", 61111.11, 1500.25, 62222.22),
    ("1750-0200 HVAC Replacement", 63333.33, 2500.75, 64444.44),
    ("Ask East about this", None, None, None),
    ("Total", 124444.44, 4001.0, 126666.66),
    ("Project", None, None, None),
    ("A", 65555.55, 3500.5, None),
    ("Roof for 49th St", 66666.66, None, None),
    ("Total Projects", 132222.21, 3500.5, 0),
    ("Total Capex", 256666.65, 7501.5, 126666.66),
]
# Everyone's figures but The Vista's: row 0 of the EQ file and column 1 of the CapEx file.
OTHER_FIGURES = [v for row in EQ_ROWS[1:] for v in row[1:] if isinstance(v, (int, float))]
OTHER_FIGURES += [0.0625, 0.0675]
OTHER_FIGURES += [v for row in CAPEX_ROWS for i, v in enumerate(row[1:]) if i != 1 and v]
SUMS = [999888.77, 888777.66]  # totals across properties, outside the tables
OTHER_NAMES = ["49th", "The Village", "San Jose", "East", "Roof for"]


def eq_file(path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.cell(1, 2, "Equity of 49th and San Jose")
    ws.cell(1, 3, SUMS[0])
    for c, h in enumerate(["Name", "Equity", "Units", "Pref rate", "Pref amount", "Principal paid monthly"], start=2):
        ws.cell(3, c, h)
    for r, row in enumerate(EQ_ROWS, start=4):
        for c, v in enumerate(row, start=2):
            ws.cell(r, c, v)
    ws.cell(4, 9, "compare with 49th")  # a remark outside the table, on the wanted row
    ws.cell(9, 3, SUMS[1])              # an unnamed totals row
    ws.cell(3, 11, "see San Jose")      # a remark on the heading row
    ws.cell(4, 11, SUMS[0])
    old = wb.create_sheet("Old")
    old.append(["San Jose", SUMS[0]])
    wb.save(path)


def capex_file(path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.cell(1, 7, SUMS[0])
    ws.cell(2, 7, "INVESTING ACTIVITIES")
    for c, h in enumerate(CAPEX_COLUMNS, start=8):
        ws.cell(3, c, h)
    for r, row in enumerate(CAPEX_ROWS, start=4):
        for c, v in enumerate(row, start=7):
            ws.cell(r, c, v)
    ws.cell(4, 6, "East note")
    ws.cell(4, 11, SUMS[1])     # an all-properties column without a heading
    ws.cell(14, 7, "49th extra table")
    ws.cell(14, 8, SUMS[1])
    for name in ("49", "TV", "EAST"):
        tab = wb.create_sheet(name)
        tab.append(["1750-0030 Appliances", SUMS[0]])
        tab.append(["Total Capex", SUMS[1]])
    wb.save(path)


def forms(v):
    """The ways a figure could show up in a page: raw, rounded, and with thousands separators.
    Forms under four characters are left out, as they appear in any page by chance."""
    if v < 1:
        return {repr(v)}
    out = {repr(v), str(v)}
    for n in (round(v, 2), round(v, 1), round(v), int(v)):
        out |= {str(n), f"{n:,}"}
    return {f for f in out if len(f) >= 4}


def base_state(prop, eq, capex, note="A note"):
    return {"mode": "draft", "month": "2026-09", "warnings": [], "notes": {"6500-0180": note}, "capexHistory": {},
            "property": {"code": prop.code, "name": prop.name, "region": prop.region, "eqName": prop.eq_name,
                         "capexColumn": prop.capex_column},
            "settings": {"typed": {}, "principal": {}, "projections": {"ops": {}, "inv": {}},
                         "leasing": {"months": {}, "prior": None, "budget": None}, "combineRent": True},
            "eq": {"at": "2026-05-01T00:00:00Z", "workbook": eq},
            "capex": {"year": 2026, "at": "2026-05-01T00:00:00Z", "workbook": capex}}


def read_state(html):
    return json.loads(STATE_RE.search(html).group(1))


def engine(state):
    """buildSettings and reportWarnings of engine.js, run by Node."""
    script = ("const E=require(process.argv[1]);const s=JSON.parse(require('fs').readFileSync(0,'utf8'));"
              "process.stdout.write(JSON.stringify({S:E.buildSettings(s),w:E.reportWarnings(s)}))")
    run = subprocess.run(["node", "-e", script, str(ENGINE)], input=json.dumps(state), capture_output=True,
                         encoding="utf-8", check=True)
    return json.loads(run.stdout)


class StateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, cls.tmp)
        make_sample_data.make(cls.tmp / "in", property_name=TV.name)
        cls.reports = [str(cls.tmp / "in" / name) for name in REPORTS]
        eq_file(cls.tmp / "eq.xlsx")
        capex_file(cls.tmp / "capex.xlsx")
        cls.eq = read_xlsx(cls.tmp / "eq.xlsx")
        cls.capex = read_xlsx(cls.tmp / "capex.xlsx")

    def built(self, state=None):
        out = self.tmp / "report.html"
        build(self.reports, str(out), quiet=True, state=state)
        return out.read_text(encoding="utf-8")

    def test_build_without_a_state_leaves_null(self):
        html = self.built()
        self.assertIsNone(read_state(html))
        self.assertIn("function buildSettings", html)
        self.assertNotIn("/*ENGINE-JS*/", html)

    def test_build_with_a_state_refuses_the_setup_files(self):
        out = self.tmp / "refused.html"
        for name in ("EQ Unit.xlsx", "Capex Budget - Data.xlsx"):
            with self.subTest(name=name):
                with self.assertRaises(ValueError) as caught:
                    build(self.reports + [str(self.tmp / "in" / name)], str(out), quiet=True, state={"notes": {}})
                self.assertIn(name, str(caught.exception))
                self.assertFalse(out.exists())

    def test_build_without_a_state_takes_the_setup_files(self):
        out = self.tmp / "standalone.html"
        res = build([str(self.tmp / "in")], str(out), quiet=True)
        self.assertEqual(len(res["files"]), 7)

    def test_set_state_round_trips_an_awkward_note(self):
        for note in (NASTY, '<script id="report-state" type="application/json">', '<script id="report-state">x</script>',
                     "<!--<script>", "one\u2028two\u2029three"):
            with self.subTest(note=note):
                state = {"notes": {"k": note}}
                html = set_state(self.built(), state)
                self.assertEqual(read_state(html), state)
                again = {"notes": {"k": note + " and more"}}
                self.assertEqual(read_state(set_state(html, again)), again)
                self.assertEqual(set_state(set_state(html, again), state), html)
                body = STATE_RE.search(html).group(1)
                for unsafe in ("<", "\u2028", "\u2029"):
                    self.assertNotIn(unsafe, body)

    def test_set_state_changes_nothing_else(self):
        html = self.built()
        changed = set_state(html, {"notes": {}})
        self.assertEqual(changed.replace('{"notes":{}}', "null", 1), html)

    def test_set_state_needs_a_report(self):
        with self.assertRaises(ValueError):
            set_state("<html></html>", {})

    def test_state_rev(self):
        state = base_state(TV, self.eq, self.capex, NASTY)
        rev = state_rev(state)
        self.assertRegex(rev, r"^[0-9a-f]{64}$")
        self.assertEqual(state_rev(json.loads(json.dumps(state, sort_keys=True))), rev)
        self.assertEqual(state_rev(dict(reversed(list(state.items())))), rev)
        ignored = {**state, "mode": "view", "warnings": ["w"], "rev": "x", "version": 3, "finalBy": "someone"}
        self.assertEqual(state_rev(ignored), rev)
        for key, value in (("notes", {"6500-0180": "Other"}), ("settings", {}), ("eq", None), ("capex", None),
                           ("capexHistory", {"2026-08": {"1750-0030": 1}})):
            self.assertNotEqual(state_rev({**state, key: value}), rev, key)

    def test_state_rev_reads_whole_numbers_the_way_the_page_writes_them(self):
        self.assertEqual(state_rev({"notes": {}, "capexHistory": {"m": {"a": 5.0}}}),
                         state_rev({"notes": {}, "capexHistory": {"m": {"a": 5}}}))

    def test_only_property_leaves_the_input_alone(self):
        before = copy.deepcopy(self.eq), copy.deepcopy(self.capex)
        only_property(self.eq, "eq", TV)
        only_property(self.capex, "capex", TV)
        self.assertEqual((self.eq, self.capex), before)

    def test_no_other_property_in_the_built_html(self):
        state = base_state(TV, only_property(self.eq, "eq", TV), only_property(self.capex, "capex", TV))
        html = self.built(state)
        for figure in OTHER_FIGURES + SUMS:
            for form in forms(figure):
                self.assertNotIn(form, html, f"{figure} is in the page as {form}")
        carried = json.dumps([state["eq"], state["capex"]], ensure_ascii=False)
        for name in OTHER_NAMES:
            self.assertNotIn(name, carried)
        self.assertEqual([s["name"] for s in state["capex"]["workbook"]["sheets"]], ["Summary"])

        got = engine(read_state(html))
        self.assertEqual(got["S"]["equity"], EQ_ROWS[0][1])
        self.assertEqual(got["S"]["units"], EQ_ROWS[0][2])
        self.assertEqual(got["S"]["prefRates"], [EQ_ROWS[0][3]])
        self.assertEqual(got["S"]["prefAmount"], EQ_ROWS[0][4])
        self.assertEqual(got["S"]["capexBudget"], {"1750-0030": 1500.25, "1750-0200": 2500.75})
        self.assertEqual(got["S"]["capexProjects"], {"A": 3500.5})
        self.assertEqual(got["w"], [])

    def test_only_property_gives_the_same_settings_as_the_whole_files(self):
        for code in ("49thStr", "TV", "SJ", "EAST"):
            with self.subTest(code=code):
                prop = PROPS[code]
                whole = engine(base_state(prop, self.eq, self.capex))
                cut = engine(base_state(prop, only_property(self.eq, "eq", prop), only_property(self.capex, "capex", prop)))
                for key in ("equity", "units", "prefRates", "prefAmount", "prefBasis", "capexBudget", "capexProjects"):
                    self.assertEqual(cut["S"].get(key), whole["S"].get(key), key)
                self.assertEqual(cut["w"], whole["w"])

    def test_property_without_a_row_or_column_gets_nothing(self):
        prop = PROPS["MUSO"]
        eq, capex = only_property(self.eq, "eq", prop), only_property(self.capex, "capex", prop)
        got = engine(base_state(prop, eq, capex))
        self.assertEqual(got["S"]["equity"], 0)
        self.assertEqual(got["S"]["capexBudget"], {})
        self.assertEqual(got["w"], ["This property is not in the EQ file",
                                    "This property has no column in the 2026 CapEx budget file"])
        carried = json.dumps([eq, capex], ensure_ascii=False)
        for figure in OTHER_FIGURES + SUMS + [EQ_ROWS[0][1]]:
            for form in forms(figure):
                self.assertNotIn(form, carried)

    def test_the_cut_files_hold_no_figure_of_another_property(self):
        # short figures such as units turn up in any page by chance, so the cells themselves are compared
        for kind, book, own in (("eq", self.eq, EQ_ROWS[0]), ("capex", self.capex, [r[2] for r in CAPEX_ROWS])):
            cells = [v for row in only_property(book, kind, TV)["sheets"][0]["rows"] for v in row]
            numbers = {v for v in cells if isinstance(v, (int, float))}
            self.assertTrue(numbers, kind)
            self.assertLessEqual(numbers, set(own), kind)
        units = [row[2] for row in EQ_ROWS[1:] if row[2]]
        cells = [v for row in only_property(self.eq, "eq", TV)["sheets"][0]["rows"] for v in row]
        self.assertFalse(set(units) & set(cells))

    def test_a_project_with_nothing_for_this_property_keeps_no_name(self):
        rows = [[None, "49th", "TV"], ["1750-0030 Appliances", 10, 0], ["Project", None, None],
                ["Roof for 49th St", 500, 0], ["Gate", 0, 700], ["Total Capex", 510, 700]]
        book = {"file": "c.xlsx", "sheets": [{"name": "Summary", "hidden": False, "rows": rows}]}
        cut = only_property(book, "capex", TV)["sheets"][0]["rows"]
        self.assertNotIn("Roof for", json.dumps(cut))
        self.assertIn(["Gate", None, 700], cut)
        self.assertIn(["1750-0030 Appliances", None, 0], cut)

    def test_half_an_emoji_can_be_carried(self):
        state = {"notes": {"k": "half \ud83d and \\ud83d typed"}}
        text = script_json(state)
        self.assertEqual(json.loads(text.encode("utf-8")), state)
        self.assertRegex(state_rev(state), r"^[0-9a-f]{64}$")
        self.assertNotEqual(state_rev(state), state_rev({"notes": {"k": "half \ufffd and \\ud83d typed"}}))

    def test_every_property_finds_its_own_row_and_column(self):
        props = list(PROPS.values())
        eq_rows = [["Name", "Equity", "Units", "Pref rate", "Pref amount"]]
        eq_rows += [[p.eq_name, 1_000_000 + i, 101 + i, 0.05, 2000 + i] for i, p in enumerate(props)]
        capex_rows = [[None, *[p.capex_column for p in props]],
                      ["1750-0030 Appliances", *[3000 + i for i in range(len(props))]],
                      ["Total Capex", *[3000 + i for i in range(len(props))]]]
        eq = {"file": "eq.xlsx", "sheets": [{"name": "Sheet1", "hidden": False, "rows": eq_rows}]}
        capex = {"file": "c.xlsx", "sheets": [{"name": "Summary", "hidden": False, "rows": capex_rows}]}
        self.assertEqual(len(props), 9)
        for i, prop in enumerate(props):
            with self.subTest(code=prop.code):
                cut_eq, cut_capex = only_property(eq, "eq", prop), only_property(capex, "capex", prop)
                got = engine(base_state(prop, cut_eq, cut_capex))
                self.assertEqual((got["S"]["equity"], got["S"]["units"], got["S"]["prefAmount"]), (1_000_000 + i, 101 + i, 2000 + i))
                self.assertEqual((got["S"]["capexBudget"], got["w"]), ({"1750-0030": 3000 + i}, []))
                numbers = [v for book in (cut_eq, cut_capex) for row in book["sheets"][0]["rows"] for v in row
                           if isinstance(v, (int, float))]
                self.assertEqual(sorted(numbers), sorted([1_000_000 + i, 101 + i, 0.05, 2000 + i, 3000 + i, 3000 + i]))

    def test_only_property_refuses_an_unknown_kind(self):
        with self.assertRaises(ValueError):
            only_property(self.eq, "other", TV)


if __name__ == "__main__":
    unittest.main()
