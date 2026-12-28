"""The report page in its three modes: a draft or a final opened through the app, a file, and the stand-alone page."""
import base64
import json
import re
import unittest

from .base import AT, PROP, SITE, TABS, Answer, BrowserTest, built, make_state, samples, temp_folder, with_state

NOTES = "/api/monthly_notes"
FINAL = "/api/monthly_final"
SESSION = "/api/monthly_session"
EVIL = samples.EVIL
HVAC = "6500-0020"
OLD_STORAGE = {  # what the stand-alone page may have left in the same browser
    "roicap-report-settings-v1": json.dumps({PROP.name: {"equity": 1234567, "units": 11, "prefRate": 0, "prefAmount": 0, "combineRent": True, "principal": {},
                                                         "capexBudget": {}, "projections": {"ops": {}, "inv": {}}, "notes": {samples.MONTH: {HVAC: "A note from this browser"}}}}),
    "roicap-tab": "charts", "roicap-compact": "1", "roicap-last-set": f"{PROP.name}|{samples.MONTH}"}
# Whether the browser would ask before it closes the page.
LEAVING = "()=>{ const e=new Event('beforeunload',{cancelable:true}); window.dispatchEvent(e); return e.defaultPrevented; }"
# Writes down every use of the browser's storage by the page itself.
WATCH_STORAGE = """window.storageUse=[]; for(const f of ["getItem","setItem","removeItem"]){ const real=Storage.prototype[f];
  Storage.prototype[f]=function(k,...v){ if(this===localStorage||this===sessionStorage)storageUse.push(f+" "+k); return real.call(this,k,...v); }; }
  const open=indexedDB.open; IDBFactory.prototype.open=function(name,...v){ storageUse.push("indexedDB "+name); return open.call(this,name,...v); };"""


class ReportPageTest(BrowserTest):
    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_folder(cls)
        cls.files = samples.make_reports(cls.tmp / "in", PROP.name, heading=True)
        cls.state = make_state(cls.tmp)
        cls.html = built(cls.tmp, cls.files.values(), cls.state)

    def draft(self, page_options=None, **state):
        return self.open_served(with_state(self.html, {**self.state, **state}), **(page_options or {}))

    def final(self, page_options=None, **state):
        state = {"mode": "view", "version": "v2", "finalBy": "Dana", "finalAt": "2026-10-18T15:00:00Z", **state}
        return self.open_served(with_state(self.html, {**self.state, **state}), f"final={PROP.code}/{samples.MONTH}/v2", **(page_options or {}))

    def open_note(self, page, code=HVAC, tab="t12"):
        """Opens the popup of an account from its table."""
        if page.is_visible("#account"):
            page.click("#account [data-do=close-account]")
        self.go(page, tab)
        row = page.locator(f'tr:has([data-note-cell="{code}"])')
        if not row.is_visible():
            page.click("[data-do=expand]")
        row.hover()
        row.locator("[data-note-cell] button").click()
        page.wait_for_selector("#account")

    def edit_note(self, page, text, code=HVAC):
        """Opens the popup, unlocks the note and types."""
        self.open_note(page, code)
        self.type_note(page, text)

    def type_note(self, page, text):
        if page.is_visible("#note-edit"):
            page.click("#note-edit")
        page.fill("#note-text", text)

    def write_note(self, page, text, code=HVAC):
        self.edit_note(page, text, code)
        page.click("#note-save")

    def status(self, page, text):
        page.wait_for_function("t=>document.querySelector('#note-status')?.textContent.includes(t)", arg=text)

    # ---- draft
    def test_draft_shows_actions(self):
        page = self.draft()
        self.assertEqual(self.text(page, "h1"), PROP.name)
        self.assertIn("September 2026", self.text(page, "#meta"))
        self.assertIn("Draft", self.text(page, "#meta"))
        self.assertEqual(page.get_attribute("#back", "href"), "/monthly.html#create")
        self.assertTrue(page.is_visible("#mark-final"))
        page.click("#download")
        items = [t.strip() for t in page.locator("#download-menu button").all_inner_texts()]
        self.assertEqual(items, ["Everything (.zip)", "Report (HTML)", "Report (PDF)", "Report (Excel)",
                                 "T12", "Budget Variance", "Cash Flow", "Delinquency", "General Ledger"])
        page.keyboard.press("Escape")
        self.assertFalse(page.is_visible("#download-menu"))
        self.open_note(page)
        self.assertTrue(page.is_visible("#note-edit"))

    def test_a_missing_ledger_is_not_offered(self):
        html = built(self.tmp, [p for k, p in self.files.items() if k != "gl"], self.state)
        page = self.open_served(html)
        page.click("#download")
        self.assertNotIn("General Ledger", page.inner_text("#download-menu"))

    def test_warnings_are_visible(self):
        saved = ["Net income is not the same in the T12 and the Budget Variance.",
                 "The General Ledger was not downloaded, so the report has no ledger notes."]
        prop = {**self.state["property"], "eqName": "Nowhere", "capexColumn": "Nowhere"}
        page = self.draft(warnings=saved, property=prop)
        shown = page.locator("#warnings li").all_inner_texts()
        self.assertEqual(shown, saved + ["This property is not in the EQ file.", "This property has no column in the 2026 CapEx budget file."])
        for tab in TABS:
            self.go(page, tab)
            self.assertTrue(page.is_visible("#warnings"))
        page.click("#mark-final")
        self.assertEqual(page.locator("#final .warn li").all_inner_texts(), shown)

    def test_no_warnings_no_box(self):
        self.assertFalse(self.draft().is_visible("#warnings"))

    def test_the_lease_heading_is_not_a_resident(self):
        page = self.draft()
        self.go(page, "del")
        self.assertIn(f"{len(samples.RESIDENTS)} accounts", page.inner_text("#view"))
        self.assertIn("match ResMan's total", page.inner_text("#view"))

    def test_rent_and_gross_potential_rent_count_as_one_difference(self):
        """ResMan can hold the budget on one of the two accounts and the actual amount on the other."""
        split = samples.budget(self.tmp / "split.xlsx", PROP.name, rent_budget_on_gpr=True)
        files = [*[p for k, p in self.files.items() if k != "bv"], split]
        for together, shown in ((True, False), (False, True)):
            with self.subTest(together=together):
                page = self.open_served(built(self.tmp, files, {**self.state, "settings": {**self.state["settings"], "combineRent": together}}))
                rows = page.locator('section:has(h2:text("Biggest differences")) tbody tr').all_inner_texts()
                biggest = {name: amount.replace("\xa0", " ") for name, _, _, _, amount in (row.split("\t") for row in rows)}
                self.assertEqual(len(biggest), 5)
                self.assertEqual("Rent" in biggest, shown)
                rent = [(amounts[-1], plan) for label, amounts, plan in samples.lines() if label.startswith(("4100-0001", "4100-0010"))]
                if together:
                    self.assertEqual(biggest["Gross Potential Rent"], f"- ${-sum(a - b for a, b in rent):,.0f}")
                self.go(page, "bva")
                self.assertIn("Vacancy Loss" if together else "Potential Rent", page.inner_text('.strip div:has(dt:text("Largest variance"))'))
                self.assertEqual(page.locator("#view .code:text-is('4100-0001')").count(), 1)  # the table keeps both accounts

    def test_months_of_the_quarter_without_capex_are_named(self):
        """The returns count such a month as 0. The reader is told, right under the quarter's rows."""
        july, august = {"2026-07": {"1750-0010": 900}}, {"2026-08": {"1750-0200": 3100}}
        for history, months in (({}, "July and August"), (july, "August"), (august, "July"), ({**july, **august}, None)):
            with self.subTest(known=list(history)):
                page = self.draft(capexHistory=history)
                self.assertNotIn("too high", page.inner_text("#view"))  # the Summary has no quarter rows
                self.go(page, "bva")
                lines = page.locator("#view tr.remark").all_inner_texts()
                self.assertEqual(lines, [f"CapEx for {months} is not known yet, so this return is too high."] * 2 if months else [])
                above = page.locator("#view tr:has(+ tr.remark) > th").all_inner_texts()
                self.assertEqual(above, ["Q3.2026, average month", "Q3.2026, actual"] if months else [])

    def test_a_quarter_that_began_last_year(self):
        """The engine counts CapEx of the report's own year only."""
        page = self.draft()
        said = page.evaluate("""()=>{ const T={months:["2026-11","2026-12","2027-01"]}, C={year:2027,has:true,total:{months:[500]}};
            return [capexGap(T,C,{}),capexGap(T,C,{cfHistory:{"2026-12":{}}}),capexGap({months:["2027-01","2027-02","2027-03"]},{year:2027,has:false,total:{months:[0,0,0]}},{}),
              capexGap({months:["2027-01","2027-02","2027-03"]},{year:2027,has:true,total:{months:[0,0,0]}},{})]; }""")
        self.assertEqual(said, ["CapEx for November and December is not known yet, so this return is too high.",
                                "CapEx for November and December is not counted yet, so this return is too high.",
                                "CapEx for January, February and March is not known yet, so this return is too high.", ""])

    # ---- notes
    def test_note_is_saved(self):
        self.answer(NOTES, Answer(body={"rev": "rev-1", "changed": False}), Answer(body={"rev": "rev-2", "changed": False}))
        page = self.draft()
        self.write_note(page, "  Compressor and two capacitors  ")
        self.status(page, "Saved")
        self.assertEqual(self.sent(NOTES), [{"code": PROP.code, "month": samples.MONTH, "key": HVAC, "text": "Compressor and two capacitors", "was": "", "rev": "rev-0"}])
        self.assertEqual(self.calls[0]["headers"]["x-monthly"], "1")
        self.assertIn("Compressor and two capacitors", page.inner_text(f'[data-note-cell="{HVAC}"]'))
        self.type_note(page, "Second")
        page.click("#note-save")
        page.wait_for_function("REPORT.rev==='rev-2'")
        self.assertEqual(self.sent(NOTES)[1]["was"], "Compressor and two capacitors")
        self.assertEqual(self.sent(NOTES)[1]["rev"], "rev-1")
        self.assertFalse(page.is_visible("#outdated"))

    def test_ledger_note_comes_back(self):
        self.answer(NOTES, Answer(body={"rev": "rev-1"}))
        page = self.draft(notes={HVAC: "My own words"})
        self.open_note(page)
        self.assertEqual(page.input_value("#note-text"), "My own words")
        self.assertIn("Compressor", page.inner_text("#account tbody"))
        self.assertFalse(page.is_visible("#note-ledger"))
        page.click("#note-edit")
        page.click("#note-ledger")
        self.status(page, "Saved")
        self.assertEqual(self.sent(NOTES)[0], {"code": PROP.code, "month": samples.MONTH, "key": HVAC, "text": "", "was": "My own words", "rev": "rev-0"})
        self.assertIn("Compressor = $1,480", page.input_value("#note-text"))
        self.assertIn("Compressor = $1,480", page.inner_text(f'[data-note-cell="{HVAC}"]'))

    def test_notes_are_saved_one_at_a_time(self):
        page = self.draft()
        page.evaluate("""()=>{ window.open_=0; window.most=0; let n=0; window.sent=[]; window.fetch=async(u,o)=>{ sent.push(JSON.parse(o.body).key); most=Math.max(most,++open_);
            await new Promise(r=>setTimeout(r,120)); open_--; return new Response(JSON.stringify({rev:"r"+(++n)}),{status:200}); }; }""")
        self.write_note(page, "One")
        self.status(page, "Saving")
        self.write_note(page, "Two", "6500-0150")
        page.wait_for_function("REPORT.rev==='r2'")
        self.assertEqual(page.evaluate("[most,sent]"), [1, [HVAC, "6500-0150"]])

    SLOW_SERVER = """()=>{ let n=0; window.sent=[]; window.fetch=async(u,o)=>{ const b=JSON.parse(o.body); sent.push([b.key,b.text,b.was]); await new Promise(r=>setTimeout(r,150));
        return new Response(JSON.stringify({rev:"r"+(++n),changed:false}),{status:200}); }; }"""

    def test_a_double_click_saves_once_and_the_next_note_still_saves(self):
        for twice in ("click", "keys"):
            with self.subTest(twice=twice):
                page = self.draft()
                page.evaluate(self.SLOW_SERVER)
                self.edit_note(page, "Once is enough")
                if twice == "click":
                    page.dblclick("#note-save")
                else:
                    page.keyboard.press("Control+Enter")
                    page.keyboard.press("Control+Enter")
                self.status(page, "Saved")
                self.write_note(page, "Second note", "6500-0150")
                self.status(page, "Saved")
                self.assertEqual(page.evaluate("sent"), [[HVAC, "Once is enough", ""], ["6500-0150", "Second note", ""]])
                self.assertEqual(page.evaluate("REPORT.rev"), "r2")

    def test_changing_a_note_while_it_is_being_saved(self):
        """The last text wins, whenever the answers come. A text in between may be skipped, and each request names the one before it."""
        for texts in (["First", "Second"], ["First", "Second", "First"]):
            with self.subTest(texts=texts):
                page = self.draft()
                page.evaluate(self.SLOW_SERVER)
                self.write_note(page, texts[0])
                for text in texts[1:]:
                    self.write_note_again(page, text)
                page.evaluate("saves")
                self.status(page, "Saved")
                sent = [text for _, text, _ in page.evaluate("sent")]
                self.assertEqual([was for _, _, was in page.evaluate("sent")], ["", *sent[:-1]])
                self.assertEqual({sent[-1], page.input_value("#note-text"), page.evaluate(f"REPORT.notes['{HVAC}']")}, {texts[-1]})
                self.assertFalse(page.evaluate(LEAVING))

    def write_note_again(self, page, text):
        self.type_note(page, text)
        page.click("#note-save")

    def test_an_outdated_save_in_line_leaves_newer_text_alone(self):
        """x, another note, y, x again: the first answer settles this account. What is typed after that is new, and y must not touch it."""
        page = self.draft()
        page.evaluate(self.SLOW_SERVER)
        self.open_note(page)
        state = page.evaluate("""async([a,b])=>{ saveNote(a,"x"); saveNote(b,"other"); saveNote(a,"y"); saveNote(a,"x");
            while(unsaved().has(a))await new Promise(r=>setTimeout(r,5));
            ACTIONS["edit-note"](); const field=document.querySelector("#note-text"); field.value="z"; field.dispatchEvent(new Event("input",{bubbles:true})); await saves;
            return [unsaved().get(a).state,sent.map(s=>s[1])]; }""", [HVAC, "6500-0150"])
        self.assertEqual(state, ["typed", ["x", "other"]])
        page.click("#note-save")
        self.status(page, "Saved")
        self.assertEqual(page.evaluate("sent.at(-1)"), [HVAC, "z", "x"])
        page.keyboard.press("Escape")
        page.click("#mark-final")
        self.assertTrue(page.is_enabled("#final-save"))

    def test_a_waiting_save_does_not_overwrite_a_colleague(self):
        """The second save waits for the first. When that one finds a colleague's note, the person decides first."""
        page = self.draft()
        page.evaluate("""()=>{ window.sent=[]; window.fetch=async(u,o)=>{ sent.push(JSON.parse(o.body).text); await new Promise(r=>setTimeout(r,150));
            return new Response(JSON.stringify({error:"Someone changed this note",text:"The colleague's words"}),{status:409}); }; }""")
        self.write_note(page, "First")
        self.write_note_again(page, "Second")
        page.wait_for_selector("#note-clash")
        page.wait_for_timeout(300)
        self.assertEqual(page.evaluate("sent"), ["First"])
        self.assertEqual(page.input_value("#note-text"), "Second")

    def test_note_failure_keeps_text(self):
        self.answer(NOTES, Answer(500, {"error": "Could not save the note"}), Answer(body={"rev": "rev-1"}))
        page = self.draft()
        self.write_note(page, "Keep me")
        self.status(page, "Not saved")
        self.assertIn("Could not save the note", page.inner_text("#account"))
        self.assertEqual(page.input_value("#note-text"), "Keep me")
        page.click("#account [data-do=close-account]")
        self.assertIn("Not saved", page.inner_text(f'[data-note-cell="{HVAC}"]'))
        page.click("#mark-final")
        self.assertTrue(page.is_disabled("#final-save"))
        self.assertIn("not saved", page.inner_text("#final"))
        page.click("#final [data-do=note]")
        self.assertEqual(page.input_value("#note-text"), "Keep me")
        page.click("#note-retry")
        self.status(page, "Saved")
        self.assertEqual(self.sent(NOTES)[1]["text"], "Keep me")
        self.assertEqual(page.evaluate("REPORT.rev"), "rev-1")

    def test_leaving_with_an_unsaved_note_warns(self):
        self.answer(NOTES, Answer(body={"rev": "rev-1"}))
        page = self.draft()
        self.assertFalse(page.evaluate(LEAVING))
        self.edit_note(page, "Half a th")
        self.assertTrue(page.evaluate(LEAVING))
        page.click("#note-undo")
        self.assertFalse(page.evaluate(LEAVING))
        self.assertIn("Compressor", page.input_value("#note-text"))
        self.assertEqual(self.sent(NOTES), [])

    def test_note_conflict_lets_the_person_choose(self):
        clash = Answer(409, {"error": "Someone changed this note", "text": "The colleague's words"})
        for keep, wanted in (("mine", "My words"), ("theirs", "The colleague's words")):
            with self.subTest(keep=keep):
                self.calls.clear()
                self.answer(NOTES, clash, Answer(body={"rev": "rev-9", "changed": True}))
                page = self.draft()
                self.write_note(page, "My words")
                page.wait_for_selector("#note-clash")
                self.assertIn("The colleague's words", page.inner_text("#note-clash"))
                self.assertEqual(page.input_value("#note-text"), "My words")
                page.click(f"[data-keep={keep}]")
                self.status(page, "Saved")
                self.assertEqual(self.sent(NOTES)[1], {"code": PROP.code, "month": samples.MONTH, "key": HVAC, "text": wanted, "was": "The colleague's words", "rev": "rev-0"})
                self.assertIn(wanted, page.inner_text(f'[data-note-cell="{HVAC}"]'))
                self.assertEqual(page.evaluate("REPORT.rev"), "rev-0")
                self.assertTrue(page.is_visible("#outdated"))

    def test_someone_else_changed_the_report(self):
        """The note is saved, but the page keeps its old rev and cannot be made final until it is reloaded."""
        told = "Someone else changed this report. Reload to see it."
        self.answer(NOTES, *[Answer(body={"rev": f"rev-{n}", "changed": changed}) for n, changed in ((1, False), (5, True), (6, True), (7, False))])
        self.answer(FINAL, Answer(body={"version": "v1", "finalBy": "Dana", "finalAt": "2026-10-18T15:00:00Z"}))
        page = self.draft()
        self.write_note(page, "First")
        self.status(page, "Saved")
        for text, code in (("Second", "6500-0040"), ("Third", "6500-0150"), ("Fourth", "6500-0180")):
            self.write_note(page, text, code)
            self.status(page, "Saved")
            self.assertIn(text, page.inner_text(f'[data-note-cell="{code}"]'))
            self.assertIn(told, self.text(page, "#account"))
            self.assertEqual(page.evaluate("REPORT.rev"), "rev-1")
        self.assertEqual([b["rev"] for b in self.sent(NOTES)], ["rev-0", "rev-1", "rev-1", "rev-1"])
        page.keyboard.press("Escape")
        for tab in TABS:
            self.go(page, tab)
            self.assertIn(told, self.text(page, "#outdated"))
        page.click("#mark-final")
        self.assertIn(told, self.text(page, "#final"))
        self.assertTrue(page.is_disabled("#final-save"))
        page.fill("#final-name", "Dana")
        page.keyboard.press("Enter")
        self.assertEqual(self.sent(FINAL), [])
        with page.expect_navigation():
            page.click("#final [data-do=reload]")
        self.assertFalse(page.is_visible("#outdated"))
        self.assertEqual(page.locator("#tabs [aria-current]").inner_text().strip(), "Charts")

    def test_back_asks_before_typed_text_is_lost(self):
        """The question is on the page itself, because Safari on an iPhone does not show the browser's own."""
        native = []
        page = self.draft()
        page.on("dialog", lambda d: (native.append(d.type), d.accept()))
        self.edit_note(page, "Typed but not saved")
        page.keyboard.press("Escape")
        page.click("#back")
        self.assertIn("HVAC Supplies/Repairs", page.inner_text("#question"))
        self.assertEqual(page.evaluate("document.activeElement.textContent"), "Stay")
        page.keyboard.press("Escape")
        self.assertFalse(page.is_visible("#question"))
        self.assertEqual(page.evaluate("document.activeElement.id"), "back")
        page.click("#back")
        page.click("#question button:text-is('Stay')")
        self.assertIn("/api/monthly_report", page.url)
        self.open_note(page)
        self.assertEqual(page.input_value("#note-text"), "Typed but not saved")
        page.keyboard.press("Escape")
        page.click("#back")
        with page.expect_navigation():
            page.click("#question button:text-is('Leave')")
        self.assertTrue(page.url.endswith("/monthly.html#create"))
        self.assertEqual(native, [])

    def test_back_asks_while_a_note_is_being_saved(self):
        page = self.draft()
        page.evaluate("()=>{ window.fetch=()=>new Promise(done=>{ window.answer=()=>done(new Response('{\"rev\":\"rev-1\",\"changed\":false}')); }); }")
        self.write_note(page, "On its way")
        page.keyboard.press("Escape")
        page.click("#back")
        self.assertIn("still being saved", page.inner_text("#question"))
        page.evaluate("answer()")
        page.wait_for_function("document.querySelector('#question').textContent.includes('Everything is saved now')")
        with page.expect_navigation():
            page.click("#question button:text-is('Leave')")

    def test_back_goes_at_once_when_nothing_is_typed(self):
        page = self.draft()
        self.open_note(page)
        page.keyboard.press("Escape")
        with page.expect_navigation():
            page.click("#back")
        self.assertTrue(page.url.endswith("/monthly.html#create"))

    def test_reload_asks_before_typed_text_is_lost(self):
        self.answer(NOTES, Answer(body={"rev": "rev-5", "changed": True}))
        native = []
        page = self.draft()
        page.on("dialog", lambda d: (native.append(d.type), d.accept()))
        self.write_note(page, "Saved words")
        self.status(page, "Saved")
        self.type_note(page, "Typed but not saved")
        page.click("#account [data-do=reload]")
        page.click("#question button:text-is('Stay')")
        self.assertEqual(page.input_value("#note-text"), "Typed but not saved")
        page.keyboard.press("Escape")
        page.click("#mark-final")
        page.click("#final [data-do=reload]")
        page.click("#question button:text-is('Stay')")
        self.assertTrue(page.is_visible("#final"))
        page.click("#final [data-do=reload]")
        with page.expect_navigation():
            page.click("#question button:text-is('Reload')")
        self.assertEqual(native, [])

    def test_expired_sign_in_keeps_note(self):
        self.answer(NOTES, Answer(401, {"error": "Sign in first"}), Answer(body={"rev": "rev-1"}))
        self.answer(SESSION, Answer(401, {"error": "Wrong password"}), Answer(body={"signedIn": True}))
        page = self.draft()
        self.write_note(page, "Still here")
        page.wait_for_selector("#gate")
        page.fill("#gate-password", "not it")
        page.keyboard.press("Enter")
        page.wait_for_function("document.querySelector('#gate-error').textContent==='Wrong password'")
        page.fill("#gate-password", "made-up")
        page.keyboard.press("Enter")
        self.status(page, "Saved")
        self.assertFalse(page.is_visible("#gate"))
        self.assertEqual(page.input_value("#note-text"), "Still here")
        self.assertEqual([b["text"] for b in self.sent(NOTES)], ["Still here", "Still here"])
        self.assertEqual(self.sent(SESSION), [{"password": "not it"}, {"password": "made-up"}])

    def test_sign_in_is_asked_once(self):
        self.answer(NOTES, Answer(401, {"error": "Sign in first"}))
        self.answer(SESSION, Answer(body={"signedIn": True}))
        page = self.draft()
        self.write_note(page, "Again")
        page.fill("#gate-password", "made-up")
        page.keyboard.press("Enter")
        self.status(page, "Not saved")
        self.assertEqual(len(self.sent(NOTES)), 2)
        self.assertFalse(page.is_visible("#gate"))

    def test_closing_the_sign_in_box_keeps_note(self):
        self.answer(NOTES, Answer(401, {"error": "Sign in first"}))
        page = self.draft()
        self.write_note(page, "Not now")
        page.wait_for_selector("#gate")
        page.keyboard.press("Escape")
        self.status(page, "Not saved")
        self.assertEqual(page.input_value("#note-text"), "Not now")

    # ---- mark final
    def test_mark_final_dialog(self):
        self.answer(FINAL, Answer(409, {"error": "Something changed since you opened this report. Reload it first."}))
        page = self.draft(warnings=["The General Ledger was not downloaded, so the report has no ledger notes."])
        page.click("#mark-final")
        dialog = page.inner_text("#final")
        self.assertIn("The General Ledger was not downloaded", dialog)
        self.assertIn("History", dialog)
        page.click("#final-save")
        self.assertEqual(self.sent(FINAL), [])  # the name is required
        page.fill("#final-name", "Dana")
        page.click("#final-save")
        page.wait_for_selector("#final [data-do=reload]")
        self.assertIn("Something changed since you opened this report", page.inner_text("#final"))
        self.assertEqual(self.sent(FINAL), [{"run": "run-1", "by": "Dana", "rev": "rev-0", "built": AT, "capexIncomplete": False}])
        with page.expect_navigation():
            page.click("#final [data-do=reload]")

    def test_mark_final_turns_editing_off(self):
        self.answer(NOTES, Answer(body={"rev": "rev-1"}))
        # someone else was first with the same draft: the header shows what is stored, not what was typed
        self.answer(FINAL, Answer(body={"version": "v2", "code": PROP.code, "month": samples.MONTH, "finalBy": "Robin",
                                        "finalAt": "2026-10-18T15:00:00Z"}))
        self.answer("/api/monthly_report", Answer(body=b"zip", headers={"Content-Disposition": 'attachment; filename="all.zip"'}))
        page = self.draft()
        self.write_note(page, "New words")
        self.status(page, "Saved")
        page.keyboard.press("Escape")
        page.click("#mark-final")
        page.fill("#final-name", "Dana")
        page.keyboard.press("Enter")
        page.wait_for_function("document.querySelector('#meta').textContent.includes('Final v2, by Robin, Oct 18, 2026')")
        self.assertEqual(self.sent(FINAL)[0]["rev"], "rev-1")
        self.assertFalse(page.is_visible("#mark-final"))
        self.assertEqual(page.get_attribute("#back", "href"), "/monthly.html#history")
        self.assertIn(f"final={PROP.code}/{samples.MONTH}/v2", page.url)
        self.open_note(page)
        self.assertFalse(page.is_editable("#note-text"))
        page.keyboard.press("Escape")
        page.click("#download")
        with page.expect_download():
            page.click("#download-menu >> text=Everything")
        self.assertEqual(self.calls[-1]["query"], {"final": f"{PROP.code}/{samples.MONTH}/v2", "file": "zip", "download": "1"})

    def test_mark_final_waits_for_a_note_that_is_being_saved(self):
        page = self.draft()
        page.evaluate("()=>{ window.fetch=()=>new Promise(done=>{ window.answer=()=>done(new Response('{\"rev\":\"rev-1\"}')); }); }")
        self.write_note(page, "On its way")
        self.status(page, "Saving")
        page.keyboard.press("Escape")
        page.click("#mark-final")
        self.assertIn("still being saved", page.inner_text("#final"))
        self.assertTrue(page.is_disabled("#final-save"))
        page.evaluate("answer()")
        page.wait_for_function("!document.querySelector('#final-save').disabled")
        self.assertNotIn("still being saved", page.inner_text("#final"))

    def test_no_answer_to_mark_final(self):
        page = self.draft()
        page.evaluate("()=>{ window.fetch=()=>Promise.reject(new TypeError('no network')); }")
        page.click("#mark-final")
        page.fill("#final-name", "Dana")
        page.click("#final-save")
        page.wait_for_function("document.querySelector('#final-error').textContent.includes('Look in History')")
        self.assertIn("Draft", page.inner_text("#meta"))
        self.assertTrue(page.is_enabled("#final-save"))

    def test_an_expired_draft_cannot_be_final(self):
        self.answer(FINAL, Answer(410, {"error": "This draft has expired. Run it again."}))
        page = self.draft()
        page.click("#mark-final")
        page.fill("#final-name", "Dana")
        page.click("#final-save")
        page.wait_for_function("document.querySelector('#final').textContent.includes('This draft has expired. Run it again.')")
        self.assertIn("Draft", page.inner_text("#meta"))

    # ---- view mode and files
    def test_view_mode_hides_editing(self):
        page = self.final(notes={HVAC: "Saved words"})
        self.assertRegex(self.text(page, "#meta"), r"Final v2, by Dana, Oct 18, 2026")
        self.assertEqual(page.get_attribute("#back", "href"), "/monthly.html#history")
        self.assertFalse(page.is_visible("#mark-final"))
        self.open_note(page)
        self.assertEqual(page.input_value("#note-text"), "Saved words")
        self.assertFalse(page.is_editable("#note-text"))
        self.assertFalse(page.is_visible("#note-save") or page.is_visible("#note-edit"))
        self.assertIn("final", page.inner_text("#account"))
        self.assertNotIn("Add note", page.inner_text("#view"))

    def test_file_opened_from_disk(self):
        for state in ({"mode": "view"}, {"mode": "view", "version": "v1", "finalBy": "Dana", "finalAt": "2026-10-18T15:00:00Z"}, {"mode": "draft"}):
            with self.subTest(state=state):
                page = self.open_file(with_state(self.html, {**self.state, **state}), self.tmp)
                self.assertFalse(page.is_visible("#back"))
                self.assertFalse(page.is_visible("#mark-final"))
                page.click("#download")
                self.assertEqual([t.strip() for t in page.locator("#download-menu button").all_inner_texts()], ["Report (PDF)", "Report (Excel)"])
                page.keyboard.press("Escape")
                self.open_note(page)
                self.assertFalse(page.is_editable("#note-text"))
        self.assertEqual(self.calls, [])

    def test_downloads(self):
        self.answer("/api/monthly_report", Answer(413, {"error": "Too large to send together. Download the files one by one."}),
                    Answer(body=b"PK-made-up", headers={"Content-Disposition": 'attachment; filename="T12 September.xlsx"'}))
        page = self.draft()
        page.click("#download")
        page.click("#download-menu >> text=Everything")
        page.wait_for_function("document.querySelector('#message').textContent.includes('Too large to send together')")
        page.click("#download")
        with page.expect_download() as got:
            page.click("#download-menu button:text-is('T12')")
        self.assertEqual(got.value.suggested_filename, "T12 September.xlsx")
        self.assertEqual(got.value.path().read_bytes(), b"PK-made-up")
        self.assertEqual([c["query"] for c in self.calls], [{"run": "run-1", "file": f, "download": "1"} for f in ("zip", "t12")])

    def test_a_download_without_a_name_gets_one(self):
        self.answer("/api/monthly_report", Answer(body=b"made up"))
        page = self.draft()
        for item, ending in (("Everything (.zip)", "zip"), ("Report (HTML)", "html"), ("Delinquency", "xlsx")):
            page.click("#download")
            with page.expect_download() as got:
                page.click(f"#download-menu >> text={item}")
            self.assertRegex(got.value.suggested_filename, rf"^49th St Apartments .*2026-09.*\.{ending}$")

    # ---- the state decides, not the browser
    def test_own_state_wins_over_browser_storage(self):
        page = self.draft({"storage": OLD_STORAGE}, notes={"6500-0150": "From the state"})
        self.assertEqual(page.locator("#tabs [aria-current]").inner_text().strip(), "Summary")
        self.assertIn("260 units", self.text(page, "#meta"))
        self.go(page, "bva")
        self.assertIn("$9,600,000", page.inner_text("#view"))
        self.go(page, "t12")
        page.click("[data-do=expand]")
        self.assertIn("From the state", page.inner_text("#view"))
        self.assertNotIn("A note from this browser", page.inner_text("#view"))

    def test_app_modes_write_nothing_to_browser_storage(self):
        self.answer(NOTES, Answer(body={"rev": "rev-1"}))
        for page in (self.draft({"init": WATCH_STORAGE}), self.final({"init": WATCH_STORAGE})):
            for tab in TABS:
                self.go(page, tab)
            if page.is_visible("#mark-final"):
                self.write_note(page, "Words")
                self.status(page, "Saved")
                page.keyboard.press("Escape")
            page.click("#theme")
            self.assertEqual(set(page.evaluate("storageUse")), {"getItem monthly-theme", "setItem monthly-theme", "getItem monthly-column-widths"})  # looks only, no data
            self.assertEqual(page.evaluate("localStorage.getItem('monthly-theme')"), "dark")

    def test_delinquency_is_a_dated_snapshot(self):
        """It is always taken on the day of the run, so a September report can carry December's delinquency."""
        for printed, shown in (("Printed 12/24/2026 9:41:07 AM", "as of Dec 24, 2026"), (None, "as of December 2026")):
            with self.subTest(printed=printed):
                later = samples.delinquency(self.tmp / "later.xlsx", PROP.name, heading=True, month="2026-12", printed=printed)
                html = built(self.tmp, [*[p for k, p in self.files.items() if k != "dq"], later], self.state)
                page = self.open_served(html)
                self.assertIn("September 2026", self.text(page, "#meta"))
                self.assertFalse(page.is_visible("#warnings"))
                for tab in ("summary", "del"):
                    self.go(page, tab)
                    self.assertIn(shown, self.text(page, "#view"))
                    self.assertIn("of September rent", self.text(page, "#view"))

    def test_text_is_shown_literally(self):
        files = samples.make_reports(self.tmp / "evil", PROP.name, evil=True)
        state = {**self.state, "warnings": [EVIL], "notes": {"6500-0150": EVIL}, "mode": "view", "version": "v2", "finalBy": EVIL, "finalAt": "2026-10-18T15:00:00Z",
                 "property": {**self.state["property"], "name": f"49th {EVIL}"}}
        watch = "window.hacked=0; window.alert=()=>{hacked++};"
        page = self.open_served(built(self.tmp, files.values(), state), f"final={PROP.code}/{samples.MONTH}/v2", init=watch)
        for tab in TABS:
            self.go(page, tab)
            for button in page.locator("[data-do=expand]").all():
                button.click()
        self.assertIn(EVIL, page.inner_text("h1"))
        self.assertIn(EVIL, page.inner_text("#warnings"))
        self.assertIn(EVIL, page.inner_text("#meta"))
        self.go(page, "del")
        self.assertGreaterEqual(page.inner_text("#view").count(EVIL), 2)  # a resident's name and note
        self.go(page, "t12")
        self.assertIn(EVIL, page.inner_text('[data-note-cell="6500-0150"]'))
        self.open_note(page)
        self.assertGreaterEqual(page.inner_text("#account").count(EVIL), 3)  # the account, a vendor, a description
        page.keyboard.press("Escape")
        page.locator(f'tr:has([data-note-cell="{HVAC}"]) .led').hover()
        self.assertIn(EVIL, page.inner_text("#tip"))  # the note, from the ledger's descriptions
        self.assertEqual(page.evaluate("[hacked,document.querySelectorAll('img[src=x]').length]"), [0, 0])

    # ---- look and keyboard
    def test_no_sideways_scroll(self):
        for width in (1440, 390):
            page = self.draft({"width": width}, warnings=["The General Ledger was not downloaded, so the report has no ledger notes."])
            for dark in (False, True):
                for tab in TABS:
                    self.go(page, tab)
                    for button in page.locator("[data-do=expand][aria-expanded=false]").all():
                        button.click()
                    with self.subTest(width=width, dark=dark, tab=tab):
                        self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), width)
                page.click("#theme")

    def test_theme_is_light_unless_chosen(self):
        page = self.draft({"storage": {"monthly-theme": "dark"}})
        self.assertTrue(page.evaluate("document.documentElement.classList.contains('dark')"))
        page = self.draft()
        page.emulate_media(color_scheme="dark")
        page.reload()
        self.assertFalse(page.evaluate("document.documentElement.classList.contains('dark')"))

    def test_groups_and_search(self):
        page = self.draft()
        self.go(page, "t12")
        rows = page.locator("#view tr.acc:visible")
        self.assertEqual(rows.count(), 0)
        page.focus('[data-do=toggle][data-key="6500-9999"]')
        page.keyboard.press("Enter")
        self.assertEqual(rows.count(), 4)
        self.assertEqual(page.evaluate("document.activeElement.getAttribute('aria-expanded')"), "true")
        page.fill("#view .search input", "insurance")
        self.assertEqual([t.split("\t")[0] for t in rows.all_inner_texts()], ["6800-0010Property Insurance"])
        page.fill("#view .search input", "zzz")
        self.assertIn("No account matches", page.inner_text("#view table"))
        page.fill("#view .search input", "")
        self.assertEqual(rows.count(), 4)

    def test_keyboard_and_focus(self):
        page = self.draft()
        active = "document.activeElement.id||document.activeElement.dataset.key||document.activeElement.className"
        self.go(page, "t12")
        page.focus('[data-do=toggle][data-key="6500-9999"]')
        page.keyboard.press("Enter")
        note = f'[data-note-cell="{HVAC}"] button'
        page.focus(note)
        page.keyboard.press("Enter")
        self.assertEqual(page.evaluate(active), "note-edit")
        page.keyboard.press("Enter")
        self.assertEqual(page.evaluate(active), "note-text")
        page.keyboard.press("Escape")
        self.assertFalse(page.is_visible("#account"))
        self.assertEqual(page.evaluate(active), HVAC)
        page.focus("#download")
        page.keyboard.press("Enter")
        self.assertTrue(page.evaluate("document.querySelector('#download-menu').contains(document.activeElement)"))
        page.keyboard.press("Escape")
        self.assertEqual(page.evaluate(active), "download")
        page.focus("#mark-final")
        page.keyboard.press("Enter")
        self.assertEqual(page.evaluate(active), "final-name")
        page.keyboard.press("Escape")
        self.assertEqual(page.evaluate(active), "mark-final")
        self.go(page, "charts")
        full = page.locator("[data-do=full]").first
        full.focus()
        page.keyboard.press("Enter")
        self.assertTrue(page.is_visible("dialog.full svg"))
        page.keyboard.press("Escape")
        self.assertFalse(page.is_visible("dialog.full"))
        self.assertTrue(full.evaluate("el=>el===document.activeElement"))

    def test_tables_have_headers_and_charts_have_labels(self):
        page = self.draft()
        for tab in TABS:
            self.go(page, tab)
            with self.subTest(tab=tab):
                self.assertEqual(page.evaluate("[...document.querySelectorAll('#view thead')].filter(h=>!h.querySelector('th[scope=col]')).length"), 0)
                self.assertEqual(page.evaluate("[...document.querySelectorAll('#view tbody tr:not(.sep):not(.none)')].filter(r=>!r.querySelector('th[scope=row]')).length"), 0)
        charts = page.locator("#view .plot svg[role=img]")
        self.assertEqual(charts.count(), 8)
        self.assertEqual(page.locator("#view [data-do=full]").count(), 8)
        for chart in charts.all():
            self.assertGreater(chart.locator("text.val,text.hi").count(), 2)

    def test_charts_take_negative_and_missing_months(self):
        page = self.draft()
        drawn = page.evaluate("""()=>{ const labels=["Jan 26","Feb 26","Mar 26"], v=[-52000,null,91000], none=[null,null,null], n=[null,4,6];
            const charts=[barChart({name:"a",labels,values:v}),barChart({name:"b",labels,values:[-9000,-8000,-1000]}),barChart({name:"c",labels,values:none}),
              lineChart({name:"d",labels,values:[-.1,null,.2],budget:[null,null,.3]}),lineChart({name:"e",labels,values:none}),groupChart({name:"f",labels,series:[["x",v,"--c1"],["y",[1000,2000,-3000],"--c2"]]}),
              stackChart({name:"g",labels,series:[["x",n,"--c1"],["y",[2,null,3],"--c2"]],under:[]}),funnelChart([["Prospects",0],["Signed",null]])];
            return charts.map(c=>{ const box=put(document.createElement("div"),c); document.body.append(box); box.style.width="680px"; const svg=box.querySelector("svg"); if(!svg)return [box.textContent.trim()];
              const f=svg.getBoundingClientRect(), out=[...svg.querySelectorAll("text")].filter(t=>{ const r=t.getBoundingClientRect(); return r.top<f.top-2||r.bottom>f.bottom+2; }).length;
              return [/NaN|Infinity|undefined/.test(box.innerHTML),out,[...svg.querySelectorAll("text.val,text.hi")].map(t=>t.textContent)]; }); }""")
        self.assertEqual(drawn[0], [False, 0, ["-\xa0$52K", "$91K"]])
        self.assertEqual(drawn[1], [False, 0, ["-\xa0$9K", "-\xa0$8K", "-\xa0$1K"]])
        self.assertEqual(drawn[2], [False, 0, []])
        self.assertEqual(drawn[3][:2], [False, 0])
        self.assertEqual(drawn[4], ["No figures yet."])
        self.assertEqual([d[:2] for d in drawn[5:]], [[False, 0]] * 3)

    def test_the_note_shows_on_hover_and_the_ledger_lines_on_click(self):
        page = self.draft(notes={"6500-0150": "Agreed with the vendor"})
        self.go(page, "bva")
        page.click("[data-do=expand]")
        figure = lambda code: page.locator(f'tr:has(.code:text-is("{code}")) .led')
        figure(HVAC).hover()
        self.assertEqual(page.inner_text("#tip"), page.evaluate(f"noteOf('{HVAC}').text"))
        self.assertIn("Compressor = $1,480", page.inner_text("#tip"))
        figure("6500-0150").hover()
        self.assertEqual(page.inner_text("#tip"), "Agreed with the vendor")
        figure(HVAC).click()
        self.assertFalse(page.is_visible("#tip"))
        self.assertIn("HVAC Supplies/Repairs", page.inner_text("#account h2"))
        self.assertEqual(page.inner_text("#account tfoot td:last-child"), "$1,610.00")  # their net change

    def test_the_ledger_lines_sort_by_column(self):
        page = self.draft()
        self.open_note(page)
        column = lambda n: page.locator(f"#account tbody td:nth-child({n})").all_inner_texts()
        amounts = lambda: [float(re.sub(r"[$,\s]", "", t)) for t in column(4)]
        sorts = "[...document.querySelectorAll('#account thead th')].map(th=>th.getAttribute('aria-sort'))"
        before = column(3)
        self.assertGreater(len(before), 2)
        self.assertEqual(page.evaluate(sorts), [None] * 4)
        page.click("#account th:nth-child(4) button")  # the largest first
        self.assertEqual(amounts(), sorted(amounts(), reverse=True))
        self.assertEqual(page.evaluate(sorts), [None, None, None, "descending"])
        page.click("#account th:nth-child(4) button")
        self.assertEqual(amounts(), sorted(amounts()))
        page.click("#account th:nth-child(3) button")
        self.assertEqual(column(3), ["Unit #214 - Compressor", "Unit #318 - Capacitor", "Unit #1015 - Capacitor"])  # units as numbers
        self.assertEqual(page.evaluate(sorts), [None, None, "ascending", None])
        page.click("#account th:nth-child(1) button")
        self.assertEqual(column(3), before)  # the ledger is in order of date
        page.keyboard.press("Enter")
        self.assertEqual(column(1), sorted(column(1), reverse=True))
        self.assertEqual(page.inner_text("#account tfoot td:last-child"), "$1,610.00")

    def test_a_figure_shows_its_own_lines_when_two_accounts_share_a_note(self):
        page = self.draft()
        page.evaluate("""()=>{ const line=(desc,net)=>({date:"09/01/2026",ref:"",vendor:"",desc,net}); const {accounts}=data.gl.data;
            accounts["4100-0001"]={name:"Rent",txns:[line("Rent",-900)],net:-900}; accounts["4100-0010"]={name:"Gross Potential Rent",txns:[line("Market rent",-250)],net:-250}; render(); }""")
        total = lambda: page.inner_text("#account tfoot td:last-child")
        self.go(page, "bva")
        page.click("[data-do=expand]")
        page.locator('tr:has(.code:text-is("4100-0001")) .led').click()
        self.assertEqual((page.inner_text("#account h2"), total()), ("Rent", "$900.00"))
        self.assertIn("shared by Gross Potential Rent and Rent", page.inner_text("#account .lab"))
        page.keyboard.press("Escape")
        self.go(page, "t12")
        page.locator('tr:has([data-note-cell="4100-0010"]) .led').click()
        self.assertEqual((page.inner_text("#account h2"), total()), ("Gross Potential Rent", "$1,150.00"))
        page.click("#account th:nth-child(4) button")  # the biggest first
        self.assertEqual(page.locator("#account tbody td:nth-child(4)").all_inner_texts(), ["$900.00", "$250.00"])

    def test_the_note_is_locked_until_the_pen_is_clicked(self):
        self.answer(NOTES, Answer(body={"rev": "rev-1"}))
        page = self.draft()
        self.open_note(page)
        self.assertFalse(page.is_editable("#note-text") or page.is_visible("#note-save"))
        self.assertFalse(page.is_visible("#note-text"))  # only the words are shown
        self.assertIn("Compressor", page.inner_text("#note-shown"))
        page.click("#note-shown")
        self.assertFalse(page.is_visible("#note-text"))
        page.click("#note-edit")
        self.assertTrue(page.is_editable("#note-text") and page.is_visible("#note-save"))
        self.assertFalse(page.is_visible("#note-edit"))
        self.assertEqual(page.evaluate("document.activeElement.id"), "note-text")
        page.fill("#note-text", "Not this")
        page.click("#note-undo")
        self.assertIn("Compressor", page.input_value("#note-text"))
        self.assertFalse(page.is_editable("#note-text"))
        self.assertEqual(page.evaluate("document.activeElement.id"), "note-edit")
        self.type_note(page, "This")
        page.click("#note-save")
        self.status(page, "Saved")
        self.assertEqual((page.input_value("#note-text"), page.is_editable("#note-text")), ("This", False))
        self.assertEqual([b["text"] for b in self.sent(NOTES)], ["This"])

    def test_typed_text_that_is_not_saved_opens_unlocked(self):
        page = self.draft()
        self.edit_note(page, "Half a th")
        page.keyboard.press("Escape")
        self.open_note(page)
        self.assertEqual((page.input_value("#note-text"), page.is_editable("#note-text")), ("Half a th", True))
        page.keyboard.press("Escape")
        page.mouse.click(5, 5)
        self.open_note(page)
        page.mouse.click(5, 5)  # beside the popup
        self.assertFalse(page.is_visible("#account"))

    def test_add_note_can_be_typed_at_once(self):
        page = self.draft()
        self.open_note(page, "6800-0010")
        self.assertTrue(page.is_editable("#note-text"))
        self.assertEqual(page.locator("#account table").count(), 0)

    def test_the_box_of_a_chart_opens_where_there_is_room(self):
        for width in (1440, 390):
            page = self.draft({"width": width})
            self.go(page, "charts")
            chart = page.locator("#view .chart").first
            chart.scroll_into_view_if_needed()
            chart.locator(".plot").evaluate("el=>el.scrollLeft=9999")  # a phone shows a part of the chart
            for full in (False, True):
                if full:
                    chart.locator("[data-do=full]").click()
                plot = page.locator("dialog.full .plot" if full else "#view .chart:first-child .plot").first
                plot.evaluate("el=>el.scrollLeft=9999")
                edge = plot.bounding_box()
                last = plot.locator(".hit").last.bounding_box()
                x, y = min(last["x"] + last["width"], edge["x"] + edge["width"]) - 6, last["y"] + 60
                page.mouse.move(x - 2, y)
                page.mouse.move(x, y)
                with self.subTest(width=width, full=full):
                    box = page.locator("#tip").bounding_box()
                    self.assertEqual(len(page.inner_text("#tip").splitlines()), 4)  # the month and three figures, a line each
                    self.assertEqual(page.inner_text("#tip strong"), "Sep 26")
                    self.assertLess(box["height"], 100)
                    self.assertLessEqual(box["x"] + box["width"], x)  # to the left of the pointer
                    self.assertGreaterEqual(box["x"], 0)
                    self.assertTrue(page.evaluate("document.querySelector('#tip').matches(':popover-open')"))  # above the full screen too
        page = self.draft()
        self.go(page, "charts")
        first = page.locator("#view .hit").first.bounding_box()
        page.mouse.move(first["x"] + 5, first["y"] + 60)
        self.assertGreater(page.locator("#tip").bounding_box()["x"], first["x"] + 5)

    def test_every_amount_has_its_dollar_sign(self):
        page = self.draft()
        for tab in TABS:
            self.go(page, tab)
            plain = page.evaluate(r"""()=>{ const out=[];
                for(const table of document.querySelectorAll('#view table')){ const heads=[...table.querySelectorAll('thead tr:last-child>*')].map(h=>h.textContent.trim());
                    for(const cell of table.querySelectorAll('tbody td'))if(/^[(−-]?[\d,.]+\)?$/.test(cell.textContent.trim())&&heads[cell.cellIndex]!=='Times late')out.push([heads[cell.cellIndex],cell.textContent]); }
                return out; }""")
            with self.subTest(tab=tab):
                self.assertEqual(plain, [])
        self.go(page, "bva")
        self.assertRegex(page.inner_text("#view"), r"-\xa0\$[\d,]+")  # a negative one
        self.assertNotRegex(page.inner_text("#view"), r"\(\$|−")

    def test_buttons_have_our_own_hover_label(self):
        colors = {}
        for dark in (False, True):
            page = self.draft({"storage": {"monthly-theme": "dark"}} if dark else None)
            hint = lambda: page.inner_text("#hint") if page.is_visible("#hint") else None
            page.hover("#theme")
            page.wait_for_selector("#hint")
            self.assertEqual(hint(), "Light or dark")
            self.assertEqual(page.locator("[title]").count(), 0)  # the browser shows none of its own
            look = "b=>{ const s=getComputedStyle(b), c=getComputedStyle(document.querySelector('.card')); return [s.backgroundColor===c.backgroundColor,s.borderRadius,s.color]; }"
            same, radius, colors[dark] = page.eval_on_selector("#hint", look)
            self.assertEqual((same, radius), (True, "8px"))
            box, button = page.locator("#hint").bounding_box(), page.locator("#theme").bounding_box()
            self.assertTrue(box["y"] >= button["y"] + button["height"] and box["x"] + box["width"] <= 1440, box)
            page.click("#theme")
            self.assertIsNone(hint())  # out of the way once it is clicked
            self.go(page, "charts")
            page.locator("[data-do=full]").first.hover()
            page.wait_for_selector("#hint:has-text('Full screen')")
            page.locator("[data-do=full]").first.click()
            page.hover("#zoom-1")
            page.wait_for_selector("#hint:has-text('Zoom in')")  # above the full screen too
            page.mouse.move(600, 500)
            self.assertIsNone(hint())
            page.keyboard.press("Tab")
            self.assertIsNotNone(hint())
            page.keyboard.press("Escape")
            self.assertIsNone(hint())
        self.assertNotEqual(colors[False], colors[True])

    # ---- marking cells
    def drag(self, page, start, end, **options):
        a, b = start.bounding_box(), end.bounding_box()
        page.mouse.move(a["x"] + a["width"] / 2, a["y"] + a["height"] / 2)
        page.mouse.down()
        page.mouse.move(b["x"] + b["width"] / 2 - 3, b["y"] + b["height"] / 2, steps=4)
        page.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
        page.mouse.up()

    def marked(self, page):
        """name -> text, per kind of figure"""
        return page.locator("#marks dl").evaluate_all("all=>all.map(dl=>Object.fromEntries([...dl.children].map(d=>[d.children[0].textContent,d.children[1].textContent])))")

    def test_marked_cells_add_up(self):
        page = self.draft()
        self.go(page, "bva")
        page.click("[data-do=expand]")
        cell = lambda code, n: page.locator(f'#view tr:has(.code:text-is("{code}")) td').nth(n)
        exact = lambda code, n: cell(code, n).evaluate("td=>+td.querySelector('data').value")
        rows = ("6500-0020", "6500-0040", "6500-0150", "6500-0180")
        cell(rows[1], 0).scroll_into_view_if_needed()
        self.drag(page, cell(rows[0], 0), cell(rows[-1], 1))  # starts on a figure that opens a popup with a click
        self.assertFalse(page.is_visible("#account"))
        values = [exact(code, n) for code in rows for n in (0, 1)]
        dollars = lambda v: ("-\xa0" if v < 0 else "") + f"${abs(v):,.2f}"
        self.assertEqual(self.marked(page), [{"Sum": dollars(sum(values)), "Average": dollars(sum(values) / 8), "Count": "8"}])
        self.assertEqual(page.locator("td.marked").count(), 8)
        bar = page.locator("#marks>div").bounding_box()  # floats: free on all sides
        self.assertTrue(bar["x"] > 100 and bar["x"] + bar["width"] < 1340 and bar["y"] + bar["height"] < 895, bar)
        cell(rows[0], 1).click(modifiers=["Control"])  # takes one away
        self.assertEqual(self.marked(page)[0]["Count"], "7")
        cell(rows[0], 3).click(modifiers=["Control"])  # and adds one of another kind
        self.assertEqual([m["Count"] for m in self.marked(page)], ["7", "1"])
        self.assertTrue(self.marked(page)[1]["Sum"].endswith("%"))
        cell(rows[0], 1).click()
        self.assertFalse(page.is_visible("#marks"))  # one cell needs no sum
        cell(rows[2], 1).click(modifiers=["Shift"])
        self.assertEqual(self.marked(page)[0]["Sum"], dollars(sum(exact(code, 1) for code in rows[:3])))
        page.keyboard.press("Escape")
        self.assertEqual((page.is_visible("#marks"), page.locator("td.marked").count()), (False, 0))
        self.drag(page, cell(rows[0], 1), cell(rows[1], 1))
        self.go(page, "t12")
        self.assertFalse(page.is_visible("#marks"))
        self.go(page, "bva")
        cell(rows[0], 0).locator("button").click()  # still opens with a plain click
        self.assertTrue(page.is_visible("#account"))
        lines = page.locator("#account tbody td:nth-child(4)")
        self.drag(page, lines.first, lines.last)
        self.assertEqual(self.marked(page), [{"Sum": "$1,610.00", "Average": "$536.67", "Count": "3"}])
        self.assertTrue(page.locator("#account #marks").is_visible())
        page.mouse.move(5, 5)
        page.keyboard.press("Escape")
        self.assertFalse(page.is_visible("#tip"))  # the focus goes back to the figure, without its box
        self.assertFalse(page.is_visible("#marks"))

    def test_cells_are_marked_with_taps_on_a_phone(self):
        page = self.draft({"width": 390})
        self.go(page, "bva")
        cells = page.locator("#view tr.sum td:has(data):not(:has(button))")
        cells.first.scroll_into_view_if_needed()
        for n in (0, 1):
            cells.nth(n).evaluate("""td=>{ for(const [kind,type] of [[PointerEvent,'pointerdown'],[MouseEvent,'mousedown'],[MouseEvent,'mouseup'],[PointerEvent,'click']])
                td.dispatchEvent(new kind(type,{bubbles:true,cancelable:true,pointerType:'touch'})); }""")
        self.assertEqual(self.marked(page)[0]["Count"], "2")
        page.click("#marks [data-do=clear-marks]")
        self.assertFalse(page.is_visible("#marks"))

    # ---- headings
    def test_headings_stay_while_the_page_scrolls(self):
        for width in (1440, 390):
            page = self.draft({"width": width, "height": 700})
            self.go(page, "t12")
            page.click("[data-do=expand]")
            self.assertEqual(page.locator(".frozen").count(), 0)
            page.mouse.move(width / 2, 500)
            page.mouse.wheel(0, 900)
            page.wait_for_selector(".frozen table")
            page.locator("#view .scroll").first.evaluate("el=>{ el.scrollLeft=120; }")
            page.wait_for_function("document.querySelector('.frozen>div').scrollLeft===document.querySelector('#view .scroll').scrollLeft")
            with self.subTest(width=width):
                here = page.evaluate("""()=>{ const lefts=root=>[...document.querySelectorAll(root+' thead tr:last-child>*')].map(c=>Math.round(c.getBoundingClientRect().left)), f=document.querySelector('.frozen>div').getBoundingClientRect(),
                    nav=document.querySelector('.nav').getBoundingClientRect(); return [lefts('.frozen'),lefts('#view .scroll[aria-label^=Trailing]'),f.top>=nav.bottom&&f.top<nav.bottom+12]; }""")
                self.assertEqual(here[0], here[1])
                self.assertTrue(here[2])
                self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), width)
            page.mouse.wheel(0, -5000)
            page.wait_for_function("!document.querySelector('.frozen')")
        page = self.draft({"height": 420})
        self.go(page, "del")
        page.mouse.move(700, 300)
        page.mouse.wheel(0, 460)
        page.wait_for_selector(".frozen table")
        there, button = page.evaluate("scrollY"), page.locator(".frozen th:has-text('Unit') .sort").bounding_box()
        page.mouse.click(button["x"] + 8, button["y"] + button["height"] / 2)  # sorts from there too, and the page stays where it is
        self.assertEqual(page.evaluate("scrollY"), there)
        self.assertEqual(page.get_attribute("#view .scroll th:has-text('Unit')", "aria-sort"), "ascending")
        self.assertEqual(page.get_attribute(".frozen th:has-text('Unit')", "aria-sort"), "ascending")

    def test_the_first_column_can_be_made_wider(self):
        page = self.draft()
        self.go(page, "bva")
        page.click("[data-do=expand]")
        table = '#view [aria-label="Budget vs. actual"] table'
        wide = lambda: round(page.locator(f"{table} tbody tr:first-child>:first-child").bounding_box()["width"])

        def drag(by, grip=f"{table} .grip"):
            box = page.locator(grip).bounding_box()
            x, y = box["x"] + 6, box["y"] + 10
            page.mouse.move(x, y)
            page.mouse.down()
            page.mouse.move(x + by / 2, y)
            page.mouse.move(x + by, y)
            page.mouse.up()

        first = wide()
        drag(120)
        self.assertAlmostEqual(wide(), first + 120, delta=2)
        drag(-first - 60)  # far too narrow: it stops
        self.assertAlmostEqual(wide(), 110, delta=1)
        heights = page.evaluate("[...new Set([...document.querySelectorAll('#view tr.acc')].map(r=>Math.round(r.getBoundingClientRect().height)))]")
        self.assertEqual(len(heights), 1)
        page.locator(f'tr:has(.code:text-is("{HVAC}")) th').hover()
        self.assertIn("HVAC Supplies/Repairs", page.inner_text("#tip"))  # the name that no longer fits
        # another tab and a reload
        self.go(page, "t12")
        self.go(page, "bva")
        self.assertAlmostEqual(wide(), 110, delta=1)
        page.reload()
        self.go(page, "bva")
        self.assertAlmostEqual(wide(), 110, delta=1)
        page.focus(f"{table} .grip")
        page.keyboard.press("ArrowRight")
        self.assertAlmostEqual(wide(), 126, delta=1)
        # from the headings that stay in sight
        page.click("[data-do=expand]")
        page.mouse.move(700, 500)
        page.mouse.wheel(0, 900)
        page.wait_for_selector(".frozen table")
        drag(100, ".frozen .grip")
        self.assertAlmostEqual(wide(), 226, delta=2)
        lefts = page.evaluate("""()=>['.frozen','#view [aria-label="Budget vs. actual"]'].map(r=>[...document.querySelectorAll(r+' thead tr:last-child>*')].map(c=>Math.round(c.getBoundingClientRect().left)))""")
        self.assertTrue(len(lefts[0]) == len(lefts[1]) and all(abs(a - b) <= 1 for a, b in zip(*lefts)), lefts)
        page.mouse.wheel(0, -5000)
        page.wait_for_function("!document.querySelector('.frozen')")
        page.locator(f"{table} .grip").dblclick()
        self.assertAlmostEqual(wide(), first, delta=1)
        self.assertEqual(page.evaluate("Object.keys(widths).length"), 0)
        self.go(page, "del")  # begins with unit numbers
        self.assertEqual(page.locator(".grip").count(), 0)
        for tab in ("summary", "t12", "bva", "cash"):
            self.go(page, tab)
            with self.subTest(tab=tab):
                self.assertGreater(page.locator("#view .grip").count(), 0)
                self.assertEqual(page.locator("#view .grip").count(), page.locator("#view .scroll thead").count())

    def test_tables_in_full_screen(self):
        self.answer(NOTES, Answer(body={"rev": "rev-1"}))
        for tab, width in (("t12", 1440), ("bva", 1440), ("t12", 390)):
            page = self.draft({"width": width, "height": 700})
            self.go(page, tab)
            with self.subTest(tab=tab, width=width):
                page.evaluate("scrollTo(0,200)")
                there = page.evaluate("scrollY")
                rows = page.locator("#view .card:has([data-do=full-table]) tbody tr").count()
                page.locator("#view [data-do=full-table]").evaluate("b=>b.click()")
                box = page.locator("dialog.table").bounding_box()
                self.assertGreater(box["width"] * box["height"], width * 700 * .85)
                self.assertEqual(page.locator("dialog.table tbody tr").count(), rows)
                page.click("dialog.table [data-do=expand]")
                page.locator("dialog.table .scroll").evaluate("el=>{ el.scrollTop=600; }")
                heads = page.locator("dialog.table thead").bounding_box()
                scroll = page.locator("dialog.table .scroll").bounding_box()
                self.assertAlmostEqual(heads["y"], scroll["y"], delta=1)  # the headings stay
                page.fill("dialog.table .search input", "hvac")
                self.assertEqual(page.locator("dialog.table tr.acc:visible").count(), 1)
                figure = page.locator("dialog.table tr.acc:visible .led")
                figure.click()  # a popup opens above it
                self.assertIn("HVAC Supplies/Repairs", page.inner_text("#account h2"))
                self.type_note(page, "From the full screen")
                page.click("#note-save")
                self.status(page, "Saved")
                page.keyboard.press("Escape")
                self.assertFalse(page.is_visible("#account"))
                self.assertTrue(page.is_visible("dialog.table"))
                page.fill("dialog.table .search input", "")
                cells = page.locator("dialog.table tr.acc:visible td:has(data):not(:has(button))")
                cells.nth(0).click()
                cells.nth(1).click(modifiers=["Control"])
                self.assertEqual(self.marked(page)[0]["Count"], "2")
                self.assertTrue(page.is_visible("dialog.table #marks"))
                page.keyboard.press("Escape")
                self.assertEqual((page.locator("dialog").count(), page.locator("#view tbody tr").count() >= rows, page.is_visible("#marks")), (0, True, False))
                self.assertEqual((page.evaluate("scrollY"), page.evaluate("document.activeElement.dataset.do")), (there, "full-table"))
                if tab == "t12":
                    self.assertIn("From the full screen", page.locator(f'[data-note-cell="{HVAC}"]').inner_text())
                page.locator("#view [data-do=full-table]").click()  # and once more, closed with its button
                page.click("dialog.table [data-do=full-table]")
                self.assertEqual(page.locator("dialog").count(), 0)

    def test_a_full_screen_chart_zooms(self):
        page = self.draft()
        self.go(page, "charts")
        page.locator("[data-do=full]").first.click()
        size = lambda: page.locator("dialog.full svg[role=img]").bounding_box()["width"]
        shown = lambda: page.inner_text("#zoom-0")
        fit = size()
        self.assertEqual((shown(), page.is_disabled("#zoom--1")), ("100%", True))
        page.click("#zoom-1")
        page.click("#zoom-1")
        self.assertEqual(shown(), "200%")
        self.assertAlmostEqual(size(), fit * 2, delta=2)
        middle = page.locator("dialog.full .plot").evaluate("el=>(el.scrollLeft+el.clientWidth/2)/el.scrollWidth")
        self.assertAlmostEqual(middle, .5, delta=.02)
        page.keyboard.press("-")
        self.assertEqual(shown(), "150%")
        page.keyboard.press("+")
        page.click("#zoom-0")
        self.assertEqual(shown(), "100%")
        self.assertAlmostEqual(size(), fit, delta=1)
        for _ in range(4):
            page.click("#zoom-1")
        self.assertEqual((shown(), page.is_disabled("#zoom-1"), page.evaluate("document.activeElement.id")), ("400%", True, "zoom-0"))

    # ---- delinquency
    def residents(self, page):
        """What the table shows: unit -> cells, and the lines with sums: name -> cells."""
        rows = page.locator("#residents tr:not(.sep):visible").evaluate_all("rows=>rows.map(r=>[r.className,...(r.className==='acc'||r.className==='none'?[]:[r.cells[0].firstChild.textContent.trim(),r.querySelector('.mut').textContent]),...[...r.cells].slice(r.className==='acc'||r.className==='none'?0:1).map(c=>c.textContent.trim())])")
        return {r[1]: r[2:] for r in rows if r[0] == "acc"}, {r[1]: r[2:] for r in rows if r[0] != "acc"}

    def choose(self, page, key, *texts):
        """Ticks these boxes of a filter, or takes the ticks away."""
        page.click(f"#d-{key}")
        for text in texts:
            page.locator(f"#d-{key}-list label", has=page.locator(f":text-is('{text}')")).or_(page.locator(f"#d-{key}-list label:text-is('{text}')")).first.click()
        page.keyboard.press("Escape")
        self.assertFalse(page.is_visible(f"#d-{key}-list"))

    def test_delinquency_filters(self):
        page = self.draft()
        self.go(page, "del")
        everyone, sums = self.residents(page)
        statuses = lambda: {cells[1] for cells in self.residents(page)[0].values()}
        badge = lambda key: page.inner_text(f"#d-{key} .count") if page.is_visible(f"#d-{key} .count") else ""
        self.assertEqual(len(everyone), len(samples.RESIDENTS))
        self.assertEqual(sums["All accounts"][0], str(len(everyone)))
        self.assertFalse(page.is_visible("#clear-residents"))
        self.choose(page, "status", "Under Eviction", "Evicted")  # several at once
        shown, sums = self.residents(page)
        self.assertEqual((statuses(), badge("status")), ({"Under Eviction", "Evicted"}, "2"))
        self.assertEqual(set(sums), {"Under eviction", "Former residents", "Shown"})
        self.assertEqual(sums["Shown"][0], f"{len(shown)} accounts")
        self.assertIn(f"{len(shown)} of {len(everyone)}", page.inner_text("#view .card:has(#residents) h2"))
        self.choose(page, "status", "Former residents")  # the rest of a group with its own box
        self.assertEqual((statuses(), badge("status")), ({"Under Eviction", "Evicted", "Former"}, "3"))
        self.choose(page, "status", "Former residents", "Current")
        self.assertEqual(statuses(), {"Under Eviction", "Current"})
        self.assertEqual(page.evaluate("[...document.querySelectorAll('#d-status-list [data-whole]')].map(b=>[b.checked,b.indeterminate])"), [[False, True], [False, False]])
        self.choose(page, "owed", "$1,000 to $2,500", "$2,500 to $5,000")
        shown, sums = self.residents(page)
        amounts = [float(re.sub(r"[$,]", "", cells[2])) for cells in shown.values()]
        self.assertTrue(len(amounts) > 1 and all(1000 <= a < 5000 for a in amounts))
        self.assertAlmostEqual(float(re.sub(r"[$,]", "", sums["Shown"][2])), sum(amounts), delta=len(amounts))
        # another tab and back: still chosen. The figures above the table are always of everyone
        self.go(page, "t12")
        self.go(page, "del")
        self.assertEqual((badge("status"), badge("owed"), badge("late"), len(self.residents(page)[0])), ("2", "2", "", len(shown)))
        self.assertIn(f"{len(everyone)} accounts", page.inner_text("#view .strip"))
        page.click("#clear-residents")
        self.assertEqual((len(self.residents(page)[0]), badge("status")), (len(everyone), ""))
        self.choose(page, "late", "Late 6 to 10 times")
        self.assertTrue(all(6 <= int(cells[5]) <= 10 for cells in self.residents(page)[0].values()))
        self.choose(page, "status", "Cancelled")
        self.assertIn("No account matches", page.inner_text("#residents"))
        page.click("#d-late")
        page.click("#d-late-list [data-do=multi-none]")
        page.click("#d-status")  # one list at a time
        self.assertFalse(page.is_visible("#d-late-list"))
        page.click("#d-status-list [data-do=multi-all]")
        self.assertEqual((len(self.residents(page)[0]), set(self.residents(page)[1]) & {"Shown"}), (len(everyone), set()))
        page.mouse.click(5, 5)  # beside the list
        self.assertFalse(page.is_visible("#d-status-list"))
        page.click("#clear-residents")
        page.fill("#view .search input", "712")
        self.assertEqual(list(self.residents(page)[0]), ["712"])

    def test_the_filter_lists_stay_on_the_screen(self):
        for width, height in ((1440, 900), (390, 780), (1100, 420)):
            page = self.draft({"width": width, "height": height})
            self.go(page, "del")
            for key in ("status", "owed", "late"):
                page.click(f"#d-{key}")
                with self.subTest(width=width, key=key):
                    box, button = page.locator(f"#d-{key}-list").bounding_box(), page.locator(f"#d-{key}").bounding_box()
                    self.assertTrue(0 <= box["x"] and box["x"] + box["width"] <= width and 0 <= box["y"] and box["y"] + box["height"] <= height, box)
                    self.assertTrue(box["y"] >= button["y"] + button["height"] or box["y"] + box["height"] <= button["y"])
                page.keyboard.press("Escape")

    def test_averages_of_the_charts(self):
        page = self.draft()
        self.go(page, "charts")
        feet = page.evaluate("Object.fromEntries([...document.querySelectorAll('#view .chart')].map(c=>[c.querySelector('h2').firstChild.textContent.trim(),[c.querySelector('.foot')?.textContent.replace(/\\s+/g,' ')||'',c.querySelectorAll('.avg').length]]))")
        months = page.evaluate("ctx.T.byMonth.map(m=>[m.occupancy,m.opex,m.roe,m.vacancy])")
        mean = lambda n: sum(m[n] for m in months) / 12
        self.assertEqual(feet["Economic occupancy"], [f"Average by month: {mean(0):.1%}", 1])
        self.assertEqual(feet["Expense ratio"], [f"Average by month: {mean(1):.1%}", 1])
        self.assertEqual(feet["Return on equity"], [f"Average by month: {mean(2):.2%}", 1])
        self.assertRegex(feet["Vacancy loss"][0], rf"^Average by month: \$[\d,]+, or {mean(3):.1%} of rental income$")
        self.assertEqual((feet["Vacancy loss"][1], feet["Income, expense and NOI"][1]), (1, 0))
        self.assertRegex(feet["Income, expense and NOI"][0], r"^Average by month: Income \$[\d,]+, Expense \$[\d,]+, NOI \$[\d,]+$")
        page.locator(".chart:has-text('Expense ratio') [data-do=full]").click()
        self.assertIn("Average by month", page.inner_text("dialog.full"))

    def test_the_button_of_a_chart_stays_beside_its_name(self):
        for width in (1300, 1440):
            page = self.draft({"width": width})
            self.go(page, "charts")
            tops = page.evaluate("[...document.querySelectorAll('.chart .head')].map(h=>{ const n=h.querySelector('h2').getBoundingClientRect(), b=h.querySelector('button').getBoundingClientRect(); return b.top<n.bottom&&b.left>=n.right; })")
            self.assertTrue(len(tops) > 4 and all(tops), (width, tops))

    def test_the_line_for_the_rest_is_quieter(self):
        page = self.draft()
        page.evaluate("""()=>{ data.gl.data.accounts["6500-0020"]={name:"HVAC",net:78,txns:Array.from({length:12},(_,i)=>({date:"09/01/2026",ref:"",vendor:"",desc:"Part "+(i+1),net:i+1}))}; render(); }""")
        self.assertEqual(page.evaluate(f"noteOf('{HVAC}').text"), "• Part 12 = $12\n• Part 11 = $11\n• Part 10 = $10\n• Part 9 = $9\n+8 more")
        self.go(page, "t12")
        page.click("[data-do=expand]")
        cell = page.locator(f'[data-note-cell="{HVAC}"]')
        self.assertEqual(cell.locator(".left-out").text_content(), "+8 more")
        cell.locator("button").hover()
        self.assertEqual(page.inner_text("#tip .left-out"), "+8 more")
        cell.locator("button").click()
        self.assertEqual(page.inner_text("#note-shown .left-out"), "+8 more")
        color = "e=>getComputedStyle(e).color"
        self.assertNotEqual(page.eval_on_selector("#note-shown", color), page.eval_on_selector("#note-shown .left-out", color))
        page.click("#note-edit")
        self.assertFalse(page.is_visible("#note-shown"))
        self.assertTrue(page.input_value("#note-text").endswith("\n+8 more"))

    def test_income_in_the_ledger_is_plus(self):
        """The ledger writes a charge to a resident as a credit. Here it is money coming in, and its reversal is minus."""
        page = self.draft()
        page.evaluate("""()=>{ const line=(desc,net)=>({date:"09/01/2026",ref:"",vendor:"",desc,net}), charges=Array.from({length:24},()=>line("Late Fee Charges",-250)), back=[1,2,3,4].map(()=>line("Late Fee Reversed",250));
            const key=data.t12.data.lines.find(l=>l.key.startsWith("5600")&&!l.isTotal).key; window.late=key; data.gl.data.accounts[key]={name:"Late Charge Fees",txns:[...charges,...back],net:-5000}; render(); }""")
        key = page.evaluate("late")
        note = "• 24 x Late Fee Charges = $6,000\n• 4 x Late Fee Reversed = -\xa0$1,000"
        self.assertEqual(page.evaluate("noteOf(late).text"), note)
        self.open_note(page, key)
        self.assertEqual(page.input_value("#note-text"), note)
        self.assertEqual(page.inner_text("#account tfoot td:last-child"), "$5,000.00")
        page.keyboard.press("Escape")
        page.locator(f'[data-note-cell="{key}"] button').hover()
        self.assertEqual(page.inner_text("#tip"), note)

    def test_delinquency_sorts_inside_each_group(self):
        page = self.draft()
        self.go(page, "del")
        units = lambda: page.evaluate("""()=>{ const out={}; let group; for(const r of document.querySelectorAll('#residents tr')){ if(r.className==='grp')out[group=r.cells[0].textContent]=[]; else if(r.className==='acc')out[group].push(r.cells[0].textContent); } return out; }""")
        before = units()
        page.click("th:has-text('Unit') .sort")
        self.assertEqual(units(), {g: sorted(u, key=int) for g, u in before.items()})
        self.assertEqual(page.get_attribute("th:has-text('Unit')", "aria-sort"), "ascending")
        page.click("th:has-text('Unit') .sort")
        self.assertEqual(units(), {g: sorted(u, key=int, reverse=True) for g, u in before.items()})

    def test_delinquency_rows_have_one_height(self):
        for width, height in ((1440, 46), (957, 60), (390, 60)):
            page = self.draft({"width": width})
            self.go(page, "del")
            with self.subTest(width=width):
                self.assertGreaterEqual(page.locator("#residents .rest").first.bounding_box()["width"], 180)  # never squeezed away
                heights = page.evaluate("[...new Set([...document.querySelectorAll('#residents tr:not(.sep)')].map(r=>Math.round(r.getBoundingClientRect().height)))]")
                self.assertEqual(heights, [height])
        page = self.draft({"width": 945})  # a window of 960 with its scroll bar: everything is in sight
        self.go(page, "del")
        self.assertLessEqual(*page.evaluate("(t=>[t.offsetWidth,t.parentElement.clientWidth])(document.querySelector('.residents'))"))
        note = page.locator("#residents .rest", has_text="Hearing on October 12")
        self.assertEqual(note.locator(".two-lines").evaluate("el=>[el.clientHeight<=51,el.clientHeight>20]"), [True, True])  # more than one line of it
        note.scroll_into_view_if_needed()
        note.hover()
        self.assertIn("full balance is due before the hearing.", page.inner_text("#tip"))

    # ---- stand-alone
    def test_standalone_still_takes_dropped_files(self):
        page = self.open_file(built(self.tmp, [self.files["t12"]]), self.tmp)
        self.assertFalse(page.is_visible("#back"))
        self.assertFalse(page.is_visible("#mark-final"))
        self.assertEqual(page.locator("#tabs button").count(), 7)
        self.go(page, "bva")
        self.assertIn("Budget Variance", page.inner_text("#view"))
        self.go(page, "files")
        self.assertIn("3 of 4 reports missing", page.inner_text("#view"))
        extra = [samples.equity(self.tmp / "eq.xlsx", "49th"), samples.capex(self.tmp / "capex.xlsx", "49th"), samples.leasing(self.tmp / "leasing.xlsx")]
        files = [{"name": p.name, "data": base64.b64encode(p.read_bytes()).decode()} for p in (*[self.files[k] for k in ("bv", "cfs", "dq", "gl")], *extra)]
        page.evaluate("""files=>{ const data=new DataTransfer(); for(const f of files)data.items.add(new File([Uint8Array.from(atob(f.data),c=>c.charCodeAt(0))],f.name));
            document.querySelector("#drop").dispatchEvent(new DragEvent("drop",{dataTransfer:data,bubbles:true,cancelable:true})); }""", files)
        page.wait_for_function("document.querySelector('#view').textContent.includes('All 4 reports loaded')", timeout=20000)
        self.assertEqual(page.input_value("#s-equity"), "9600000")
        self.go(page, "summary")
        self.assertIn("$9,600,000", page.inner_text("#view"))
        self.go(page, "cash")
        self.assertIn("Roof Repairs", page.inner_text("#view"))
        self.go(page, "charts")
        self.assertEqual(page.locator("#view .plot svg[role=img]").count(), 8)

    def test_standalone_keeps_settings_and_notes_in_the_browser(self):
        page = self.open_file(built(self.tmp, self.files.values()), self.tmp)
        self.write_note(page, "Mine alone")
        self.status(page, "Saved")
        page.keyboard.press("Escape")
        self.go(page, "files")
        page.fill("#s-units", "270")
        page.click("#s-save")
        page.reload()
        self.wait_until_drawn(page)
        self.assertIn("270 units", self.text(page, "#meta"))
        self.go(page, "t12")
        page.click("[data-do=expand]")
        self.assertIn("Mine alone", page.inner_text(f'[data-note-cell="{HVAC}"]'))
        self.assertEqual(self.calls, [])

    def test_standalone_switches_property_and_month(self):
        other = samples.make_reports(self.tmp / "other", "Sample Gardens")
        august = samples.cash_flow(self.tmp / "in" / "august.xlsx", PROP.name, "2026-08", 0.8)
        page = self.open_file(built(self.tmp, [*self.files.values(), *[p for p in other.values()], august]), self.tmp)
        page.select_option("#pick-property", "Sample Gardens")
        self.assertEqual(self.text(page, "h1"), "Sample Gardens")
        page.select_option("#pick-property", PROP.name)
        page.select_option("#pick-month", "2026-08")
        self.assertIn("August 2026", self.text(page, "#meta"))
        self.go(page, "files")
        self.assertIn("3 of 4 reports missing", page.inner_text("#view"))
        page.click("#remove-month")
        page.click("#remove-month")
        page.wait_for_function("document.querySelector('#meta').textContent.includes('September 2026')")

    def test_standalone_keeps_typed_notes_with_their_property_and_month(self):
        other = samples.make_reports(self.tmp / "other", "Sample Gardens")
        page = self.open_file(built(self.tmp, [*self.files.values(), *other.values()]), self.tmp)
        self.assertEqual(self.text(page, "h1"), PROP.name)
        self.edit_note(page, "Only for 49th St")
        page.select_option("#pick-property", "Sample Gardens")
        self.assertNotIn("Not saved", page.inner_text("#view"))
        self.open_note(page)
        self.assertIn("Compressor", page.input_value("#note-text"))
        page.keyboard.press("Escape")
        page.select_option("#pick-property", PROP.name)
        self.assertIn("Not saved", page.inner_text(f'[data-note-cell="{HVAC}"]'))
        self.open_note(page)
        self.assertEqual(page.input_value("#note-text"), "Only for 49th St")
        page.keyboard.press("Escape")
        self.go(page, "files")
        page.click("[data-do=example]")
        self.go(page, "t12")
        self.assertNotIn("Not saved", page.inner_text("#view"))
        page.select_option("#pick-property", PROP.name)
        self.open_note(page)
        page.click("#note-save")
        self.status(page, "Saved")
        page.select_option("#pick-property", "Sample Gardens")
        self.assertNotIn("Only for 49th St", page.inner_text("#view"))

    def test_standalone_files_of_another_property_do_not_take_over_a_typed_note(self):
        page = self.open_file(built(self.tmp, self.files.values()), self.tmp)
        self.edit_note(page, "Only for 49th St")
        page.keyboard.press("Escape")
        self.go(page, "files")
        other = samples.make_reports(self.tmp / "other", "Sample Gardens")
        with page.expect_file_chooser() as chooser:
            page.click("#drop")
        chooser.value.set_files([str(p) for p in other.values()])
        page.wait_for_function("document.querySelector('h1').textContent==='Sample Gardens'", timeout=20000)
        self.open_note(page)
        self.assertIn("Compressor", page.input_value("#note-text"))
        page.keyboard.press("Escape")
        page.select_option("#pick-property", PROP.name)
        self.open_note(page)
        self.assertEqual(page.input_value("#note-text"), "Only for 49th St")

    def test_standalone_files_that_arrive_while_a_note_is_typed(self):
        """Reading files takes a moment. The panel must not stay open with one property's text when another one appears."""
        page = self.open_file(built(self.tmp, self.files.values()), self.tmp)
        page.evaluate("()=>{ reportStore.put=()=>new Promise(done=>{ window.finish=done; }); }")
        self.go(page, "files")
        other = samples.make_reports(self.tmp / "other", "Sample Gardens")
        with page.expect_file_chooser() as chooser:
            page.click("#drop")
        chooser.value.set_files([str(p) for p in other.values()])
        page.wait_for_function("!!window.finish", timeout=20000)
        self.edit_note(page, "Only for 49th St")
        page.evaluate("finish()")
        page.wait_for_function("document.querySelector('h1').textContent==='Sample Gardens'")
        self.assertFalse(page.is_visible("#account"))
        self.assertNotIn("Not saved", page.inner_text("#view"))
        page.select_option("#pick-property", PROP.name)
        self.open_note(page)
        self.assertEqual(page.input_value("#note-text"), "Only for 49th St")
        page.click("#note-save")
        self.status(page, "Saved")
        kept = json.loads(page.evaluate("localStorage.getItem('roicap-report-settings-v1')"))
        self.assertEqual({name: s.get("notes", {}).get(samples.MONTH, {}) for name, s in kept.items()}, {PROP.name: {HVAC: "Only for 49th St"}, "Sample Gardens": {}})

    def test_standalone_asks_before_removing_a_month_with_a_typed_note(self):
        page = self.open_file(built(self.tmp, self.files.values()), self.tmp)
        self.edit_note(page, "Still typing")
        page.keyboard.press("Escape")
        self.go(page, "files")
        page.click("#remove-month")
        page.click("#remove-month")
        self.assertIn("HVAC Supplies/Repairs", page.inner_text("#question"))
        page.click("#question button:text-is('Stay')")
        self.assertEqual(self.text(page, "h1"), PROP.name)
        page.click("#remove-month")
        page.click("#remove-month")
        page.click("#question button:text-is('Remove')")
        page.wait_for_function("document.querySelector('h1').textContent==='Monthly Report'")
        self.assertFalse(page.evaluate(LEAVING))

    def test_standalone_without_reports_shows_the_example(self):
        html = re.sub(r'(<script id="embedded-data" type="application/json">).*?(</script>)', r"\1null\2", built(self.tmp, [self.files["t12"]]), flags=re.S)
        page = self.open_file(html, self.tmp)
        self.assertIn("made-up example", page.inner_text("body"))
        for tab in [*TABS, "files"]:
            self.go(page, tab)
        self.assertIn("Example Resident", (self.go(page, "del"), page.inner_text("#view"))[1])


if __name__ == "__main__":
    unittest.main()
