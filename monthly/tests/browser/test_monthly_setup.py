"""Setup and the settings of one property, against the real function and the imitation of GitHub. All data is made up.

One answer is faked, in test_a_newer_file_is_noticed: the `files` after a save, which tell the page of a newer upload.
"""
import json
import re
import unittest
from unittest import mock

import openpyxl

from monthly import setup_data
from monthly.build_report import read_xlsx
from monthly.properties import load_properties
from monthly.tests.browser import samples
from monthly.tests.browser.base import AT, PROP, Answer, temp_folder
from monthly.tests.browser.site_base import DATA, SiteTest
from monthly.tests.web_base import PASSWORD

PROPERTIES = load_properties()
LATER = "2026-12-03T17:00:00.000Z"
YEAR = samples.MONTH[:4]
STORAGE = "Could not reach storage"
LEAVING = "(()=>{ const e=new Event('beforeunload',{cancelable:true}); window.dispatchEvent(e); return e.defaultPrevented; })()"


class SetupTest(SiteTest):
    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_folder(cls)
        # 49thStr is in both files, with a pref; TV only in the EQ file, without one; the others in neither
        samples.equity(cls.tmp / "EQ Unit.xlsx", PROP.eq_name)
        wb = openpyxl.load_workbook(cls.tmp / "EQ Unit.xlsx")
        wb.active.append([None, PROPERTIES["TV"].eq_name, 7000000, 150])
        wb.save(cls.tmp / "EQ Unit.xlsx")
        samples.capex(cls.tmp / "Capex Budget.xlsx", PROP.capex_column)
        samples.leasing(cls.tmp / "Leasing.xlsx")
        cls.setups = {f"setup/{stem}.json": json.dumps({"at": AT, "file": name, "workbook": read_xlsx(cls.tmp / name)}).encode()
                      for stem, name in (("eq-unit", "EQ Unit.xlsx"), (f"capex-budget-{YEAR}", "Capex Budget.xlsx"))}

    def setUp(self):
        super().setUp()
        self.patch(mock.patch.object(setup_data, "stamp", lambda: LATER))
        self.fake.push(self.setups, DATA)

    def open(self, address=f"#setup/{PROP.code}", ready="#s-equity", **options):
        page = self.signed_in(**options)
        page.goto(f"{self.site}/monthly.html{address}")
        page.wait_for_selector(ready)
        return page

    def stored(self, code=PROP.code) -> dict:
        kept = self.fake.files(DATA).get(f"settings/{code}.json")
        return json.loads(kept)["settings"] if kept else {}

    def store(self, settings, code=PROP.code):
        """What a colleague saves meanwhile."""
        self.fake.push({f"settings/{code}.json": json.dumps({"settings": settings, "capexHistory": {}}).encode()}, DATA)

    def save(self, page, status="Saved. Drafts and new reports use these numbers."):
        page.click("#save")
        page.wait_for_selector(f"#save-status:has-text('{status}')")

    def at(self, page, path):
        return page.locator(f'[data-path="{path}"]')

    def rows(self, page, table):
        return [[re.sub(r"\s+", " ", t).strip() for t in row.locator("th,td").all_inner_texts()] for row in page.locator(f"{table} tbody tr").all()]

    # ---- the first page
    def test_what_each_property_has(self):
        self.store({"typed": {"equity": {"value": 5000000, "at": LATER}}}, "MOC")
        page = self.open("#setup", "#setup table")
        self.assertEqual([re.sub(r"\s+", " ", c).strip() for c in page.locator("#setup .two .card").all_inner_texts()],
                         ["EQ Unit file EQ Unit.xlsx, updated Apr 30, 2026", f"CapEx budget {YEAR} Capex Budget.xlsx, updated Apr 30, 2026"])
        rows = self.rows(page, "#setup table.big")
        budget = sum(v for _, _, v in samples.CAPEX_BUDGET) + sum(v for _, v in samples.PROJECTS)
        self.assertEqual([r[0] for r in rows], [p.name for p in PROPERTIES.values()])
        self.assertEqual(rows[0], [PROP.name, "Tampa", "$9,600,000", "260", "5%", "$180,000", "Monthly", "$750.00", f"${budget:,}"])
        self.assertEqual(rows[1][2:], ["$7,000,000", "150", "None", "None", "–", "–", "Missing"])
        self.assertEqual(rows[2][2:], ["Typed $5,000,000", "Missing", "Missing", "Missing", "–", "–", "Missing"])
        self.assertEqual(page.locator("#setup input, #setup select").count(), 0)  # nothing to change here, and one year only
        page.click(f"#setup a:text-is('{PROP.name}')")
        page.wait_for_selector("#s-equity")
        self.assertEqual((page.evaluate("location.hash"), self.text(page, "h1")), (f"#setup/{PROP.code}", PROP.name))
        self.assertEqual(page.get_attribute("[data-to=setup]", "aria-current"), "page")
        page.click("#back")
        page.wait_for_selector("#setup table")

    def test_the_capex_budget_by_account(self):
        other = str(int(YEAR) - 1)
        typed = {YEAR: {"value": {"1750-0030": 5000}, "at": LATER}, other: {"value": {"1750-0030": 700}, "at": LATER}}
        self.store({"typed": {"capexBudget": typed}}, "TV")
        self.fake.push({f"setup/capex-budget-{YEAR}.json": self.setups[f"setup/capex-budget-{YEAR}.json"].replace(b"Roof Repairs\", 15000", b"Roof Repairs\", 0")}, DATA)
        page = self.open("#setup", "#setup .by-property")
        heads = [re.sub(r"\s+", " ", t).strip() for t in page.locator(".by-property thead th").all_inner_texts()]
        names = [p.name for p in PROPERTIES.values()]
        self.assertEqual(heads, ["Account", names[0], f"{names[1]} Typed", *names[2:]])
        rows = {row[0]: row[1:] for row in self.rows(page, ".by-property")}
        accounts = [f"{code}{name}" for code, name, _ in samples.CAPEX_BUDGET]
        self.assertEqual(list(rows), [*accounts, "Total accounts", "Project A", "Project B", "Total with projects"])
        self.assertEqual(rows["1750-0030Appliances"][:3], ["$22,000", "$5,000", "–"])
        self.assertEqual(rows["1750-0010Carpet Replacement"][:2], ["$24,000", "–"])
        total = sum(v for _, _, v in samples.CAPEX_BUDGET) - 15000
        self.assertEqual([rows[r][:3] for r in ("Total accounts", "Project A", "Total with projects")],
                         [[f"${total:,}", "$5,000", "–"], ["$30,000", "–", "–"], [f"${total + 42000:,}", "$5,000", "–"]])
        grey = page.locator(".by-property tr.mut th").all_inner_texts()
        self.assertEqual([re.sub(r"\s+", " ", t).strip() for t in grey], ["1750-0190Roof Repairs"])
        page.select_option("#budget-year", other)
        self.assertEqual({row[0]: row[1:4] for row in self.rows(page, ".by-property")}, {"1750-0030": ["–", "$700", "–"], "Total accounts": ["–", "$700", "–"], "Total with projects": ["–", "$700", "–"]})
        self.assertIn(f"CapEx budget {other}", self.text(page, "#setup table.big thead"))

    def test_no_files_yet_and_storage_down(self):
        self.fake.push({path: None for path in self.setups}, DATA)
        page = self.open("#setup", "#setup table")
        self.assertEqual(page.locator("#setup .meta").all_inner_texts(), ["No file yet", "No file yet"])
        self.assertEqual(page.locator("#setup .chip.warn").count(), 9 * 5)
        self.assertIn("There is no CapEx budget for", self.text(page, "#setup"))
        self.fake.fail_next(40, 500)
        page.reload()
        page.wait_for_selector(f"#setup:has-text('{STORAGE}')")
        self.fake._failures.clear()
        page.click("#try-again")
        page.wait_for_selector("#setup table")

    def test_an_address_that_names_no_property(self):
        page = self.open("#setup/NOBODY", "#setup table")
        self.assertEqual(self.text(page, "h1"), "Setup")

    def test_sign_out(self):
        page = self.open("#setup", "#setup table")
        page.click("#sign-out")
        page.wait_for_selector("#gate:has-text('Password required to view')")
        self.assertNotIn(PROP.name, page.content())
        self.assertEqual([c for c in page.context.cookies() if c["name"] == "monthly_session"], [])

    # ---- one property
    def test_where_values_come_from_and_the_way_back(self):
        self.store({"typed": {"units": {"value": 255, "at": LATER}}})
        page = self.open()
        self.assertEqual(page.input_value("#s-equity"), "9,600,000")
        self.assertEqual(self.text(page, "#from-equity"), "From the EQ file, Apr 30, 2026")
        self.assertEqual(page.input_value("#s-units"), "255")
        self.assertEqual(self.text(page, "#from-units"), "Typed, Dec 3, 2026. Use the file's value, 260")
        self.assertEqual((page.input_value("#s-prefRates"), page.input_value("#s-prefAmount"), self.text(page, "#pref")), ("0.05", "180,000", "$750.00"))
        self.assertFalse(page.is_enabled("#save"))

        page.fill("#s-equity", "$10,000,000")
        self.assertEqual(self.text(page, "#from-equity"), "Typed, not saved yet. Use the file's value, 9,600,000")
        page.fill("#s-prefRates", "6% & 6.5%")
        page.select_option("#s-prefBasis", "actual/360")
        page.click("#back-units")
        self.assertEqual((page.input_value("#s-units"), self.text(page, "#from-units")), ("260", "From the EQ file, Apr 30, 2026"))
        self.assertEqual((page.input_value("#s-equity"), page.input_value("#s-prefRates")), ("10,000,000", "0.06 & 0.065"))
        self.assertEqual(self.text(page, "#save-status"), "Not saved yet.")
        self.save(page)
        self.assertEqual({k: v["value"] for k, v in self.stored()["typed"].items()}, {"equity": 10000000, "prefRates": [0.06, 0.065], "prefBasis": "actual/360"})
        self.assertIn("Typed, Dec 3, 2026.", self.text(page, "#from-equity"))

        # an emptied field, or the file's own value, is the file's value again
        page.fill("#s-equity", "")
        page.press("#s-equity", "Tab")
        self.assertEqual((page.input_value("#s-equity"), self.text(page, "#from-equity")), ("9,600,000", "From the EQ file, Apr 30, 2026"))
        page.fill("#s-prefRates", "0")
        self.assertEqual(self.text(page, "#pref"), "None")
        self.save(page)
        self.assertEqual({k: v["value"] for k, v in self.stored()["typed"].items()}, {"prefRates": [], "prefBasis": "actual/360"})

    def test_typing_while_the_newest_settings_are_on_their_way(self):
        page = self.open("#setup", "#setup table")
        self.settle(page)
        self.store({"principal": {f"{YEAR}-01": 100}})
        self.fake.delay = 0.1
        page.click(f"#setup a:text-is('{PROP.name}')")
        page.fill("#s-units", "270")  # what was known is there at once
        self.assertTrue(self.under_way)
        self.settle(page)
        self.fake.delay = 0
        self.assertEqual((page.input_value("#s-units"), page.evaluate("document.activeElement.id")), ("270", "s-units"))
        page.click("#save")
        page.wait_for_selector("#clash-card")  # the colleague's change is shown, not written over
        self.save(page)
        self.assertEqual((self.stored()["typed"]["units"]["value"], self.stored()["principal"]), (270, {f"{YEAR}-01": 100}))

    def test_a_property_that_is_in_no_file(self):
        page = self.open("#setup/SJ")
        self.assertEqual(self.text(page, "#from-equity"), "Missing Not in the EQ file")
        page.fill("#s-equity", "4500000")
        page.fill("#s-units", "90")
        self.save(page)
        self.assertEqual({k: v["value"] for k, v in self.stored("SJ")["typed"].items()}, {"equity": 4500000, "units": 90})
        page.click("[data-to=setup]")
        page.wait_for_selector("#setup tr:has-text('Typed $4,500,000')")

    def test_months_budget_and_rent(self):
        page = self.open()
        self.at(page, f"principal.{YEAR}-03").fill("1,250.50")
        self.at(page, f"projections.ops.{YEAR}-02.ni").fill("(4000)")
        self.at(page, f"leasing.months.{YEAR}-02.budgetOcc").fill("94.5")
        page.fill("#s-prior", "57.1")
        page.uncheck("#s-combine")
        self.assertEqual(self.text(page, "#from-budget"), f"From the {YEAR} CapEx budget file, Apr 30, 2026")
        self.at(page, f"typed.capexBudget.{YEAR}.1750-0030").fill("30000")
        self.assertIn("Typed, not saved yet. Use the file's budget", self.text(page, "#from-budget"))
        file = {code: v for code, _, v in samples.CAPEX_BUDGET}
        self.assertEqual(self.text(page, "#budget-total"), f"${sum(file.values()) + 8000 + 42000:,}")
        page.select_option("#year", str(int(YEAR) - 1))
        self.at(page, f"principal.{int(YEAR) - 1}-12").fill("7")
        page.select_option("#year", YEAR)
        self.assertEqual(self.at(page, f"principal.{YEAR}-03").input_value(), "1,250.5")
        self.save(page)
        stored = self.stored()
        self.assertEqual(stored["principal"], {f"{YEAR}-03": 1250.5, f"{int(YEAR) - 1}-12": 7})
        self.assertEqual(stored["projections"]["ops"], {f"{YEAR}-02": {"ni": -4000, "ni_capex": 0, "ni_capex_principal": 0}})
        self.assertEqual(stored["leasing"], {"months": {f"{YEAR}-02": {"budgetOcc": 0.945}}, "prior": 0.571, "budget": None})
        self.assertEqual(stored["typed"]["capexBudget"][YEAR]["value"], {**file, "1750-0030": 30000})
        self.assertIs(stored["combineRent"], False)
        page.click("#back-budget")
        self.assertEqual(self.at(page, f"typed.capexBudget.{YEAR}.1750-0030").input_value(), "22,000")
        self.save(page)
        self.assertEqual(self.stored()["typed"], {})

    def test_a_typed_budget_older_than_the_file_is_not_built_on(self):
        self.store({"typed": {"capexBudget": {YEAR: {"value": {"1750-0010": 1, "1750-0030": 2}, "at": "2026-01-01T00:00:00Z"}}}})
        page = self.open()
        self.assertEqual(self.at(page, f"typed.capexBudget.{YEAR}.1750-0010").input_value(), "24,000")  # the file is in use
        self.at(page, f"typed.capexBudget.{YEAR}.1750-0030").fill("30000")
        self.save(page)
        file = {code: v for code, _, v in samples.CAPEX_BUDGET}
        self.assertEqual(self.stored()["typed"]["capexBudget"][YEAR]["value"], {**file, "1750-0030": 30000})

    def test_text_that_is_no_number(self):
        page = self.open()
        self.at(page, f"projections.inv.{YEAR}-04.ni").fill("12x")
        page.fill("#s-units", "12.5")
        page.fill("#s-prefRates", "0.5%")  # would be read as 50%
        self.assertEqual(self.text(page, "#save-status"), f"Not a number that can be used: Investor, net income, April {YEAR}; Units; Pref rates.")
        page.click("#save")
        self.assertEqual(self.at(page, f"projections.inv.{YEAR}-04.ni").input_value(), "12x")
        self.assertTrue(page.evaluate(f"document.activeElement.dataset.path==='projections.inv.{YEAR}-04.ni'"))
        self.assertEqual(self.asked("setup", "POST"), [])
        page.select_option("#year", str(int(YEAR) + 1))
        page.click("#save")  # goes back to the year of the first one
        self.assertEqual((page.input_value("#year"), self.at(page, f"projections.inv.{YEAR}-04.ni").input_value()), (YEAR, "12x"))
        page.click("#discard")
        self.assertEqual((page.input_value("#s-units"), page.is_enabled("#save")), ("260", False))

    def test_settings_import_from_workbook(self):
        page = self.open()
        with page.expect_file_chooser() as chooser:
            page.click("#import")
        chooser.value.set_files(self.tmp / "Leasing.xlsx")
        page.wait_for_selector("#news")
        self.assertEqual(page.locator("#news li").all_inner_texts(), [
            "Read from Leasing.xlsx, not saved yet:", f"Projections for Jan {YEAR[2:]} to Dec {YEAR[2:]}.", f"Leasing for Oct {int(YEAR[2:]) - 1} to Sep {YEAR[2:]}.",
            f"Applicants for Sep {YEAR[2:]}.", "Renewal rates: 59% last year, 65% budget."])
        self.assertEqual(self.at(page, f"projections.ops.{YEAR}-01.ni_capex").input_value(), "51,000")
        self.assertEqual(self.at(page, f"leasing.months.{samples.MONTH}.applicants").input_value(), "16")
        self.assertEqual((page.input_value("#s-prior"), page.input_value("#s-budget")), ("59", "65"))
        self.assertEqual(self.text(page, "#save-status"), "Not saved yet.")
        self.assertEqual((self.stored(), self.asked("setup", "POST")), ({}, []))
        self.assertTrue(page.evaluate(LEAVING))

        # looking at another page loses nothing
        page.click("[data-to=setup]")
        page.wait_for_selector("#setup tr:has-text('Not saved')")
        page.click("#sign-out")
        self.assertIn(f"Save or discard your changes first: {PROP.name}.", self.text(page, "#message"))
        page.click(f"#setup a:text-is('{PROP.name}')")
        page.wait_for_selector("#save:enabled")
        self.save(page)
        self.assertFalse(page.evaluate(LEAVING))
        stored = self.stored()
        fields = ("ni", "ni_capex", "ni_capex_principal")
        self.assertEqual(stored["projections"], {which: {m: dict(zip(fields, v)) for m, v in rows.items()} for which, rows in samples.projections().items()})
        months = {m: dict(zip(("prospects", "signed", "budgetOcc", "renewals", "ntv"), v)) for m, v in samples.leasing_months().items()}
        months[samples.MONTH]["applicants"] = 16
        self.assertEqual(stored["leasing"], {"months": months, "prior": 0.59, "budget": 0.65})

    def test_a_workbook_with_nothing_for_this_page(self):
        page = self.open()
        page.set_input_files("#workbook", self.tmp / "EQ Unit.xlsx")
        page.wait_for_selector("#message:has-text('EQ Unit.xlsx has no COC, General, Conversion or Renew.NTV tab.')")
        page.set_input_files("#workbook", {"name": "notes.xlsx", "mimeType": "application/octet-stream", "buffer": b"PK\x03\x04 broken"})
        page.wait_for_selector("#message:has-text('notes.xlsx could not be read.')")
        self.assertFalse(page.is_enabled("#save"))

    def test_a_workbook_of_another_property(self):
        wb = openpyxl.load_workbook(self.tmp / "Leasing.xlsx")
        report = wb.create_sheet("Resman")
        for row in openpyxl.load_workbook(samples.delinquency(self.tmp / "dq.xlsx", "Sample <b>Gardens</b>")).active.iter_rows(values_only=True):
            report.append(row)
        wb["COC"].sheet_state = "hidden"  # as in the real workbooks
        wb.save(self.tmp / "Other.xlsx")
        page = self.open()
        page.set_input_files("#workbook", self.tmp / "Other.xlsx")
        page.wait_for_selector("#news")
        self.assertIn("Check the property: this workbook holds reports of Sample <b>Gardens</b>.", self.text(page, "#news"))
        self.assertIn("Projections for", self.text(page, "#news"))

    def test_a_colleague_saved_first(self):
        base = {"typed": {}, "principal": {f"{YEAR}-01": 100}, "projections": {"ops": {}, "inv": {}}, "leasing": {"months": {}, "prior": None, "budget": None}, "combineRent": True}
        self.store(base)
        page = self.open()
        page.fill("#s-units", "270")
        self.at(page, f"principal.{YEAR}-05").fill("55")
        self.at(page, f"typed.capexBudget.{YEAR}.1750-0030").fill("30000")
        file = {code: v for code, _, v in samples.CAPEX_BUDGET}
        theirs = {**base, "typed": {"units": {"value": 280, "at": LATER}, "capexBudget": {YEAR: {"value": {**file, "1750-0010": 1}, "at": LATER}}}, "principal": {f"{YEAR}-01": 200}}
        self.store(theirs)
        page.click("#save")
        page.wait_for_selector("#clash-card")
        self.assertIn("Someone else changed these settings. Check them and save again.", self.text(page, "#clash-card"))
        self.assertEqual(self.stored(), theirs)  # nothing was written over
        rows = self.rows(page, "#clash-card")
        self.assertEqual(rows, [["Units", "280", "270", "Saved now Yours"],
                                [f"CapEx budget {YEAR}, 1750-0010 Carpet Replacement", "1", "Not changed by you", "Saved now"],
                                [f"Other principal paid, January {YEAR}", "200", "Not changed by you", "Saved now"]])
        # what only the colleague changed is taken over, and what was typed here is all still there
        self.assertEqual((page.input_value("#s-units"), self.at(page, f"principal.{YEAR}-01").input_value(), self.at(page, f"principal.{YEAR}-05").input_value()), ("270", "200", "55"))
        self.assertEqual(self.at(page, f"typed.capexBudget.{YEAR}.1750-0010").input_value(), "1")
        page.click("#keep-0-theirs")
        self.assertEqual(page.input_value("#s-units"), "280")
        self.assertEqual(page.get_attribute("#keep-0-theirs", "aria-pressed"), "true")
        page.click("#keep-0-mine")
        self.save(page)
        self.assertEqual(page.locator("#clash-card").count(), 0)
        stored = self.stored()
        self.assertEqual((stored["typed"]["units"]["value"], stored["principal"]), (270, {f"{YEAR}-01": 200, f"{YEAR}-05": 55}))
        self.assertEqual(stored["typed"]["capexBudget"][YEAR]["value"], {**file, "1750-0010": 1, "1750-0030": 30000})

    def test_storage_down_shows_message(self):
        page = self.open()
        page.fill("#s-units", "270")
        self.fake.fail_next(60, 500)
        page.click("#save")
        page.wait_for_selector(f"#save-status:has-text('Not saved. {STORAGE}')")
        self.assertEqual((page.input_value("#s-units"), self.stored()), ("270", {}))
        self.fake._failures.clear()
        self.save(page)
        self.assertEqual(self.stored()["typed"]["units"]["value"], 270)

    def test_expired_sign_in_keeps_what_was_typed(self):
        page = self.open()
        page.fill("#s-units", "270")
        page.context.clear_cookies()
        page.click("#save")
        page.wait_for_selector("#gate:has-text('Nothing you typed is lost.')")
        page.fill("#gate-password", PASSWORD)
        page.click("#gate .btn")
        page.wait_for_selector("#save-status:has-text('Saved.')")
        self.assertEqual(self.stored()["typed"]["units"]["value"], 270)

    def test_a_newer_file_is_noticed(self):
        page = self.open()
        self.at(page, f"principal.{YEAR}-05").fill("55")
        settings = {"typed": {}, "principal": {f"{YEAR}-05": 55}}
        newer = json.loads(self.setups["setup/eq-unit.json"])
        newer["at"] = LATER
        newer["workbook"]["sheets"][0]["rows"][3][3] = 300
        self.fake.push({"setup/eq-unit.json": json.dumps(newer).encode()}, DATA)
        files = {"eq": {"file": newer["file"], "at": LATER}, "capex": {YEAR: {"file": "Capex Budget.xlsx", "at": AT}}}
        self.fake_function("POST", "setup", Answer(200, {"settings": settings, "files": files}))
        self.save(page, "Someone uploaded a newer setup file meanwhile")
        self.assertEqual((page.input_value("#s-units"), self.text(page, "#from-units")), ("300", "From the EQ file, Dec 3, 2026"))
        self.assertEqual(self.at(page, f"principal.{YEAR}-05").input_value(), "55")

    def test_a_save_that_meets_an_upload(self):
        """An upload removes the typed values it replaces, so saving finds other settings than the page was shown."""
        self.store({"typed": {"units": {"value": 255, "at": LATER}}})
        page = self.open()
        page.fill("#s-equity", "10000000")
        self.store({"typed": {}})
        page.click("#save")
        page.wait_for_selector("#clash-card")
        self.assertIn("Units nothing Not changed by you Saved now", self.text(page, "#clash-card tbody"))
        self.assertEqual((page.input_value("#s-units"), page.input_value("#s-equity")), ("260", "10,000,000"))
        self.save(page)
        self.assertEqual(list(self.stored()["typed"]), ["equity"])


if __name__ == "__main__":
    unittest.main()
