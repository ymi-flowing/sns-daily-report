"""Opening reports, downloading files and saving notes, over real HTTP against the imitation of GitHub.

All data is made up.
"""
import gzip
import io
import json
import os
import random
import re
import threading
import time
import unittest
import urllib.parse
import zipfile
from pathlib import Path
from unittest import mock

from monthly import reports, runs
from monthly.state import state_rev
from monthly.tests.fake_github import FakeGitHub
from monthly.tests.web_base import HEADER, WebTest, cookie_at, load_function

DATA = "monthly-data"
CODE, NAME = "49thStr", "49th St Apartments"
KINDS = {"t12": "T12", "bv": "Budget Variance", "cfs": "Cash Flow Statement", "dq": "Delinquency", "gl": "General Ledger"}
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
EXPIRED = "This draft has expired. Run it again."
TOO_LARGE = "Too large to send together. Download the files one by one."
NO_FINAL = "There is no such final report"
CAPEX_WARNING = "CapEx by month could not be updated"
STATE_RE = re.compile(rb'<script id="report-state" type="application/json">(.*?)</script>', re.S)
PAGE = b'<!doctype html><title>r</title><script id="report-state" type="application/json">null</script><p>end</p>'
AT = "2026-05-01T00:00:00Z"


def sources(mark="1", ledger=True):
    """Made-up bytes standing for the ResMan files; every byte value, so that any change shows."""
    return {kind: f"{kind} {mark} ".encode() + bytes(range(256)) for kind in KINDS if ledger or kind != "gl"}


def state_of(page: bytes) -> dict:
    return json.loads(STATE_RE.search(page).group(1))


def setup_file(rows, sheet="Summary"):
    return {"at": AT, "file": "made-up.xlsx",
            "workbook": {"file": "made-up.xlsx", "sheets": [{"name": sheet, "hidden": False, "rows": rows}]}}


EQ = setup_file([["Name", "Equity", "Units"], ["49th", 9100000, 286], ["The Vista", 7300000, 144]], "Sheet1")
CAPEX = setup_file([[None, "49th", "TV"], ["1750-0030 Appliances", 1200, 3400], ["Total Capex", 1200, 3400]])


class ReportTest(WebTest):
    def setUp(self):
        super().setUp()
        self.fake = FakeGitHub()
        self.addCleanup(self.fake.close)
        self.patch(mock.patch.dict(os.environ, {"GITHUB_TOKEN": self.fake.token, "GITHUB_API_URL": self.fake.url}))
        self.fake.push({"README.md": b"data\n"}, DATA)
        self.port = self.serve(load_function("monthly_report"))
        self.notes_port = self.serve(load_function("monthly_notes"))
        self.cookie = {"Cookie": cookie_at(time.time())}
        months = runs.month_choices(runs.today())
        self.month, self.earlier = months[1], months[2:7]
        self.year = int(self.month[:4])

    # ---- the made-up data
    def put(self, files: dict):
        self.fake.push({path: data if isinstance(data, bytes) or data is None else json.dumps(data).encode()
                        for path, data in files.items()}, DATA)

    def stored(self, path):
        data = self.fake.files(DATA).get(path)
        return None if data is None else json.loads(data)

    def setups(self):
        self.put({"setup/eq-unit.json": EQ, f"setup/capex-budget-{self.year}.json": CAPEX})

    def draft(self, month=None, code=CODE, page=PAGE, files=None, capex=None, warnings=(), attach=True):
        month = month or self.month
        run = self.fake.add_run(code, month)
        self.fake.finish(run)
        if attach:
            meta = {"code": code, "month": month, "run": str(run), "warnings": list(warnings),
                    "capex": {"1750-0030": run % 1000} if capex is None else capex}
            saved = {"report.html": page, "meta.json": json.dumps(meta).encode()}
            saved.update({f"source/{kind}.xlsx": data for kind, data in (sources() if files is None else files).items()})
            self.fake.attach_draft(run, saved)
        return run

    def final(self, version="v2", page=PAGE, files=None, code=CODE):
        folder = f"finals/{self.month}/{code}/{version}"
        saved = {f"{folder}/report.html": page, f"{folder}/meta.json": b"{}"}
        saved.update({f"{folder}/source/{kind}.xlsx": data for kind, data in (sources() if files is None else files).items()})
        self.put(saved)
        return f"{code}/{self.month}/{version}"

    # ---- calls
    def get(self, query, **headers):
        return self.call(self.port, "GET", f"/api/monthly_report?{query}", headers={**self.cookie, **headers})

    def opened(self, run) -> dict:
        status, _, body = self.get(f"run={run}")
        self.assertEqual(status, 200, body)
        return state_of(body)

    def download(self, query, what):
        status, headers, body = self.get(f"{query}&file={what}&download=1")
        self.assertEqual(status, 200, body)
        kind, _, rest = headers["Content-Disposition"].partition("; ")
        self.assertEqual(kind, "attachment")
        found = re.fullmatch(r'filename="([^"]+)"; filename\*=UTF-8\'\'(\S+)', rest)
        self.assertEqual(urllib.parse.unquote(found[2]), found[1])
        return found[1], headers["Content-Type"], body

    def note(self, key="6500-0150", text="A note", was="", rev="-", month=None, code=CODE):
        body = {"code": code, "month": month or self.month, "key": key, "text": text, "was": was, "rev": rev}
        status, _, answer = self.call(self.notes_port, "POST", "/api/monthly_notes", body, {**self.cookie, **HEADER})
        return status, answer

    def head(self):
        return self.fake.head(DATA)


class Opening(ReportTest):
    def test_the_state_is_put_into_the_page_that_was_built(self):
        self.setups()
        self.put({f"settings/{CODE}.json": {"settings": {"combineRent": False}, "capexHistory": {}}})
        run = self.draft(capex={"1750-0030": 12.5}, warnings=["From the run"])
        status, headers, body = self.get(f"run={run}")
        self.assertEqual((status, headers["Content-Type"]), (200, "text/html; charset=utf-8"))
        self.assertEqual(STATE_RE.sub(b"", body), STATE_RE.sub(b"", PAGE))
        state = state_of(body)
        self.assertEqual(state["property"], {"code": CODE, "name": NAME, "region": "Tampa", "eqName": "49th", "capexColumn": "49th"})
        self.assertEqual((state["mode"], state["month"], state["run"], state["version"], state["finalBy"], state["finalAt"]),
                         ("draft", self.month, str(run), None, None, None))
        self.assertEqual((state["warnings"], state["notes"], state["settings"]), (["From the run"], {}, {"combineRent": False}))
        self.assertEqual(state["capexHistory"], {self.month: {"1750-0030": 12.5}})
        self.assertEqual(state["capex"]["year"], self.year)
        self.assertEqual((state["eq"]["at"], state["capex"]["at"]), (AT, AT))
        self.assertEqual(state["rev"], state_rev(state))
        self.assertEqual((state["builtAt"], state["capexIncomplete"]), ("", False))
        self.assertNotIn(b"7300000", body)  # The Vista's equity
        self.assertNotIn(b"3400", body)     # and its budget

    def test_without_setup_files_or_the_data_of_the_year_they_are_null(self):
        self.put({f"setup/capex-budget-{self.year - 1}.json": CAPEX})
        state = self.opened(self.draft())
        self.assertEqual((state["eq"], state["capex"], state["settings"]), (None, None, {}))

    def test_notes_saved_after_the_draft_was_built_are_shown_and_a_new_run_keeps_them(self):
        first = self.draft()
        self.assertEqual(self.opened(first)["notes"], {})
        self.assertEqual(self.note(text="Saved later")[0], 200)
        self.assertEqual(self.opened(first)["notes"], {"6500-0150": "Saved later"})
        self.assertEqual(self.opened(self.draft())["notes"], {"6500-0150": "Saved later"})

    def test_an_expired_draft_is_410(self):
        run = self.draft(attach=False)
        status, _, body = self.get(f"run={run}")
        self.assertEqual((status, body), (410, {"error": EXPIRED}))
        status, headers, body = self.get(f"run={run}", Accept="text/html")
        self.assertEqual((status, headers["Content-Type"]), (410, "text/html; charset=utf-8"))
        self.assertIn(EXPIRED.encode(), body)

    def test_signed_out_is_401(self):
        status, _, _ = self.call(self.port, "GET", f"/api/monthly_report?run={self.draft()}")
        self.assertEqual(status, 401)

    def test_wrong_or_missing_parameters_are_400(self):
        run = self.draft()
        final = self.final()
        for query in ("", f"run={run}&final={final}", "run=", "run=abc", f"run={run}&file=t12",
                      f"run={run}&file=meta&download=1", f"run={run}&file=../x&download=1",
                      f"run={run}&download=yes", f"run={run}&file=&download=1"):
            with self.subTest(query=query):
                status, _, body = self.get(query)
                self.assertEqual(status, 400, body)
                self.assertTrue(body["error"])

    def test_the_page_may_load_only_what_it_needs(self):
        code = (Path(__file__).resolve().parents[1] / "report-export.js").read_text(encoding="utf-8")
        allowed = [reports.CDN + name for name in reports.LIBRARIES]  # today's, and those of older finals
        cdn = re.search(r'const CDN="([^"]+)"', code)[1]
        libraries = [cdn + src for src in re.findall(r'src:"([^"]+)"', code)]
        self.assertEqual(len(libraries), 3)
        self.assertLessEqual(set(libraries), set(allowed))
        for query in (f"run={self.draft()}", f"final={self.final()}"):
            policy = self.get(query)[1]["Content-Security-Policy"]
            self.assertEqual(dict(part.strip().split(" ", 1) for part in policy.split(";")), {
                "default-src": "'none'", "script-src": " ".join(["'unsafe-inline'", *allowed]),
                "style-src": "'unsafe-inline'", "img-src": "data: blob:", "connect-src": "'self'",
                "frame-ancestors": "'none'", "base-uri": "'none'", "form-action": "'self'"})


class StrayAnswers(ReportTest):
    """GitHub can answer 404 for a file that is there. That must never pass for a report without it."""

    def lose(self, part):
        self.fake.on_next("GET", part, lambda: self.fake.fail_next(1, 404))

    def test_a_data_file_that_does_not_come_is_503_right_after_the_commit_too(self):
        self.setups()
        self.put({f"notes/{CODE}/{self.month}.json": {"6500-0150": "Kept"},
                  f"settings/{CODE}.json": {"settings": {"combineRent": False}}})
        run = self.draft()
        for part in ("/contents/notes/", "/contents/settings/", "/contents/setup/eq-unit.json",
                     "/contents/setup/capex-budget", "/git/trees/", "/git/ref/"):
            with self.subTest(part=part):
                self.lose(part)
                status, _, body = self.get(f"run={run}")
                self.assertEqual(status, 503, body if status != 200 else state_of(body))
        state = self.opened(run)
        self.assertEqual((state["notes"], state["settings"]), ({"6500-0150": "Kept"}, {"combineRent": False}))
        self.assertTrue(state["eq"] and state["capex"])

    def test_a_download_is_never_without_the_notes(self):
        self.put({f"notes/{CODE}/{self.month}.json": {"6500-0150": "Kept"}})
        run = self.draft()
        self.lose("/contents/notes/")
        self.assertEqual(self.get(f"run={run}&file=report&download=1")[0], 503)

    def test_a_final_is_never_missing_or_cut_short(self):
        final = self.final()
        for part, query in (("report.html", f"final={final}"), ("report.html", f"final={final}&file=zip&download=1"),
                            ("source/t12.xlsx", f"final={final}&file=zip&download=1"),
                            ("source/t12.xlsx", f"final={final}&file=t12&download=1"),
                            ("source/gl.xlsx", f"final={final}&file=zip&download=1")):
            with self.subTest(part=part, query=query):
                self.lose(part)
                self.assertEqual(self.get(query)[0], 503)

    def test_a_zip_is_made_without_the_ledger_only(self):
        for kind in ("t12", "bv", "cfs", "dq"):
            files = sources()
            del files[kind]
            final = self.final(f"v{len(files)}{list(KINDS).index(kind)}", files=files)
            status, _, _ = self.get(f"final={final}&file=zip&download=1")
            self.assertEqual(status, 503, kind)


class CapexByMonth(ReportTest):
    def history(self):
        kept = self.stored(f"settings/{CODE}.json") or {}
        return {month: (entry["run"], entry["amounts"]) for month, entry in kept.get("capexHistory", {}).items()}

    def test_every_finished_run_of_the_property_is_recorded_newest_per_month(self):
        self.draft(self.earlier[0], capex={"a": 1})
        second = self.draft(self.earlier[0], capex={"a": 2})
        third = self.draft(self.earlier[1], capex={"a": 3})
        self.draft(self.earlier[2], code="TV")
        self.fake.fail(self.draft(self.earlier[2]), "Download")
        self.fake.step(self.draft(self.earlier[3]), "Download")
        opened = self.draft(capex={"a": 4})
        state = self.opened(opened)
        self.assertEqual(self.history(), {self.earlier[0]: (str(second), {"a": 2}), self.earlier[1]: (str(third), {"a": 3}),
                                          self.month: (str(opened), {"a": 4})})
        self.assertEqual(state["capexHistory"], {self.earlier[0]: {"a": 2}, self.earlier[1]: {"a": 3}, self.month: {"a": 4}})
        self.assertEqual(state["warnings"], [])
        self.assertIsNone(self.stored("settings/TV.json"))

    def test_a_report_carries_no_later_month(self):
        last_year = f"{self.year - 1}-{self.month[5:]}"
        later = runs.month_choices(runs.today())[0]
        self.put({f"settings/{CODE}.json": {"capexHistory": {
            last_year: {"run": "1", "amounts": {"a": 1}}, later: {"run": "2", "amounts": {"a": 98765}}}}})
        state = self.opened(self.draft(capex={"a": 3}))
        self.assertEqual(state["capexHistory"], {last_year: {"a": 1}, self.month: {"a": 3}})
        earlier = self.opened(self.draft(self.earlier[0], capex={"a": 4}))
        self.assertEqual(sorted(earlier["capexHistory"]), sorted([self.earlier[0], last_year]))
        # and the note's answer counts the same months
        status, body = self.note(month=self.earlier[0], rev=earlier["rev"])
        self.assertEqual((status, body["changed"]), (200, False))

    def test_one_bad_earlier_draft_does_not_block_the_others(self):
        good = self.draft(self.earlier[0], capex={"a": 1})
        for month, capex in zip(self.earlier[1:3], ("lots", {"a": "1"})):
            self.draft(month, capex=capex)
        opened = self.draft(capex={"a": 2})
        state = self.opened(opened)
        self.assertEqual(self.history(), {self.earlier[0]: (str(good), {"a": 1}), self.month: (str(opened), {"a": 2})})
        self.assertEqual((state["warnings"], state["capexIncomplete"]), ([CAPEX_WARNING], True))

    def test_a_stored_file_of_the_wrong_shape_is_503(self):
        run = self.draft()
        for path, data in ((f"settings/{CODE}.json", [1]), (f"settings/{CODE}.json", {"capexHistory": [1]}),
                           (f"settings/{CODE}.json", {"capexHistory": {self.month: 5}}),
                           (f"notes/{CODE}/{self.month}.json", "text"), ("setup/eq-unit.json", [1])):
            with self.subTest(data=data):
                self.put({path: data})
                status, _, body = self.get(f"run={run}")
                self.assertEqual((status, body), (503, {"error": "Could not reach storage"}))
                self.put({path: None})

    def test_an_older_run_never_replaces_a_newer_one_and_nothing_new_is_no_commit(self):
        older = self.draft(capex={"a": 1})
        newer = self.draft(capex={"a": 2})
        self.assertEqual(self.opened(older)["capexHistory"], {self.month: {"a": 2}})
        self.assertEqual(self.history(), {self.month: (str(newer), {"a": 2})})
        head = self.head()
        self.opened(older)
        self.opened(newer)
        self.assertEqual(self.head(), head)

    def test_run_ids_are_compared_as_numbers(self):
        self.put({f"settings/{CODE}.json": {"capexHistory": {self.month: {"run": "9", "amounts": {"a": 1}}}}})
        run = self.draft(capex={"a": 2})
        self.opened(run)
        self.assertEqual(self.history()[self.month], (str(run), {"a": 2}))

    def test_saved_settings_are_left_alone(self):
        self.put({f"settings/{CODE}.json": {"settings": {"combineRent": False}}})
        self.opened(self.draft())
        self.assertEqual(self.stored(f"settings/{CODE}.json")["settings"], {"combineRent": False})

    def test_at_most_three_other_runs_are_read_at_each_opening(self):
        others = [self.draft(month) for month in reversed(self.earlier)]  # five months, oldest run first
        opened = self.draft()
        self.opened(opened)
        self.assertEqual(sorted(int(run) for run, _ in self.history().values()), [*others[2:], opened])
        self.opened(opened)
        self.assertEqual(len(self.history()), 6)

    def test_an_expired_earlier_draft_is_passed_over_quietly(self):
        self.draft(self.earlier[0], attach=False)
        state = self.opened(self.draft())
        self.assertEqual((state["warnings"], list(self.history())), ([], [self.month]))

    def test_an_earlier_draft_that_cannot_be_read_adds_the_warning(self):
        broken = self.draft(self.earlier[0], attach=False)
        self.fake.attach_draft(broken, {"report.html": PAGE})
        state = self.opened(self.draft(warnings=["From the run"]))
        self.assertEqual((state["warnings"], state["capexIncomplete"]), (["From the run", CAPEX_WARNING], True))
        self.assertEqual(list(self.history()), [self.month])

    def test_a_failed_write_adds_the_warning_and_still_opens(self):
        run = self.draft()
        self.fake.on_next("POST", "/git/commits", lambda: self.fake.fail_next(1))
        state = self.opened(run)
        self.assertEqual((state["warnings"], state["capexHistory"]), ([CAPEX_WARNING], {}))
        self.assertEqual(state["rev"], state_rev(state))
        self.assertEqual(self.history(), {})

    def test_no_other_get_writes_anything(self):
        run, final = self.draft(), self.final()
        head = self.head()
        self.download(f"run={run}", "report")
        self.download(f"run={run}", "zip")
        self.download(f"run={run}", "t12")
        self.assertEqual(self.get(f"run={run}&download=1")[0], 200)
        self.assertEqual(self.get(f"final={final}")[0], 200)
        self.assertEqual(self.head(), head)


class Speed(ReportTest):
    """Every call to GitHub takes a while, so those that need nothing from each other are made side by side."""
    DELAY = 0.1  # seconds; one after another, the 31 calls of a first opening took over 3 s

    def timed(self, run):
        self.fake.delay, asked = self.DELAY, len(self.fake.requests)
        start = time.perf_counter()
        self.opened(run)
        took = time.perf_counter() - start
        self.fake.delay = 0.0
        return took, self.fake.requests[asked:]

    def test_the_time_to_open_a_draft(self):
        self.setups()
        self.put({f"notes/{CODE}/{self.month}.json": {"6500-0150": "Kept"}})
        for month in self.earlier[:3]:
            self.draft(month)
        run = self.draft()
        took, asked = self.timed(run)
        self.assertLess(took, 20 * self.DELAY)  # 13 calls deep
        self.assertEqual(len([r for r in asked if "/contents/settings/" in r.path]), 0)  # there was none yet
        took, asked = self.timed(run)
        self.assertLess(took, 9 * self.DELAY)  # 5 calls deep
        self.assertEqual(len([r for r in asked if "/contents/settings/" in r.path]), 1)
        self.assertEqual([r for r in asked if r.method != "GET"], [])


class Downloads(ReportTest):
    def test_a_downloaded_draft_is_in_view_mode_with_the_notes(self):
        self.setups()
        run = self.draft()
        self.assertEqual(self.note()[0], 200)
        name, kind, body = self.download(f"run={run}", "report")
        self.assertEqual((name, kind), (f"{NAME} - {self.month} - Report.html", "text/html; charset=utf-8"))
        state = state_of(body)
        self.assertEqual((state["mode"], state["run"], state["notes"]), ("view", str(run), {"6500-0150": "A note"}))
        self.assertNotIn(b"7300000", body)
        status, headers, same = self.get(f"run={run}&download=1")
        self.assertEqual((status, same, "attachment" in headers["Content-Disposition"]), (200, body, True))

    def test_source_files_come_byte_for_byte_under_readable_names(self):
        run = self.draft()
        for kind, label in KINDS.items():
            self.assertEqual(self.download(f"run={run}", kind),
                             (f"{NAME} - {self.month} - {label}.xlsx", XLSX, sources()[kind]))

    def test_the_zip_holds_the_report_and_the_source_files(self):
        run = self.draft()
        name, kind, body = self.download(f"run={run}", "zip")
        self.assertEqual((name, kind), (f"{NAME} - {self.month}.zip", "application/zip"))
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            inside = {entry: archive.read(entry) for entry in archive.namelist()}
        report = inside.pop(f"{NAME} - {self.month} - Report.html")
        self.assertEqual(state_of(report)["mode"], "view")
        self.assertEqual(inside, {f"{NAME} - {self.month} - {label}.xlsx": sources()[kind] for kind, label in KINDS.items()})

    def test_without_a_ledger(self):
        run = self.draft(files=sources(ledger=False))
        status, _, body = self.get(f"run={run}&file=gl&download=1")
        self.assertEqual((status, body), (404, {"error": "This report has no General Ledger file"}))
        with zipfile.ZipFile(io.BytesIO(self.download(f"run={run}", "zip")[2])) as archive:
            self.assertEqual(len(archive.namelist()), 5)

    def test_a_final_is_served_exactly_as_stored(self):
        stored = PAGE.replace(b"null", b'{"mode":"view","notes":{"6500-0150":"As marked"}}')
        final = self.final(page=stored)
        self.note(text="Written after")
        status, headers, body = self.get(f"final={final}")
        self.assertEqual((status, headers["Content-Type"], body), (200, "text/html; charset=utf-8", stored))
        self.assertEqual(self.download(f"final={final}", "report"),
                         (f"{NAME} - {self.month} v2 - Report.html", "text/html; charset=utf-8", stored))
        self.assertEqual(self.download(f"final={final}", "cfs"),
                         (f"{NAME} - {self.month} v2 - Cash Flow Statement.xlsx", XLSX, sources()["cfs"]))
        name, _, archived = self.download(f"final={final}", "zip")
        self.assertEqual(name, f"{NAME} - {self.month} v2.zip")
        with zipfile.ZipFile(io.BytesIO(archived)) as archive:
            self.assertEqual(archive.read(f"{NAME} - {self.month} v2 - Report.html"), stored)
            self.assertEqual(archive.read(f"{NAME} - {self.month} v2 - T12.xlsx"), sources()["t12"])
            self.assertEqual(len(archive.namelist()), 6)

    def test_a_final_that_is_not_there_is_404(self):
        self.final(files=sources(ledger=False))
        for final in (f"{CODE}/{self.month}/v3", f"TV/{self.month}/v2"):
            for more in ("", "&file=zip&download=1", "&file=t12&download=1"):
                status, _, body = self.get(f"final={final}{more}")
                self.assertEqual((status, body), (404, {"error": NO_FINAL}), final + more)
        status, _, body = self.get(f"final={CODE}/{self.month}/v2&file=gl&download=1")
        self.assertEqual((status, body), (404, {"error": "This report has no General Ledger file"}))

    def test_a_final_path_that_is_not_one_is_400(self):
        self.final()
        month = self.month
        head = self.head()
        asked = len(self.fake.requests)
        for final in (f"XX/{month}/v2", f"../{month}/v2", f"{CODE}/../v2", f"{CODE}/{month}/..", f"{CODE}/{month}/v2/..",
                      f"{CODE}/{month}/v2/source", f"{CODE}/2026-13/v2", f"{CODE}/{month}/2", f"{CODE}/{month}/v0",
                      f"{CODE}/{month}", "", f"{CODE}/{month}/v2%0A"):
            status, _, body = self.get(f"final={final}")
            self.assertEqual((status, body), (400, {"error": NO_FINAL}), final)
        self.assertEqual((self.head(), len(self.fake.requests)), (head, asked))


class Sending(ReportTest):
    def big_page(self, size):
        return PAGE.replace(b"end", b"a" * size)

    def test_a_page_is_compressed_when_the_browser_takes_it(self):
        run = self.draft()
        status, headers, packed = self.get(f"run={run}", **{"Accept-Encoding": "br, gzip;q=0.8"})
        self.assertEqual((status, headers["Content-Encoding"], headers["Vary"]), (200, "gzip", "Accept-Encoding"))
        self.assertEqual(int(headers["Content-Length"]), len(packed))
        for accept in (None, "br", "gzip;q=0"):
            status, headers, plain = self.get(f"run={run}", **({"Accept-Encoding": accept} if accept else {}))
            self.assertEqual((status, headers["Content-Encoding"], headers["Vary"]), (200, None, "Accept-Encoding"))
            self.assertEqual(plain, gzip.decompress(packed), accept)

    def test_too_much_is_decided_on_what_is_sent(self):
        run = self.draft(page=self.big_page(4_500_000))
        for query in (f"run={run}", f"run={run}&file=report&download=1"):
            status, _, body = self.get(query)
            self.assertEqual((status, body), (413, {"error": TOO_LARGE}), query)
            self.assertEqual(self.get(query, **{"Accept-Encoding": "gzip"})[0], 200, query)

    def test_files_that_are_too_large_together_come_one_by_one(self):
        noise = random.Random(1).randbytes(2_300_000)
        run = self.draft(files={**sources(), "t12": noise, "bv": noise[::-1]})
        status, _, body = self.get(f"run={run}&file=zip&download=1")
        self.assertEqual((status, body), (413, {"error": TOO_LARGE}))
        self.assertEqual(self.download(f"run={run}", "t12")[2], noise)


class Notes(ReportTest):
    def notes(self, month=None):
        return self.stored(f"notes/{CODE}/{month or self.month}.json")

    def test_a_note_is_saved_changed_and_removed(self):
        self.setups()
        run = self.draft()
        rev = self.opened(run)["rev"]
        status, body = self.note(text="First", rev=rev)
        self.assertEqual((status, body["changed"]), (200, False))
        self.assertEqual(body["rev"], self.opened(run)["rev"])
        self.assertNotEqual(body["rev"], rev)
        self.assertEqual(self.notes(), {"6500-0150": "First"})
        commit = self.fake.commits[self.head()]
        self.assertEqual(commit["message"], f"Note for {CODE} {self.month}")

        status, body = self.note(text="Second\n\twith a tab", was="First", rev=body["rev"])
        self.assertEqual((status, body["changed"]), (200, False))
        status, body = self.note("cf:NET INCOME", "Its own", rev=body["rev"])
        status, body = self.note(text="", was="Second\n\twith a tab", rev=body["rev"])
        self.assertEqual((status, body["changed"], self.notes()), (200, False, {"cf:NET INCOME": "Its own"}))
        status, body = self.note("cf:NET INCOME", "", was="Its own", rev=body["rev"])
        self.assertEqual((status, body["changed"]), (200, False))
        self.assertIsNone(self.notes())
        self.assertEqual(body["rev"], rev)

    def test_a_note_a_colleague_changed_is_not_overwritten(self):
        self.note(text="Theirs")
        head = self.head()
        for was in ("", "Something older"):
            status, body = self.note(text="Mine", was=was)
            self.assertEqual((status, body["text"]), (409, "Theirs"))
            self.assertTrue(body["error"])
        status, body = self.note("6500-0180", "Mine", was="Gone since")
        self.assertEqual((status, body["text"]), (409, ""))
        self.assertEqual(self.head(), head)

    def test_the_text_already_stored_counts_as_saved(self):
        self.note(text="Same")
        head = self.head()
        status, body = self.note(text="Same", was="", rev=self.opened(self.draft(capex={}))["rev"])
        self.assertEqual(status, 200, body)
        self.assertEqual(self.notes(), {"6500-0150": "Same"})
        status, body = self.note("6500-0180", "", was="Removed already")
        self.assertEqual(status, 200, body)

    def test_changed_says_that_something_else_was_stored(self):
        run = self.draft()
        rev = self.opened(run)["rev"]
        kept = self.stored(f"settings/{CODE}.json")
        self.put({f"settings/{CODE}.json": {**kept, "settings": {"combineRent": False}}})
        status, body = self.note(rev=rev)
        self.assertEqual((status, body["changed"]), (200, True))
        self.assertEqual(body["rev"], self.opened(run)["rev"])

    def test_a_colleague_saving_at_the_same_moment(self):
        rev = self.opened(self.draft())["rev"]
        theirs = {f"notes/{CODE}/{self.month}.json": json.dumps({"6500-0180": "Theirs"}).encode()}
        self.fake.on_next("PATCH", "/git/refs", lambda: self.fake.push(theirs, DATA))
        status, body = self.note(rev=rev)
        self.assertEqual((status, body["changed"]), (200, True))
        self.assertEqual(self.notes(), {"6500-0150": "A note", "6500-0180": "Theirs"})

    def test_the_same_note_saved_by_a_colleague_at_the_same_moment(self):
        theirs = {f"notes/{CODE}/{self.month}.json": json.dumps({"6500-0150": "Theirs"}).encode()}
        self.fake.on_next("PATCH", "/git/refs", lambda: self.fake.push(theirs, DATA))
        status, body = self.note(text="Mine")
        self.assertEqual((status, body["text"], self.notes()), (409, "Theirs", {"6500-0150": "Theirs"}))

    def test_half_an_emoji_is_saved_and_shown(self):
        half = "Half \ud83d of it"
        status, body = self.note(text=half)
        self.assertEqual(status, 200, body)
        run = self.draft()
        self.assertEqual(self.opened(run)["notes"], {"6500-0150": half})
        self.assertEqual(self.note(text="Whole", was=half)[0], 200)
        self.note("cf:ODD \udc00", "x")
        self.assertEqual(self.opened(run)["notes"]["cf:ODD \udc00"], "x")
        self.assertEqual(self.download(f"run={run}", "report")[1], "text/html; charset=utf-8")

    def together(self, *notes):
        """These saves, sent at the same moment."""
        start, answers = threading.Barrier(len(notes)), [None] * len(notes)

        def save(i, note):
            start.wait()
            answers[i] = self.note(**note)

        self.fake.delay = 0.05  # so that both read before either writes
        threads = [threading.Thread(target=save, args=(i, note)) for i, note in enumerate(notes)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        self.fake.delay = 0.0
        self.assertEqual(len([r for r in self.fake.requests if r.method == "PATCH"]), 3 if answers[0][0] == answers[1][0] else 2)
        return answers

    def test_two_saves_at_the_same_moment_both_last(self):
        answers = self.together({"key": "6500-0150", "text": "One"}, {"key": "6500-0180", "text": "Two"})
        self.assertEqual([status for status, _ in answers], [200, 200])
        self.assertEqual(self.notes(), {"6500-0150": "One", "6500-0180": "Two"})

    def test_of_two_saves_of_one_note_at_the_same_moment_one_wins_and_the_other_hears_of_it(self):
        answers = self.together({"text": "One"}, {"text": "Two"})
        lost, won = sorted(answers, key=lambda answer: -answer[0])
        self.assertEqual((won[0], lost[0]), (200, 409))
        self.assertEqual(self.notes(), {"6500-0150": lost[1]["text"]})

    def test_a_note_that_looks_like_the_end_of_the_page_stays_a_note(self):
        nasty = '</script><script>alert(1)</script><!--'
        self.assertEqual(self.note(text=nasty)[0], 200)
        status, _, body = self.get(f"run={self.draft()}")
        self.assertEqual(status, 200)
        self.assertNotIn(b"alert(1)</script>", body)
        self.assertEqual(state_of(body)["notes"], {"6500-0150": nasty})
        self.assertEqual(STATE_RE.sub(b"", body), STATE_RE.sub(b"", PAGE))

    def test_what_is_refused(self):
        next_month = f"{runs.today().year + 1}-01"
        head = self.head()
        wrong = [dict(code="XX"), dict(code=["TV"]), dict(month="2026-13"), dict(month="soon"), dict(month=next_month),
                 dict(month=self.month + "\n"), dict(month=202601), dict(key=""), dict(key="650-0150"), dict(key="cf:"),
                 dict(key="cf:" + "A" * 81), dict(key="cf:A\nB"), dict(key="note"), dict(key=None),
                 dict(text="a" * 4001), dict(text="bell \x07"), dict(text="del \x7f"), dict(text=None), dict(text=5),
                 dict(was=None), dict(rev=None)]
        for change in wrong:
            body = {"code": CODE, "month": self.month, "key": "6500-0150", "text": "t", "was": "", "rev": "r", **change}
            status, _, answer = self.call(self.notes_port, "POST", "/api/monthly_notes", body, {**self.cookie, **HEADER})
            self.assertEqual(status, 400, change)
            self.assertTrue(answer["error"])
        self.assertEqual(self.head(), head)

    def test_the_longest_note_and_key_are_taken(self):
        self.assertEqual(self.note("cf:" + "A" * 80, "a\r\n" * 1333 + "b")[0], 200)
        self.assertEqual(self.note(month=runs.today().strftime("%Y-%m"))[0], 200)

    def test_without_the_data_branch(self):
        del self.fake.refs[DATA]
        status, body = self.note()
        self.assertEqual(status, 503, body)
        self.assertEqual(self.get(f"run={self.draft()}")[0], 503)


if __name__ == "__main__":
    unittest.main()
