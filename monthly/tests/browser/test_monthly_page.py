"""The Monthly page: sign-in, Create report and History, against the real functions and the imitation of GitHub.

Setup and one property's settings are in test_monthly_setup.py. All data is made up.
"""
import datetime
import json
import re
import unittest
import zipfile
from unittest import mock

from monthly import runs
from monthly.properties import load_properties
from monthly.tests.browser import samples
from monthly.tests.browser.base import PROP, Answer
from monthly.tests.browser.site_base import DATA, SiteTest, WithReport
from monthly.tests.test_report_api import PAGE
from monthly.tests.web_base import PASSWORD, ROOT

NAMES = {code: prop.name for code, prop in load_properties().items()}
EVIL = "<img src=x onerror=alert(1)>"
STEPS = ["Sign in", "Run reports in ResMan", "Download", "Check files", "Build report"]
BUSY = "Only one report is made at a time"
STORAGE = "Could not reach storage"
# lets a test put the tab in the background: window.away = true, then visibilitychange
TAB = "Object.defineProperty(document,'hidden',{get:()=>!!window.away}); Object.defineProperty(document,'visibilityState',{get:()=>window.away?'hidden':'visible'});"


def ago(**time) -> str:
    return (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(**time)).strftime("%Y-%m-%dT%H:%M:%SZ")


def long(month: str) -> str:
    return f"{datetime.date.fromisoformat(month + '-01'):%B %Y}"


class PageTest(SiteTest):
    def open(self, address="#create", ready="#view table", clock=False, **options):
        page = self.signed_in(**options)
        if clock:
            page.clock.install()
        page.goto(f"{self.site}/monthly.html{address}")
        page.wait_for_selector(ready)
        return page

    def draft(self, code="TV", month=None, created=None) -> int:
        run = self.fake.add_run(code, month or self.month, created_at=created)
        self.fake.finish(run)
        self.artifact = self.save_draft(run, code, month or self.month)
        return run

    def save_draft(self, run, code, month) -> int:
        meta = {"code": code, "month": month, "run": str(run), "warnings": [], "capex": {}, "built_at": ""}
        return self.fake.attach_draft(run, {"report.html": PAGE, "meta.json": json.dumps(meta).encode(),
                                            **{f"source/{kind}.xlsx": b"made up" for kind in ("t12", "bv", "cfs", "dq")}})

    def finals(self, *entries):
        """Puts these on the list of finals: (code, month, version, current, by, figures)."""
        listed = [{"code": code, "month": month, "version": version, "current": current, "finalAt": "2026-10-18T03:30:00Z",
                   "finalBy": by, "run": "1", "rev": "r", "builtAt": "", "figures": figures}
                  for code, month, version, current, by, figures in entries]
        self.fake.push({"finals/index.json": json.dumps({"finals": listed}).encode()}, DATA)

    def row(self, page, code, table="#month-card"):
        return page.locator(f'{table} tbody tr:has(th:text-is("{NAMES[code]}"))')

    def cells(self, page, code):
        return [re.sub(r"\s+", " ", t).strip() for t in self.row(page, code).locator("th,td").all_inner_texts()]

    def steps(self, page):
        return [item.get_attribute("class") or "" for item in page.locator("#run .steps li").all()]

    def start(self, page, button, runs=1) -> int:
        """Presses a button that starts a report, and gives the id of the run once the page has it."""
        with page.expect_response(lambda r: r.request.method == "POST" and "/api/monthly_runs" in r.url):
            page.click(button)
        page.wait_for_selector("#run .steps")
        self.assertEqual(len(self.fake.runs), runs)
        return max(self.fake.runs)

    def tick(self, page, seconds=10):
        """Lets this time pass on the page's own clock."""
        self.settle(page)
        page.clock.run_for(seconds * 1000)


class SignInTest(PageTest):
    def test_empty_until_signed_in(self):
        source = (ROOT / "monthly.html").read_text(encoding="utf-8")
        self.assertEqual([n for n in NAMES.values() if n in source], [])
        page = self.new_page()
        page.goto(f"{self.site}/monthly.html")
        page.wait_for_selector("#gate-password")
        self.assertEqual(self.text(page, "body"), "SNS Monthly Reports Password required to view Unlock")
        self.assertEqual([n for n in NAMES.values() if n in page.content()], [])
        self.assertEqual([c["path"] for c in self.calls], ["/api/monthly_session"])
        page.keyboard.press("Escape")
        self.assertTrue(page.is_visible("#gate"))

        page.fill("#gate-password", "not the password")
        page.keyboard.press("Enter")
        page.wait_for_selector("#gate-error:has-text('That password is not right')")
        page.fill("#gate-password", PASSWORD)
        page.keyboard.press("Enter")
        page.wait_for_selector("#month-card tbody tr")
        self.assertEqual(page.locator("#gate").count(), 0)
        self.assertEqual(self.text(page, "h1"), "Monthly Reports")
        page.reload()  # the cookie is kept
        page.wait_for_selector("#month-card tbody tr")

    def test_expired_sign_in_repeats_the_request(self):
        page = self.open()
        page.select_option("#property", "SJ")
        page.context.clear_cookies()
        page.click("#create")
        page.wait_for_selector("#gate:has-text('Your sign-in has expired')")
        page.fill("#gate-password", PASSWORD)
        with page.expect_response(lambda r: r.request.method == "POST" and "/api/monthly_runs" in r.url):
            page.click("#gate .btn")
        page.wait_for_selector("#run .steps")
        self.assertEqual(page.input_value("#property"), "SJ")
        self.assertEqual([r["json"]["display_title"].split()[1] for r in self.fake.runs.values()], ["SJ"])

    def test_not_signing_in_again_is_possible(self):
        page = self.open()
        page.context.clear_cookies()
        page.click("#create")
        page.click("#gate-close")
        page.wait_for_selector("#run:has-text('You are not signed in.')")
        self.assertEqual(self.fake.runs, {})
        self.assertTrue(page.is_enabled("#create"))

    def test_the_server_cannot_be_reached(self):
        self.fake_function("GET", "session", Answer(500, {"error": "The Monthly page is not set up yet"}), Answer(200, {"signedIn": True}))
        page = self.new_page()
        page.goto(f"{self.site}/monthly.html")
        page.wait_for_selector("#trouble:has-text('The Monthly page is not set up yet.')")
        self.assertFalse(page.is_visible("#app"))
        page.context.add_cookies([{"name": "monthly_session", "value": "x", "url": self.site}])
        page.click("#trouble .btn")
        page.wait_for_selector("#app", state="visible")

    def test_policy_storage_and_theme(self):
        said = []
        page = self.open()
        page.on("console", lambda m: said.append(m.text))
        page.click("#theme")
        self.assertEqual(page.evaluate("({...localStorage})"), {"monthly-theme": "dark"})
        page.reload()
        page.wait_for_selector("#month-card tbody tr")
        self.assertEqual(page.get_attribute("html", "class"), "dark")
        self.assertEqual(page.get_attribute(".home", "href"), "/")
        self.assertEqual([line for line in said if "Content Security Policy" in line], [])
        self.assertEqual(page.evaluate("fetch('https://example.com/').then(()=>'sent',()=>'refused')"), "refused")
        self.assertEqual(page.evaluate("""new Promise(done=>{ const s=document.createElement('script');
            s.textContent='window.inline=1'; document.head.append(s); done(window.inline||'refused'); })"""), "refused")


class CreateTest(PageTest):
    def test_month_table_has_nine_rows(self):
        first, second = self.draft("TV", created="2026-12-01T15:05:00Z"), self.draft("TV", created=ago(hours=30))
        failed = self.fake.add_run("SJ", self.month, created_at=ago(hours=2))
        self.fake.fail(failed, "Download")
        self.fake.attach_failure(failed, {"step": "Download", "message": f"The T12 did not download {EVIL}", "asked": "T12", "got": None})
        self.finals(("MOC", self.month, "v1", True, "Dana", {}))
        page = self.open()
        rows = page.locator("#month-card tbody tr")
        self.assertEqual([t.strip() for t in rows.locator("th").all_inner_texts()], list(NAMES.values()))
        self.assertEqual(self.text(page, "#month-card h2"), f"{long(self.month)} 1 final, 1 draft, 1 failed, 6 not started")
        self.assertEqual(self.cells(page, "49thStr"), [NAMES["49thStr"], "Tampa", "Not started", "", "Create"])
        self.assertEqual(self.cells(page, "MOC")[2:4], ["Final", "Oct 17, 11:30 PM"])  # New York time
        self.assertIn(f"final=MOC/{self.month}/v1", self.row(page, "MOC").locator("a").get_attribute("href"))
        self.assertIn(f"run={second}", self.row(page, "TV").locator("a").get_attribute("href"))

        # the last run opens the earlier ones, each with Open while it is a draft
        page.click("#earlier-TV")
        older = page.locator("#month-card tr.older")
        self.assertEqual(re.sub(r"\s+", " ", older.inner_text()).strip(), "Earlier run Draft Dec 1, 10:05 AM Open")
        self.assertIn(f"run={first}", older.locator("a").get_attribute("href"))
        self.assertEqual(page.get_attribute("#earlier-TV", "aria-expanded"), "true")
        self.assertEqual(page.evaluate("document.activeElement.id"), "earlier-TV")
        page.keyboard.press("Enter")
        self.assertEqual(older.count(), 0)
        # and why the last one failed; what the run says is text, never HTML
        page.click("#earlier-SJ")
        page.wait_for_selector(".why:has-text('The T12 did not download')")
        self.assertIn(EVIL, self.text(page, ".why"))
        self.assertEqual(page.locator("#view img").count(), 0)

    def test_another_month(self):
        other = runs.month_choices(runs.today())[2]
        self.draft("ROP", month=other)
        page = self.open()
        self.assertEqual(page.input_value("#month"), self.month)
        self.assertEqual(page.locator("#month option").count(), 25)
        self.assertEqual(self.text(page, "#month-card h2 span"), "Nothing created yet")
        page.select_option("#month", other)
        page.wait_for_selector("#month-card :text('1 draft, 8 not started')")
        self.assertEqual(self.cells(page, "ROP")[2], "Draft")

    def test_create_follows_steps_and_opens(self):
        page = self.open(clock=True)
        page.select_option("#property", "ORT")
        run = self.start(page, "#create")
        self.assertEqual(page.locator("#run .steps li").evaluate_all("l=>l.map(x=>x.firstChild.textContent)"), STEPS)
        self.assertEqual(self.steps(page), [""] * 5)
        self.assertIn(f"{NAMES['ORT']}, {long(self.month)}.", self.text(page, "#run"))
        self.assertIn("This takes about 3 minutes, and you can leave this page.", self.text(page, "#run"))
        self.assertEqual((self.text(page, "#create"), page.is_enabled("#create")), ("Creating…", False))
        self.assertEqual(self.cells(page, "ORT")[2:], ["Running", "Now", ""])
        self.assertEqual(page.locator("#month-card button:enabled").count(), 0)

        self.fake.step(run, "Download")
        self.tick(page)
        page.wait_for_selector("#run .steps .now:has-text('Download')")
        self.assertEqual(self.steps(page), ["done", "done", "now", "", ""])
        self.assertIn("Step 3 of 5, Download.", page.text_content("#live"))
        self.fake.finish(run)
        self.save_draft(run, "ORT", self.month)
        self.tick(page)
        page.wait_for_selector("#open-run")
        self.assertIn("The report is ready.", self.text(page, "#run"))
        self.assertEqual(self.steps(page), ["done"] * 5)
        page.wait_for_selector("#open-ORT")
        self.assertTrue(page.is_enabled("#create"))
        looks = len(self.asked("runs"))
        self.tick(page, 60)
        self.assertEqual(len(self.asked("runs")), looks)  # nothing left to look at
        page.click("#open-run")
        page.wait_for_url(f"**/api/monthly_report?run={run}")

    def test_leaving_and_returning_shows_the_run(self):
        page = self.open()
        run = self.start(page, "#start-EAST")
        self.fake.step(run, "Check files")
        page.click("[data-to=history]")
        page.wait_for_selector("#finals")
        page.click("[data-to=create]")
        page.wait_for_selector("#run .now:has-text('Check files')")
        self.fake.step(run, "Build report")
        page.reload()
        page.wait_for_selector("#run .now:has-text('Build report')")
        self.assertIn(NAMES["EAST"], self.text(page, "#run strong"))

    def test_failed_run_shows_asked_and_got(self):
        page = self.open(clock=True)
        run = self.start(page, "#start-SJ")
        self.fake.fail(run, "Check files")
        self.fake.attach_failure(run, {"step": "Check files", "message": "The Budget Variance is for another month",
                                       "asked": f"{long(self.month)} {EVIL}", "got": "January 2020"})
        self.tick(page)
        page.wait_for_selector("#run-again")
        shown = self.text(page, "#run")
        self.assertIn("The Budget Variance is for another month.", shown)
        self.assertIn(f"Asked for {long(self.month)} {EVIL} Got January 2020", shown)
        self.assertEqual(page.locator("#view img").count(), 0)
        self.assertEqual(self.steps(page), ["done", "done", "done", "fail", ""])
        self.assertEqual(self.cells(page, "SJ")[2], "Failed")
        self.start(page, "#run-again", runs=2)
        self.assertEqual(self.text(page, "#create"), "Creating…")
        self.assertEqual(self.steps(page), [""] * 5)

    def test_busy_for_another_persons_report(self):
        other = runs.month_choices(runs.today())[3]
        run = self.fake.add_run("AP", other)
        self.fake.step(run, "Run reports in ResMan")
        page = self.open(clock=True)
        page.wait_for_selector("#run .now")
        shown = self.text(page, "#run")
        for part in (f"{NAMES['AP']}, {long(other)}.", "about 3 minutes", BUSY):
            self.assertIn(part, shown)
        self.assertEqual((self.text(page, "#create"), page.is_enabled("#create")), ("Create report", False))
        self.assertEqual(page.locator("#month-card button").count(), 9)
        self.assertEqual(page.locator("#month-card button:enabled").count(), 0)
        self.fake.finish(run)
        self.tick(page)
        page.wait_for_selector("#open-run")
        page.wait_for_selector("#create:enabled")
        self.assertEqual(page.locator("#month-card button:enabled").count(), 9)

    def test_someone_else_was_first(self):
        """Nobody was making a report when the page was opened, and somebody is when Create is pressed."""
        page = self.open(clock=True)
        theirs = self.fake.add_run("MOC", self.month)
        self.fake.step(theirs, "Sign in")
        page.click("#create")
        page.wait_for_selector("#run .said")
        self.assertRegex(self.text(page, "#run .said"), rf"^A report is being made right now: {NAMES['MOC']}, {long(self.month)}\. Try again in about \d minutes?\.$")
        page.wait_for_selector("#run .now:has-text('Sign in')")
        self.assertIn(NAMES["MOC"], self.text(page, "#run strong"))
        self.assertFalse(page.is_enabled("#create"))
        self.assertEqual(list(self.fake.runs), [theirs])
        self.fake.finish(theirs)
        self.tick(page)
        page.wait_for_selector("#create:enabled")
        self.assertEqual(page.locator("#run .said").count(), 0)

    def test_busy_is_noticed_when_the_month_is_changed(self):
        page = self.open(clock=True)
        run = self.fake.add_run("AP", self.month)
        self.fake.step(run, "Sign in")
        page.select_option("#month", runs.month_choices(runs.today())[2])
        page.wait_for_selector("#run .now:has-text('Sign in')")
        self.fake.finish(run)
        self.tick(page)
        page.wait_for_selector("#create:enabled")

    def test_my_result_stays_while_the_next_report_is_made(self):
        page = self.open(clock=True)
        mine = self.start(page, "#start-TV")
        self.fake.finish(mine)
        theirs = self.fake.add_run("ROP", self.month)
        self.fake.step(theirs, "Sign in")
        self.tick(page)
        page.wait_for_selector("#open-run")
        page.wait_for_selector(f"#run :text('{NAMES['ROP']}, {long(self.month)}')")
        self.assertFalse(page.is_enabled("#create"))
        self.fake.finish(theirs)
        self.tick(page)
        page.wait_for_selector("#create:enabled")
        self.assertIn(NAMES["TV"], self.text(page, "#run strong"))

    def test_a_run_that_shows_up_late(self):
        self.patch(mock.patch.object(runs, "WAIT", 0))
        self.fake.run_delay = 1.5
        page = self.open(clock=True)
        run = self.start(page, "#start-MUSO")
        self.assertEqual(self.steps(page), [""] * 5)
        self.fake.step(run, "Sign in")
        self.fake.runs[run]["visible_from"] = 0
        self.tick(page)
        page.wait_for_selector("#run .now:has-text('Sign in')")

    def test_a_run_that_never_shows_up(self):
        self.patch(mock.patch.object(runs, "WAIT", 0))
        self.fake.run_delay = 3600
        page = self.open(clock=True)
        self.start(page, "#start-MUSO")
        for look in range(1, 6):
            self.tick(page)
            self.assertFalse(page.is_enabled("#create"), look)
        self.tick(page, 11)
        page.wait_for_selector("#run :text('This report did not show up here. Check the table below before you create it again.')")
        self.assertTrue(page.is_enabled("#create"))
        self.fake.run_delay = 0
        self.start(page, "#run-again", runs=2)
        self.assertEqual(self.text(page, "#create"), "Creating…")

    def test_an_old_run_is_never_taken_for_the_one_just_started(self):
        """Create is pressed while the month is still loading, so the page does not know which runs there were."""
        self.patch(mock.patch.object(runs, "WAIT", 0))
        self.fake.run_delay = 3600
        other = runs.month_choices(runs.today())[2]
        old = self.draft("49thStr", month=other, created=ago(days=3))
        page = self.open(clock=True)
        self.fake.delay = 0.15
        page.select_option("#month", other)
        self.assertEqual(self.text(page, "#month-card .empty"), "Loading")
        self.start(page, "#create", runs=2)
        self.fake.delay = 0
        for _ in range(7):
            self.tick(page)
            self.settle(page)
            self.assertEqual(page.locator("#open-run").count(), 0)
        page.wait_for_selector("#run :text('This report did not show up here. Check the table below before you create it again.')")
        self.assertTrue(page.is_enabled("#run-again"))
        self.assertIn(f"run={old}", page.get_attribute("#open-49thStr", "href"))  # the old one stays what it is, in the table

    def test_looks_only_while_the_tab_is_in_front(self):
        run = self.fake.add_run("AP", self.month)
        self.fake.step(run, "Sign in")
        page = self.open(clock=True, init=TAB)
        page.wait_for_selector("#run .now")
        self.tick(page)
        self.settle(page)
        page.evaluate("window.away=true; document.dispatchEvent(new Event('visibilitychange'))")
        looks = len(self.asked("runs"))
        self.tick(page, 60)
        self.settle(page)
        self.assertEqual(len(self.asked("runs")), looks)
        self.fake.step(run, "Build report")
        page.evaluate("window.away=false; document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_selector("#run .now:has-text('Build report')")  # at once, without a tick
        self.fake.finish(run)
        self.tick(page)
        page.wait_for_selector("#open-run")

    def test_expired_draft(self):
        self.draft("TV")
        page = self.open()
        self.fake.expire(self.artifact)
        page.click("#get-TV")
        page.wait_for_selector("#message:has-text('This draft has expired. Run it again.')")
        self.assertTrue(page.is_enabled("#get-TV"))
        page.click("#open-TV")
        page.wait_for_selector("text=This draft has expired. Run it again.")
        page.click("text=Back to Monthly Reports")
        page.wait_for_selector("#month-card tbody tr")

    def test_download_is_the_zip(self):
        self.draft("TV")
        page = self.open()
        with page.expect_download() as got:
            page.click("#get-TV")
        self.assertEqual(got.value.suggested_filename, f"{NAMES['TV']} - {self.month}.zip")
        self.assertEqual(len(zipfile.ZipFile(got.value.path()).namelist()), 5)
        self.assertTrue(page.locator("#message").is_hidden())

    def test_storage_down_shows_message(self):
        self.fake.fail_next(40, 500)
        page = self.open(ready="#try-again")
        self.assertIn(STORAGE, self.text(page, "#month-card"))
        self.assertFalse(page.is_enabled("#create"))
        self.fake._failures.clear()
        page.click("#try-again")
        page.wait_for_selector("#month-card tbody tr")
        # a start that fails says so, and nothing is shown as being made
        self.fake.fail_next(40, 500)
        page.click("#create")
        page.wait_for_selector("#run .said")
        self.assertIn(STORAGE, self.text(page, "#run"))
        self.assertEqual(page.locator("#run .steps").count(), 0)
        self.assertTrue(page.is_enabled("#create"))
        self.assertEqual(self.fake.runs, {})

    def test_storage_down_while_following(self):
        run = self.fake.add_run("AP", self.month)
        self.fake.step(run, "Sign in")
        page = self.open(clock=True)
        page.wait_for_selector("#run .now")
        self.fake.fail_next(40, 500)
        self.tick(page)
        page.wait_for_selector("#run .error")
        self.assertEqual(self.steps(page)[0], "now")
        self.fake._failures.clear()
        self.fake.step(run, "Download")
        self.tick(page)
        page.wait_for_selector("#run .now:has-text('Download')")
        self.assertEqual(page.locator("#run .error").count(), 0)

    def test_the_lists_open_in_the_look_of_the_other_pages(self):
        page = self.open()
        box = "s=>{ const c=getComputedStyle(s), p=getComputedStyle(s,'::picker(select)'); return {open:s.matches(':open'),field:[c.borderRadius,c.borderTopWidth,c.fontSize,c.fontWeight,c.color],list:[p.borderRadius,p.padding,p.scrollbarWidth,p.scrollbarColor,p.maxHeight.split('px')[0]]}; }"
        seen = page.eval_on_selector("#month", box)
        self.assertEqual(seen["field"], ["12px", "2px", "13px", "500", "rgb(51, 65, 85)"])
        self.assertFalse(page.is_visible("#month option >> nth=3"))
        page.click("#month")
        self.assertTrue(page.eval_on_selector("#month", box)["open"])
        option = page.locator("#month option").nth(3)
        self.assertTrue(option.is_visible())
        self.assertEqual(option.evaluate("o=>[getComputedStyle(o).padding,getComputedStyle(o).borderRadius,getComputedStyle(o).fontSize]"), ["7px 10px", "8px", "13px"])
        # 25 months do not fit: the list scrolls by itself, with the thin scroll bar
        self.assertEqual(page.eval_on_selector("#month", box)["list"][:4], ["12px", "8px", "thin", "rgb(203, 213, 225) rgba(0, 0, 0, 0)"])
        self.assertLess(option.evaluate("o=>o.getBoundingClientRect().height"), 40)
        chosen = option.get_attribute("value")
        option.click()
        page.wait_for_selector(f"#month-card h2:has-text('{long(chosen)}')")
        self.assertEqual((page.input_value("#month"), page.eval_on_selector("#month", box)["open"]), (chosen, False))

    def test_a_long_name_ends_before_the_arrow(self):
        page = self.open("#history", "#f-property", width=390)
        page.select_option("#f-property", "EAST")
        shown, arrow, field = page.evaluate("""[...document.querySelectorAll('#f-property selectedcontent, .sel:has(#f-property) svg, #f-property')].sort((a,b)=>['SELECTEDCONTENT','svg','SELECT'].indexOf(a.tagName)-['SELECTEDCONTENT','svg','SELECT'].indexOf(b.tagName))
            .map(e=>({text:e.textContent,left:e.getBoundingClientRect().left,right:e.getBoundingClientRect().right,cut:e.scrollWidth>e.clientWidth}))""")
        self.assertEqual((shown["text"], shown["cut"]), (NAMES["EAST"], True))
        self.assertLessEqual(shown["right"], arrow["left"])
        self.assertLess(arrow["right"], field["right"])

    def test_the_lists_open_downward_unless_there_is_no_room(self):
        where = "s=>s.querySelector('option').getBoundingClientRect().top>s.getBoundingClientRect().bottom"
        for height, below in ((760, True), (420, False)):
            page = self.open(height=height, width=1100)
            page.click("#month")
            self.assertEqual(page.eval_on_selector("#month", where), below, height)

    def test_buttons_have_our_own_hover_label(self):
        self.draft("TV")
        page = self.open()
        self.assertEqual(page.locator("[title]").count(), 0)
        page.locator("#month-card [data-do=download]").hover()
        page.wait_for_selector("#hint:has-text('Download')")
        page.hover("#theme")
        page.wait_for_selector("#hint:has-text('Light or dark')")
        page.hover("h1")
        self.assertFalse(page.is_visible("#hint"))

    def test_the_lists_work_with_the_keyboard(self):
        page = self.open()
        page.focus("#property")
        page.keyboard.press("Enter")
        self.assertTrue(page.eval_on_selector("#property", "s=>s.matches(':open')"))
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Escape")
        self.assertEqual((page.input_value("#property"), page.eval_on_selector("#property", "s=>s.matches(':open')")), ("49thStr", False))
        page.keyboard.press("Enter")
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Enter")
        self.assertEqual((page.input_value("#property"), page.evaluate("document.activeElement.id")), ("TV", "property"))



FIGURES = {"noi": 120500, "net_income": -3200, "occupancy": 0.913, "delinquency": 8000}


class HistoryTest(PageTest):
    def setUp(self):
        super().setUp()
        self.finals(("TV", "2026-11", "v2", True, EVIL, FIGURES), ("TV", "2026-11", "v1", False, "Tali", {**FIGURES, "noi": 99000}),
                    ("SJ", "2026-11", "v1", True, "Dana", {}), ("TV", "2026-10", "v1", True, "Dana", FIGURES), ("TV", "2025-11", "v1", True, "Dana", FIGURES))

    def shown(self, page):
        return [tuple(re.sub(r"\s+", " ", t).strip() for t in row.locator("th,td").all_inner_texts()) for row in page.locator("#finals tbody tr").all()]

    def test_the_list(self):
        page = self.open("#history", "#finals table")
        self.assertEqual(self.text(page, "h1"), "Report History")
        self.assertEqual(self.text(page, "#finals h2"), "Final reports 4")
        rows = self.shown(page)
        self.assertEqual(rows[0], (NAMES["TV"], "Orlando", "November 2026", "$120,500", "- $3,200", "91.3%", "$8,000", f"Oct 17, {EVIL} 2 versions", "Open"))
        self.assertEqual([(r[0], r[2]) for r in rows[1:]], [(NAMES["SJ"], "November 2026"), (NAMES["TV"], "October 2026"), (NAMES["TV"], "November 2025")])
        self.assertEqual(rows[1][3:7], ("—",) * 4)
        self.assertEqual(page.locator("#view img").count(), 0)
        page.click("text=2 versions")
        self.assertEqual(self.shown(page)[1], ("Version 1", "", "November 2026", "$99,000", "- $3,200", "91.3%", "$8,000", "Oct 17, Tali", "Open"))
        self.assertIn("final=TV/2026-11/v1", page.locator("#finals tr.older a").get_attribute("href"))
        self.assertEqual(page.evaluate("document.activeElement.textContent"), "2 versions")

    def test_history_filters_are_in_the_address(self):
        page = self.open("#history", "#finals table")
        self.assertEqual(page.locator("#clear").count(), 0)
        page.select_option("#f-region", "Orlando")
        page.select_option("#f-month", "11")
        self.assertEqual(page.evaluate("location.hash"), "#history?region=Orlando&month=11")
        self.assertEqual([(r[0], r[2]) for r in self.shown(page)], [(NAMES["TV"], "November 2026"), (NAMES["TV"], "November 2025")])
        page.reload()
        page.wait_for_selector("#finals table")
        self.assertEqual((page.input_value("#f-region"), page.input_value("#f-month"), len(self.shown(page))), ("Orlando", "11", 2))
        page.select_option("#f-year", "2026")
        page.select_option("#f-property", "SJ")
        self.assertEqual(self.text(page, "#finals .empty"), "No final reports match these filters.")
        self.assertEqual(self.text(page, "#finals h2"), "Final reports 0")
        page.click("#clear")
        self.assertEqual((page.evaluate("location.hash"), len(self.shown(page))), ("#history", 4))

    def test_what_makes_no_sense_in_the_address_is_left_out(self):
        page = self.open(f"#history?region=Nowhere&property={EVIL}&month=13&year=2025", "#finals table")
        self.assertEqual((page.evaluate("location.hash"), len(self.shown(page))), ("#history?year=2025", 1))

    def test_storage_down_and_no_finals_yet(self):
        self.fake.fail_next(40, 500)
        page = self.open("#history", "#try-again")
        self.assertIn(STORAGE, self.text(page, "#finals"))
        self.fake._failures.clear()
        self.fake.push({"finals/index.json": None}, DATA)
        page.click("#try-again")
        page.wait_for_selector("text=No final reports yet.")

    def test_a_broken_download_shows_the_sentence(self):
        page = self.open("#history", "#finals table")
        page.click("#get-SJ-2026-11-v1")
        page.wait_for_selector("#message.bad:has-text('There is no such final report')")


class FromStartToEndTest(WithReport):
    def test_from_sign_in_to_a_final_in_history(self):
        self.draft_on_github()  # the setup files
        self.fake.runs.clear()
        page = self.new_page()
        page.clock.install()
        page.goto(f"{self.site}/monthly.html")
        page.fill("#gate-password", PASSWORD)
        page.click("#gate .btn")
        page.wait_for_selector("#month-card tbody tr")
        page.select_option("#month", samples.MONTH)
        page.wait_for_selector(f"#month-card h2:has-text('{long(samples.MONTH)}')")
        with page.expect_response(lambda r: r.request.method == "POST" and "/api/monthly_runs" in r.url):
            page.click(f"#start-{PROP.code}")
        self.draft_on_github(next(iter(self.fake.runs)))
        page.clock.run_for(10000)
        page.click("#open-run", timeout=20000)
        page.wait_for_selector("#mark-final")
        page.click("#mark-final")
        page.fill("#final-name", "Dana")
        page.click("#final-save")
        page.wait_for_selector("#meta .chip.good", timeout=20000)
        page.click("#back")
        page.wait_for_selector("#finals tbody tr")
        self.assertIn("#history", page.url)
        row = self.text(page, "#finals tbody tr")
        for part in (PROP.name, "Tampa", long(samples.MONTH), "$1,000", "$500", "90.0%", "$40", "Dana"):
            self.assertIn(part, row)
        page.click("[data-to=create]")
        page.wait_for_selector("#month-card tbody tr")
        page.select_option("#month", samples.MONTH)
        page.wait_for_selector("#month-card :text('1 final, 8 not started')")
        page.click("#finals a" if page.locator("#finals").count() else f"#open-{PROP.code}")
        page.wait_for_selector("#meta .chip.good:has-text('Final v1, by Dana')")


class LayoutTest(PageTest):
    def test_no_sideways_scroll(self):
        self.finals(("EAST", "2026-11", "v2", True, "Dana " * 11, FIGURES), ("EAST", "2026-11", "v1", False, "Dana", FIGURES))
        self.draft("TV", created=ago(hours=30))
        run = self.fake.add_run("EAST", self.month)
        self.fake.step(run, "Sign in")
        for width in (1440, 390):
            page = self.signed_in(width=width)
            for dark in (False, True):
                for address, ready in (("#create", "#run .now"), ("#history", "#finals table"), ("#setup", "#setup table"), ("#setup/EAST", "#s-equity")):
                    with self.subTest(width=width, dark=dark, address=address):
                        page.goto(f"{self.site}/{'?' + str(width)}")  # a fresh page each time
                        page.goto(f"{self.site}/monthly.html{address}")
                        page.evaluate("d=>document.documentElement.classList.toggle('dark',d)", dark)
                        page.wait_for_selector(ready)
                        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width)
                        page.evaluate("scrollTo(500,0)")
                        self.assertEqual(page.evaluate("scrollX"), 0)

    def test_keyboard(self):
        self.draft("TV")
        page = self.open()
        page.focus("[data-to=history]")
        page.keyboard.press("Enter")
        page.wait_for_selector("#finals h2")
        self.assertEqual(page.evaluate("document.activeElement.dataset.to"), "history")
        page.keyboard.press("Tab")
        page.keyboard.press("Tab")
        self.assertEqual(page.evaluate("document.activeElement.className"), "home")
        self.assertNotEqual(page.evaluate("getComputedStyle(document.activeElement).outlineStyle"), "none")
        unnamed = page.evaluate("[...document.querySelectorAll('button,a,select,input')].filter(e=>!(e.textContent.trim()||e.getAttribute('aria-label')||e.title||e.labels?.length)).length")
        self.assertEqual(unnamed, 0)


if __name__ == "__main__":
    unittest.main()
