"""Marking a draft final and the list of finals, over real HTTP against the imitation of GitHub.

All data is made up.
"""
import json
import threading
import unittest

from monthly.tests.test_report_api import (CODE, DATA, EXPIRED, KINDS, PAGE, STATE_RE, ReportTest,
                                           setup_file, sources, state_of)
from monthly.tests.web_base import HEADER, load_function

CHANGED = "Something changed since you opened this report. Reload it first."
NO_NAME = "Please enter your name"
INDEX = "finals/index.json"
BUILT, REBUILT = "2026-01-01T00:00:00Z", "2026-01-01T00:20:00Z"
WARNING = "CapEx by month could not be updated"
FIGURES = {"noi": 1234.5, "net_income": -20, "occupancy": 0.91, "delinquency": 77.25}


class FinalTest(ReportTest):
    def setUp(self):
        super().setUp()
        self.final_port = self.serve(load_function("monthly_final"))

    def ready(self, code=CODE, month=None, files=None, page=PAGE, figures=FIGURES, warnings=()):
        """A run that is over and whose draft has been opened: (run, the rev its page holds)."""
        month = month or self.month
        run = self.draft(month, code=code, attach=False)
        self.attempt(run, code, month, files=files, page=page, figures=figures, warnings=warnings)
        status, _, body = self.get(f"run={run}")
        self.assertEqual(status, 200, body)
        return run, state_of(body)["rev"]

    def attempt(self, run, code=CODE, month=None, built=BUILT, files=None, page=PAGE, figures=FIGURES, warnings=()):
        """What one attempt of a run saves; a run started again adds another under the same id."""
        month = month or self.month
        meta = {"code": code, "month": month, "run": str(run), "built_at": built, "warnings": list(warnings),
                "figures": figures, "capex": {"1750-0030": run % 1000}}
        saved = {"report.html": page, "meta.json": json.dumps(meta).encode()}
        saved.update({f"source/{kind}.xlsx": data for kind, data in (sources(str(run)) if files is None else files).items()})
        self.fake.attach_draft(run, saved)

    def mark(self, run, rev, by="Dana", built=BUILT, incomplete=False, **headers):
        body = {"run": str(run), "by": by, "rev": rev, "built": built, "capexIncomplete": incomplete}
        status, _, answer = self.call(self.final_port, "POST", "/api/monthly_final", body,
                                      {**self.cookie, **HEADER, **headers})
        return status, answer

    def version_of(self, answer):
        status, body = answer
        self.assertEqual(status, 200, body)
        return body["version"]

    def listed(self):
        status, _, body = self.call(self.final_port, "GET", "/api/monthly_final", headers=self.cookie)
        self.assertEqual(status, 200, body)
        return body["finals"]

    def folder(self, version="v1", code=CODE, month=None):
        prefix = f"finals/{month or self.month}/{code}/{version}/"
        return {path[len(prefix):]: data for path, data in self.fake.files(DATA).items() if path.startswith(prefix)}

    def changes(self, old, new):
        """The paths that differ between two commits."""
        before, after = (self.fake.trees[self.fake.commits[c]["tree"]] for c in (old, new))
        return {path for path in {*before, *after} if before.get(path) != after.get(path)}


class MarkFinal(FinalTest):
    def test_the_files_and_the_index_land_in_one_commit(self):
        self.setups()
        run, rev = self.ready(warnings=["From the run"])
        self.assertEqual(self.note(text="Kept note", rev=rev)[0], 200)
        rev = self.opened(run)["rev"]
        before = self.head()
        status, body = self.mark(run, rev, by="  Dana  ")
        self.assertEqual(status, 200, body)
        stamp = state_of(self.folder()["report.html"])
        self.assertEqual(body, {"version": "v1", "code": CODE, "month": self.month, "finalBy": "Dana",
                                "finalAt": stamp["finalAt"]})

        folder = f"finals/{self.month}/{CODE}/v1"
        names = ["report.html", "meta.json", *(f"source/{kind}.xlsx" for kind in KINDS)]
        self.assertEqual(self.changes(before, self.head()), {INDEX, *(f"{folder}/{n}" for n in names)})
        commit = self.fake.commits[self.head()]
        self.assertEqual((commit["parents"], commit["message"]), ([before], f"Final {CODE} {self.month} v1"))

        files = self.folder()
        for kind, data in sources(str(run)).items():
            self.assertEqual(files[f"source/{kind}.xlsx"], data)
        state = state_of(files["report.html"])
        self.assertEqual(STATE_RE.sub(b"", files["report.html"]), STATE_RE.sub(b"", PAGE))
        self.assertEqual((state["mode"], state["version"], state["finalBy"], state["run"], state["rev"]),
                         ("view", "v1", "Dana", str(run), rev))
        self.assertEqual((state["notes"], state["warnings"]), ({"6500-0150": "Kept note"}, ["From the run"]))
        self.assertNotIn(b"7300000", files["report.html"])  # another property's equity
        self.assertRegex(state["finalAt"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

        meta = json.loads(files["meta.json"])
        self.assertEqual((meta["code"], meta["run"], meta["figures"], meta["version"], meta["finalBy"], meta["finalAt"],
                          meta["rev"]), (CODE, str(run), FIGURES, "v1", "Dana", state["finalAt"], rev))
        self.assertEqual(self.listed(), [{"code": CODE, "month": self.month, "version": "v1", "current": True,
                                          "finalAt": state["finalAt"], "finalBy": "Dana", "run": str(run),
                                          "figures": FIGURES}])

    def test_a_draft_without_a_ledger_has_none_and_any_other_missing_file_is_refused(self):
        run, rev = self.ready(files=sources(ledger=False))
        self.assertEqual(self.mark(run, rev)[0], 200)
        self.assertNotIn("source/gl.xlsx", self.folder())
        for kind in ("t12", "bv", "cfs", "dq"):
            files = sources()
            del files[kind]
            run, rev = self.ready(files=files)
            before = self.head()
            status, body = self.mark(run, rev)
            self.assertEqual((status, body), (503, {"error": f"This draft has no {KINDS[kind]} file. Run it again."}))
            self.assertEqual(self.head(), before)

    def test_a_second_final_is_v2_and_current_and_v1_never_changes(self):
        self.setups()
        first, rev = self.ready()
        self.assertEqual(self.mark(first, rev)[1]["version"], "v1")
        stored = self.folder("v1")

        self.assertEqual(self.note(text="Written after v1", rev=rev)[0], 200)
        self.put({f"settings/{CODE}.json": {"settings": {"combineRent": False}, "capexHistory": {}},
                  "setup/eq-unit.json": setup_file([["Name", "Equity", "Units"], ["49th", 1, 2]], "Sheet1")})
        second, rev = self.ready()
        self.assertEqual(self.mark(second, rev, by="Robin")[1]["version"], "v2")

        self.assertEqual(self.folder("v1"), stored)
        self.assertEqual(self.get(f"final={CODE}/{self.month}/v1")[2], stored["report.html"])
        self.assertEqual(state_of(self.folder("v2")["report.html"])["notes"], {"6500-0150": "Written after v1"})
        self.assertEqual([(e["version"], e["current"], e["finalBy"]) for e in self.listed()],
                         [("v2", True, "Robin"), ("v1", False, "Dana")])

    def test_a_stale_rev_is_409_and_nothing_is_written(self):
        self.setups()
        run, rev = self.ready()
        for change in ({f"notes/{CODE}/{self.month}.json": {"6500-0150": "Theirs"}},
                       {f"settings/{CODE}.json": {"settings": {"combineRent": False}}},
                       {f"setup/capex-budget-{self.year}.json": setup_file(
                           [[None, "49th"], ["1750-0030 Appliances", 9], ["Total Capex", 9]])}):
            self.put(change)
            before = self.head()
            status, body = self.mark(run, rev)
            self.assertEqual((status, body), (409, {"error": CHANGED}))
            self.assertEqual(self.head(), before)
            rev = self.opened(run)["rev"]
        self.assertEqual(self.mark(run, rev)[0], 200)

    def test_marking_the_same_again_answers_with_that_version_and_writes_nothing(self):
        run, rev = self.ready()
        self.assertEqual(self.mark(run, rev)[0], 200)
        self.assertEqual(self.note(text="Later", rev=rev)[0], 200)  # the lost answer is asked for again
        before = self.head()
        status, body = self.mark(run, rev, by="Robin")  # someone else was first: theirs is what is stored
        self.assertEqual((status, body["version"], body["finalBy"], body["finalAt"]),
                         (200, "v1", "Dana", self.listed()[0]["finalAt"]))
        self.assertEqual(self.head(), before)
        # with what is stored now it is a new version
        self.assertEqual(self.mark(run, self.opened(run)["rev"])[1]["version"], "v2")
        # and a version that is no longer current is not answered with
        self.assertEqual(self.mark(run, rev), (409, {"error": CHANGED}))

    def test_a_name_is_needed(self):
        run, rev = self.ready()
        before = self.head()
        for by in ("", "   ", None, 5, ["Dana"]):
            with self.subTest(by=by):
                self.assertEqual(self.mark(run, rev, by=by), (400, {"error": NO_NAME}))
        for by in ("x" * 61, "Da\nna", "Da\x00na", "Da\u2028na", "Da\x85na", "Da\u202ena", "Da\u200bna", "\ufeffDana",
                   "Da\u2066na", "Da\u00adna"):
            with self.subTest(by=by):
                status, body = self.mark(run, rev, by=by)
                self.assertEqual(status, 400)
                self.assertNotEqual(body["error"], NO_NAME)
        for by in ("\u200d", "\u200c \u200d"):  # joiners alone show nothing
            self.assertEqual(self.mark(run, rev, by=by), (400, {"error": NO_NAME}))
        self.assertEqual(self.head(), before)
        self.assertEqual(self.mark(run, rev, by=f" {'é' * 60} ")[0], 200)

    def test_a_name_with_joiners_is_kept_and_html_in_a_name_stays_text(self):
        for by in ("\u0645\u06cc\u200c\u0631 \U0001f469\u200d\U0001f4bb", "<img src=x onerror=alert(1)></script>"):
            run, rev = self.ready()
            self.assertEqual(self.mark(run, rev, by=by)[1]["finalBy"], by)
            current = self.listed()[0]
            self.assertEqual(current["finalBy"], by)
            page = self.folder(current["version"])["report.html"]
            self.assertEqual(state_of(page)["finalBy"], by)
            self.assertNotIn(b"<img", page)

    def test_a_wrong_run_or_rev_is_400(self):
        run, rev = self.ready()
        good = {"run": str(run), "by": "Dana", "rev": rev, "built": BUILT, "capexIncomplete": False}
        wrong = [{**good, key: value} for key, value in (("run", run), ("run", "../1"), ("rev", 5), ("built", None),
                                                         ("capexIncomplete", "Made-up words"), ("capexIncomplete", 1))]
        missing = [{k: v for k, v in good.items() if k != key} for key in ("run", "rev", "built", "capexIncomplete")]
        for body in (*wrong, *missing, {}):
            with self.subTest(body=body):
                status, _, answer = self.call(self.final_port, "POST", "/api/monthly_final", body,
                                              {**self.cookie, **HEADER})
                self.assertEqual(status, 400, answer)

    def test_an_expired_draft_is_410(self):
        run = self.draft(attach=False)
        for gone in (run, 12345):
            self.assertEqual(self.mark(gone, "r"), (410, {"error": EXPIRED}))

    def test_signed_out_is_401_and_the_header_is_needed(self):
        run, rev = self.ready()
        self.assertEqual(self.call(self.final_port, "GET", "/api/monthly_final")[0], 401)
        self.assertEqual(self.mark(run, rev, Cookie="")[0], 401)
        self.assertEqual(self.mark(run, rev, **{"X-Monthly": "0"})[0], 403)

    def test_an_index_that_cannot_be_read_is_never_replaced(self):
        run, rev = self.ready()
        entry = {"code": CODE, "month": self.month, "version": "v1", "current": True, "finalAt": BUILT, "finalBy": "Dana",
                 "run": "1", "rev": "r", "builtAt": BUILT, "figures": {}}
        lists = ([{"code": CODE}], [{**entry, "finalAt": "soon"}],
                 [entry, {**entry, "current": False}],               # the same version twice
                 [{**entry, "current": False}],                      # none is current
                 [entry, {**entry, "version": "v2"}])                # two are
        for bad in (b"not json", b"[]", b"{}", b'{"finals": {}}',
                    *(json.dumps({"finals": entries}).encode() for entries in lists)):
            with self.subTest(bad=bad):
                self.put({INDEX: bad})
                before = self.head()
                self.assertEqual(self.mark(run, rev)[0], 503)
                self.assertEqual(self.head(), before)
                self.assertEqual(self.call(self.final_port, "GET", "/api/monthly_final", headers=self.cookie)[0], 503)

    def test_an_index_that_does_not_come_is_503_not_an_empty_one(self):
        first, rev = self.ready()
        self.assertEqual(self.mark(first, rev)[0], 200)
        second, rev = self.ready()
        before = self.head()
        self.fake.on_next("GET", "/contents/finals/index.json", lambda: self.fake.fail_next(1, 404))
        self.assertEqual(self.mark(second, rev)[0], 503)
        self.assertEqual(self.head(), before)

    def test_a_version_folder_that_is_there_already_is_never_written_over(self):
        self.final("v1")
        run, rev = self.ready()
        before = self.head()
        self.assertEqual(self.mark(run, rev)[0], 503)
        self.assertEqual(self.head(), before)


class RunStartedAgain(FinalTest):
    def test_what_nobody_saw_is_not_made_final(self):
        run, rev = self.ready()
        self.attempt(run, built=REBUILT, files=sources("again"))
        before = self.head()
        self.assertEqual(self.mark(run, rev), (409, {"error": CHANGED}))
        self.assertEqual(self.head(), before)
        self.assertEqual(self.opened(run)["builtAt"], REBUILT)
        self.assertEqual(self.version_of(self.mark(run, rev, built=REBUILT)), "v1")
        self.assertEqual(self.folder()["source/t12.xlsx"], sources("again")["t12"])

    def test_the_new_attempt_of_a_run_that_is_final_becomes_a_new_version(self):
        run, rev = self.ready()
        self.assertEqual(self.version_of(self.mark(run, rev)), "v1")
        self.attempt(run, built=REBUILT, files=sources("again"))
        state = self.opened(run)
        self.assertEqual((state["rev"], state["builtAt"]), (rev, REBUILT))  # the same rev: only builtAt tells
        self.assertEqual(self.version_of(self.mark(run, rev, built=REBUILT)), "v2")
        self.assertEqual(self.folder("v2")["source/t12.xlsx"], sources("again")["t12"])
        self.assertNotIn("builtAt", self.listed()[0])


class CapexWarning(FinalTest):
    def test_the_final_keeps_the_warning_the_draft_showed(self):
        run, rev = self.ready(warnings=["From the run"])
        state = self.opened(run)
        self.assertEqual((state["capexIncomplete"], state["builtAt"]), (False, BUILT))
        self.assertEqual(self.version_of(self.mark(run, rev, incomplete=True)), "v1")
        stored = state_of(self.folder()["report.html"])
        self.assertEqual((stored["warnings"], stored["capexIncomplete"]), (["From the run", WARNING], True))

    def test_without_it_there_is_none(self):
        run, rev = self.ready()
        self.assertEqual(self.mark(run, rev)[0], 200)
        stored = state_of(self.folder()["report.html"])
        self.assertEqual((stored["warnings"], stored["capexIncomplete"]), ([], False))


class AppliedButAnsweredWithAnError(FinalTest):
    def apply_then_fail(self, status):
        def action():
            self.fake.refs[DATA] = self.fake.requests[-1].body["sha"]
            self.fake.fail_next(1, status)

        self.fake.on_next("PATCH", "/git/refs/", action)

    def test_asking_again_after_an_error_makes_no_second_version(self):
        run, rev = self.ready()
        self.apply_then_fail(500)
        self.assertEqual(self.mark(run, rev)[0], 503)
        stored = self.head()
        self.assertEqual(self.version_of(self.mark(run, rev)), "v1")
        self.assertEqual(self.head(), stored)
        self.assertEqual([e["version"] for e in self.listed()], ["v1"])

    def test_an_answer_that_looks_like_a_collision_makes_no_second_version(self):
        run, rev = self.ready()
        self.apply_then_fail(422)
        self.assertEqual(self.version_of(self.mark(run, rev)), "v1")
        self.assertEqual([e["version"] for e in self.listed()], ["v1"])


class AtTheSameTime(FinalTest):
    def meanwhile(self, action):
        """While the next final is being committed, someone else's commit gets in first."""
        self.fake.on_next("PATCH", "/git/refs/", action)

    def made_elsewhere(self, run, rev, by="Robin") -> dict:
        """The files a final of this draft would add, without leaving them on the branch."""
        before = self.head()
        self.assertEqual(self.mark(run, rev, by=by)[0], 200)
        made = {path: self.fake.files(DATA)[path] for path in self.changes(before, self.head())}
        self.fake.refs[DATA] = before
        return made

    def test_two_properties_are_both_in_the_index(self):
        other, other_rev = self.ready(code="TV")
        run, rev = self.ready()
        theirs = self.made_elsewhere(other, other_rev)
        self.meanwhile(lambda: self.fake.push(theirs, DATA))
        self.assertEqual(self.mark(run, rev)[0], 200)
        self.assertEqual([(e["code"], e["version"], e["current"]) for e in self.listed()],
                         [(CODE, "v1", True), ("TV", "v1", True)])

    def test_two_people_cannot_both_pass_on_an_old_view(self):
        run, rev = self.ready()
        self.meanwhile(lambda: self.put({f"notes/{CODE}/{self.month}.json": {"6500-0150": "Just now"}}))
        self.assertEqual(self.mark(run, rev), (409, {"error": CHANGED}))
        self.assertEqual(self.listed(), [])

    def test_the_same_draft_marked_twice_makes_one_version(self):
        run, rev = self.ready()
        theirs = self.made_elsewhere(run, rev)
        self.meanwhile(lambda: self.fake.push(theirs, DATA))
        self.assertEqual(self.mark(run, rev)[1]["version"], "v1")
        self.assertEqual([(e["version"], e["finalBy"]) for e in self.listed()], [("v1", "Robin")])

    def test_two_drafts_of_one_report_get_their_own_numbers(self):
        first, first_rev = self.ready()
        second, second_rev = self.ready()
        first_rev = self.opened(first)["rev"]
        theirs = self.made_elsewhere(first, first_rev)
        self.meanwhile(lambda: self.fake.push(theirs, DATA))
        self.assertEqual(self.mark(second, second_rev)[1]["version"], "v2")
        self.assertEqual([(e["version"], e["current"]) for e in self.listed()], [("v2", True), ("v1", False)])

    def test_requests_side_by_side(self):
        drafts = [self.ready(code=code) for code in (CODE, "TV", "MOC")]
        answers = []
        threads = [threading.Thread(target=lambda d=draft: answers.append(self.mark(*d))) for draft in drafts]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual([status for status, _ in answers], [200] * 3, answers)
        self.assertEqual([e["code"] for e in self.listed()], [CODE, "TV", "MOC"])


class History(FinalTest):
    def test_without_finals_the_list_is_empty(self):
        self.assertEqual(self.listed(), [])

    def test_one_stray_404_on_the_index_is_503_not_an_empty_history(self):
        run, rev = self.ready()
        self.assertEqual(self.mark(run, rev)[0], 200)
        self.fake.on_next("GET", "/contents/finals/index.json", lambda: self.fake.fail_next(1, 404))
        self.assertEqual(self.call(self.final_port, "GET", "/api/monthly_final", headers=self.cookie)[0], 503)
        self.assertEqual(len(self.listed()), 1)

    def test_newest_month_first_then_the_properties_in_their_order_then_newest_version(self):
        older = self.earlier[0]
        for code, month in (("TV", older), ("TV", self.month), (CODE, older), (CODE, self.month), (CODE, self.month)):
            run, rev = self.ready(code=code, month=month)
            self.assertEqual(self.mark(run, rev)[0], 200)
        self.assertEqual([(e["month"], e["code"], e["version"], e["current"]) for e in self.listed()],
                         [(self.month, CODE, "v2", True), (self.month, CODE, "v1", False), (self.month, "TV", "v1", True),
                          (older, CODE, "v1", True), (older, "TV", "v1", True)])
        self.assertNotIn("rev", self.listed()[0])


if __name__ == "__main__":
    unittest.main()
