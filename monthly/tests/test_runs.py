"""Starting and following runs, over real HTTP against the imitation of GitHub. All data is made up."""
import contextlib
import datetime
import io
import json
import os
import struct
import threading
import time
import tracemalloc
import unittest
import zipfile
from unittest import mock

from monthly import runs
from monthly.github_store import GitHub, StorageError
from monthly.tests.fake_github import FakeGitHub
from monthly.tests.web_base import HEADER, WebTest, cookie_at, load_function

STEPS = ["Sign in", "Run reports in ResMan", "Download", "Check files", "Build report"]
CODES = ["49thStr", "TV", "MOC", "MUSO", "AP", "SJ", "ROP", "ORT", "EAST"]
STOPPED = "The run stopped unexpectedly"
EXPIRED = "This draft has expired. Run it again."
UTC = datetime.timezone.utc


def ago(days: float = 0, hours: float = 0) -> str:
    at = datetime.datetime.now(UTC) - datetime.timedelta(days=days, hours=hours)
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")


class RunsTest(WebTest):
    def setUp(self):
        super().setUp()
        self.fake = FakeGitHub()
        self.addCleanup(self.fake.close)
        self.patch(mock.patch.dict(os.environ, {"GITHUB_TOKEN": self.fake.token, "GITHUB_API_URL": self.fake.url}))
        self.patch(mock.patch.object(runs, "WAIT", 2.0))
        self.patch(mock.patch.object(runs, "POLL", 0.02))
        self.fake.push({"README.md": b"data\n"}, "monthly-data")
        self.gh = GitHub(self.fake.token, self.fake.url)
        self.port = self.serve(load_function("monthly_runs"))
        self.cookie = {"Cookie": cookie_at(time.time())}
        self.month = runs.month_choices(runs.today())[1]  # last month, the page's own choice

    def get(self, query=""):
        status, _, body = self.call(self.port, "GET", f"/api/monthly_runs{query}", headers=self.cookie)
        return status, body

    def post(self, code="TV", month=None):
        status, _, body = self.call(self.port, "POST", "/api/monthly_runs",
                                    {"code": code, "month": month or self.month}, {**self.cookie, **HEADER})
        return status, body

    def rows(self, query=""):
        status, body = self.get(query)
        self.assertEqual(status, 200, body)
        return {row["code"]: row for row in body["rows"]}

    def progress(self, run_id):
        status, body = self.get(f"?id={run_id}")
        self.assertEqual(status, 200, body)
        return body

    def states(self, run_id):
        return [step["state"] for step in self.progress(run_id)["steps"]]

    def run_of(self, code="TV", request_id="r", **more):
        return self.fake.add_run(code, self.month, request_id, **more)

    def dispatches(self):
        return [r for r in self.fake.requests if r.method == "POST" and r.path.endswith("/dispatches")]

    def finals(self, *entries):
        self.fake.push({"finals/index.json": json.dumps({"finals": list(entries)}).encode()}, "monthly-data")

    def final(self, run_id, at, code="TV", version="v1", current=True):
        return {"code": code, "month": self.month, "version": version, "current": current, "finalAt": at,
                "finalBy": "Someone", "run": str(run_id), "rev": "r", "builtAt": at, "figures": {}}


class Months(unittest.TestCase):
    def test_from_the_current_month_back_24(self):
        months = runs.month_choices(datetime.date(2026, 2, 10))
        self.assertEqual(len(months), 25)
        self.assertEqual(months[:4], ["2026-02", "2026-01", "2025-12", "2025-11"])
        self.assertEqual(months[-1], "2024-02")

    def test_a_new_run_is_waited_for_eight_seconds(self):
        self.assertEqual(runs.WAIT, 8)


class Page(RunsTest):
    def test_the_answer_names_months_and_properties(self):
        status, body = self.get()
        self.assertEqual(status, 200)
        self.assertEqual(body["months"], runs.month_choices(runs.today()))
        self.assertEqual(body["month"], body["months"][1])
        self.assertEqual([p["code"] for p in body["properties"]], CODES)
        self.assertEqual(body["properties"][1], {"code": "TV", "name": "The Vista At Winter Park", "region": "Orlando"})
        self.assertEqual([row["code"] for row in body["rows"]], CODES)
        self.assertEqual(body["rows"][0], {"code": "49thStr", "status": "none", "lastRun": None, "runId": None,
                                           "finalVersion": None, "earlier": []})

    def test_at_9_pm_in_florida_on_december_31_it_is_still_december(self):
        with mock.patch.object(runs, "now", lambda: datetime.datetime(2027, 1, 1, 2, 0, tzinfo=UTC)):
            status, body = self.get()
        self.assertEqual(status, 200)
        self.assertEqual((body["months"][0], body["month"]), ("2026-12", "2026-11"))

    def test_a_month_outside_the_list_or_an_unknown_property_is_400(self):
        for month in ("2019-01", "2026-13", "", "soon"):
            self.assertEqual(self.get(f"?month={month}")[0], 400, month)
        for code, month in (("XX", None), ("TV", "2019-01"), (["TV"], None), ("TV", ["2026-01"])):
            status, body = self.post(code, month)
            self.assertEqual(status, 400, (code, month))
            self.assertIn("error", body)
        status, _, _ = self.call(self.port, "POST", "/api/monthly_runs", {}, {**self.cookie, **HEADER})
        self.assertEqual(status, 400)
        self.assertEqual(self.dispatches(), [])

    def test_without_a_token_the_page_is_not_set_up(self):
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": ""}), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.get(), (500, {"error": "The Monthly page is not set up yet"}))

    def test_storage_trouble_is_503(self):
        self.fake.fail_next(1)
        self.assertEqual(self.get(), (503, {"error": "Could not reach storage"}))


class Rows(RunsTest):
    def test_running_comes_before_everything(self):
        done = self.run_of(created_at=ago(hours=0.3))
        self.fake.finish(done)
        going = self.run_of(created_at=ago(hours=0.2))
        self.fake.step(going, "Download")
        newer = self.run_of(created_at=ago(hours=0.1))
        self.fake.fail(newer, "Sign in")
        self.finals(self.final(done, ago()))
        row = self.rows()["TV"]
        self.assertEqual((row["status"], row["runId"], row["finalVersion"]), ("running", str(going), "v1"))
        self.assertEqual(row["lastRun"], self.fake.runs[going]["json"]["created_at"])
        self.assertEqual([(e["runId"], e["status"]) for e in row["earlier"]], [(str(newer), "failed"),
                                                                             (str(done), "draft")])

    def test_every_kind_of_unfinished_run_is_running(self):
        run = self.run_of()
        for status in ("queued", "pending", "waiting", "requested", "in_progress"):
            self.fake.runs[run]["json"]["status"] = status
            self.assertEqual(self.rows()["TV"]["status"], "running", status)

    def test_then_the_newest_of_failed_draft_and_final(self):
        first = self.run_of(created_at=ago(hours=5))
        self.fake.finish(first)
        second = self.run_of(created_at=ago(hours=4))
        self.fake.fail(second, "Download")
        row = self.rows()["TV"]
        self.assertEqual((row["status"], row["runId"]), ("failed", str(second)))

        marked = ago(hours=3)
        self.finals(self.final(first, marked, version="v2"), self.final(first, ago(hours=4.5), current=False))
        row = self.rows()["TV"]
        self.assertEqual((row["status"], row["runId"], row["lastRun"], row["finalVersion"]),
                         ("final", str(first), marked, "v2"))
        self.assertEqual([e["runId"] for e in row["earlier"]], [str(second)])

        third = self.run_of(created_at=ago(hours=1))
        self.fake.finish(third)
        row = self.rows()["TV"]
        self.assertEqual((row["status"], row["runId"], row["finalVersion"]), ("draft", str(third), "v2"))
        self.assertEqual(row["earlier"], [
            {"runId": str(second), "at": self.fake.runs[second]["json"]["created_at"], "status": "failed"},
            {"runId": str(first), "at": self.fake.runs[first]["json"]["created_at"], "status": "draft"}])

    def test_a_final_older_than_the_runs_GitHub_lists_still_shows(self):
        self.finals(self.final(123, "2026-01-05T10:00:00Z"), self.final(9, ago(), code="MOC"),
                    {**self.final(8, ago()), "month": "2001-01"})
        rows = self.rows()
        self.assertEqual((rows["TV"]["status"], rows["TV"]["runId"], rows["TV"]["lastRun"]),
                         ("final", "123", "2026-01-05T10:00:00Z"))
        self.assertEqual(rows["MOC"]["status"], "final")
        self.assertEqual(rows["AP"]["status"], "none")

    def test_runs_of_others_and_older_than_30_days_are_ignored(self):
        self.fake.add_run("XX", self.month)
        self.fake.add_run("TV", "2026-13")
        odd = self.run_of()
        self.fake.runs[odd]["json"]["display_title"] = f"something TV {self.month} r"
        self.run_of(created_at=ago(days=31))
        other_month = self.fake.add_run("TV", runs.month_choices(runs.today())[3])
        self.fake.finish(other_month)
        self.assertEqual({row["status"] for row in self.rows().values()}, {"none"})

    def test_a_cancelled_run_that_never_had_a_job_is_left_out(self):
        kept = self.run_of(created_at=ago(hours=3))
        self.fake.finish(kept)
        never = self.run_of(created_at=ago(hours=2))
        self.fake.hold(never)
        self.fake.cancel(never)
        row = self.rows()["TV"]
        self.assertEqual((row["status"], row["runId"], row["earlier"]), ("draft", str(kept), []))
        started = self.run_of(created_at=ago(hours=1))
        self.fake.step(started, "Download")
        self.fake.cancel(started)
        row = self.rows()["TV"]
        self.assertEqual((row["status"], row["runId"]), ("failed", str(started)))

    def test_a_month_takes_no_call_per_run(self):
        for code in CODES:
            self.fake.finish(self.fake.add_run(code, self.month))
            self.fake.fail(self.fake.add_run(code, self.month), "Download")
        self.finals(self.final(1, ago(days=40)))
        self.fake.requests.clear()
        self.rows()
        # the runs; then the branch, its commit and list of files (the confirming reader), and the index
        self.assertEqual(len(self.fake.requests), 5, [r.path for r in self.fake.requests])

    def test_reads_up_to_300_runs_of_the_last_30_days(self):
        oldest = self.fake.add_run("EAST", self.month, created_at=ago(days=20))
        for _ in range(120):
            self.fake.add_run("TV", self.month, created_at=ago(days=1))
        self.assertEqual(self.rows()["EAST"]["runId"], str(oldest))
        for _ in range(200):
            self.fake.add_run("TV", self.month, created_at=ago(days=1))
        self.fake.requests.clear()
        self.assertEqual(self.rows()["EAST"]["status"], "none")
        listed = [r.path for r in self.fake.requests if "/runs" in r.path]
        self.assertEqual(len(listed), 3)
        self.assertTrue(all("/actions/workflows/monthly-report.yml/runs?" in path for path in listed))

    def test_a_stored_index_that_cannot_be_read_is_503(self):
        self.fake.push({"finals/index.json": b'{"finals": [{}]}'}, "monthly-data")
        self.assertEqual(self.get()[0], 503)

    def test_an_index_with_two_current_finals_of_one_report_is_503(self):
        self.finals(self.final(1, ago(hours=2)), self.final(2, ago(hours=1), version="v2"))
        self.assertEqual(self.get()[0], 503)

    def test_one_stray_404_on_the_index_is_503_not_a_month_without_finals(self):
        self.finals(self.final(1, ago(hours=1)))
        self.fake.on_next("GET", "/contents/finals/index.json", lambda: self.fake.fail_next(1, 404))
        self.assertEqual(self.get()[0], 503)
        self.assertEqual(self.rows()["TV"]["status"], "final")


class Start(RunsTest):
    def test_starts_the_workflow_and_returns_its_progress(self):
        status, body = self.post()
        self.assertEqual(status, 200, body)
        (sent,) = self.dispatches()
        self.assertEqual(sent.body["ref"], "main")
        inputs = sent.body["inputs"]
        self.assertEqual((inputs["code"], inputs["month"]), ("TV", self.month))
        self.assertRegex(inputs["request_id"], r"^[0-9a-f]{16}$")
        (run_id,) = self.fake.runs
        busy = {"code": "TV", "name": "The Vista At Winter Park", "month": self.month, "id": str(run_id),
                "startedAt": self.fake.runs[run_id]["json"]["created_at"]}
        self.assertEqual(body, {"id": str(run_id), "code": "TV", "month": self.month, "status": "running",
                                "steps": [{"name": n, "state": "waiting"} for n in STEPS], "error": None,
                                "busy": busy})

    def test_a_second_start_returns_the_run_in_progress(self):
        first = self.post()[1]
        self.fake.step(int(first["id"]), "Download")
        second = self.post()[1]
        self.assertEqual(second["id"], first["id"])
        self.assertEqual([s["state"] for s in second["steps"]], ["done", "done", "running", "waiting", "waiting"])
        self.assertEqual(len(self.dispatches()), 1)

    def assertBusy(self, answer, run_id, code="TV", minutes=3):
        status, body = answer
        name = {"TV": "The Vista At Winter Park", "MOC": "The Morgan At Ocala Apartments"}[code]
        said = f"{datetime.date.fromisoformat(self.month + '-01'):%B %Y}"
        unit = "minute" if minutes == 1 else "minutes"
        self.assertEqual(status, 409, body)
        self.assertEqual(body, {
            "error": f"A report is being made right now: {name}, {said}. Try again in about {minutes} {unit}.",
            "busy": {"code": code, "name": name, "month": self.month, "id": str(run_id),
                     "startedAt": self.fake.runs[run_id]["json"]["created_at"]}})

    def test_only_one_report_is_made_at_a_time(self):
        first = int(self.post()[1]["id"])
        self.assertBusy(self.post("MOC"), first)
        self.assertBusy(self.post("TV", runs.month_choices(runs.today())[2]), first)
        self.assertEqual(len(self.dispatches()), 1)
        self.fake.finish(first)
        self.assertEqual(self.post("MOC")[0], 200)
        self.assertEqual(len(self.dispatches()), 2)

    def test_the_minutes_left_count_down_to_one(self):
        run = self.run_of()
        created = datetime.datetime.fromisoformat(self.fake.runs[run]["json"]["created_at"])
        for after, minutes in ((0, 3), (61, 2), (150, 1), (2600, 1)):
            with mock.patch.object(runs, "now", lambda: created + datetime.timedelta(seconds=after)):
                self.assertBusy(self.post("MOC"), run, minutes=minutes)

    def test_two_properties_started_at_once_make_one_report(self):
        made = []
        self.fake.on_next("POST", "/dispatches", lambda: made.append(self.run_of("MOC", "someone-else")))
        self.assertBusy(self.post(), made[0], code="MOC")
        self.assertEqual(self.fake.runs[max(self.fake.runs)]["json"]["conclusion"], "cancelled")
        self.assertEqual(len(self.dispatches()), 1)

    def test_a_cancel_that_fails_is_tried_once_more(self):
        made = []
        self.fake.on_next("POST", "/dispatches", lambda: made.append(self.run_of(request_id="someone-else")))
        self.fake.on_next("POST", "/cancel", self.fake.fail_next)
        status, body = self.post()
        self.assertEqual((status, body["id"]), (200, str(made[0])))
        self.assertEqual(self.fake.runs[max(self.fake.runs)]["json"]["conclusion"], "cancelled")

    def test_a_cancel_that_fails_twice_is_503(self):
        self.fake.on_next("POST", "/dispatches", lambda: self.run_of(request_id="someone-else"))
        self.fake.on_next("POST", "/cancel", self.fake.fail_next)
        self.fake.on_next("POST", "/cancel", self.fake.fail_next)
        self.assertEqual(self.post()[0], 503)

    def cancelled_by_GitHub(self, *also, times=1):
        """GitHub cancels our pending run before we see it, as it does when a later one queues."""
        def cancel():
            own = max(self.fake.runs)
            self.fake.cancel(own)
            for code in also:
                self.fake.add_run(code, self.month, "someone-else")
            if times > 1:
                self.cancelled_by_GitHub(times=times - 1)
        self.fake.on_next("POST", "/dispatches", lambda: self.fake.on_next("GET", "/runs", cancel))

    def test_our_run_cancelled_for_another_property_is_409(self):
        self.cancelled_by_GitHub("MOC")
        answer = self.post()
        self.assertBusy(answer, max(self.fake.runs), code="MOC")
        self.assertEqual(len(self.dispatches()), 1)

    def test_our_run_cancelled_for_the_same_report_follows_that_one(self):
        self.cancelled_by_GitHub("TV")
        status, body = self.post()
        self.assertEqual((status, body["id"], body["status"]), (200, str(max(self.fake.runs)), "running"))

    def test_our_run_cancelled_with_nothing_else_going_is_started_again(self):
        self.cancelled_by_GitHub()
        status, body = self.post()
        self.assertEqual((status, body["id"], body["status"]), (200, str(max(self.fake.runs)), "running"))
        self.assertEqual(len(self.dispatches()), 2)

    def test_it_is_started_again_only_once(self):
        self.cancelled_by_GitHub(times=2)
        status, body = self.post()
        self.assertEqual((status, body["status"]), (200, "failed"))
        self.assertEqual(len(self.dispatches()), 2)

    def test_a_start_before_the_first_is_listed_ends_up_on_the_first_run(self):
        self.fake.run_delay = 0.4
        answers = []
        threads = [threading.Thread(target=lambda: answers.append(self.post()[1])) for _ in range(2)]
        for thread in threads:
            thread.start()
            time.sleep(0.15)  # the second comes while the first still waits to be listed
        for thread in threads:
            thread.join()
        older, newer = sorted(self.fake.runs)
        self.assertEqual([a["id"] for a in answers], [str(older)] * 2)
        self.assertEqual(self.fake.runs[newer]["json"]["conclusion"], "cancelled")
        self.assertEqual(self.fake.runs[older]["json"]["status"], "queued")
        self.assertEqual((self.rows()["TV"]["runId"], self.rows()["TV"]["earlier"]), (str(older), []))

    def test_an_older_run_that_shows_up_late_wins(self):
        made = []
        self.fake.on_next("POST", "/dispatches", lambda: made.append(self.run_of(request_id="someone-else")))
        body = self.post()[1]
        self.assertEqual(body["id"], str(made[0]))
        own = max(self.fake.runs)
        self.assertEqual(self.fake.runs[own]["json"]["conclusion"], "cancelled")

    def test_a_run_that_cannot_be_cancelled_any_more_is_no_error(self):
        made = []
        self.fake.on_next("POST", "/dispatches", lambda: made.append(self.run_of(request_id="someone-else")))
        self.fake.on_next("POST", "/cancel", lambda: self.fake.cancel(max(self.fake.runs)))
        status, body = self.post()
        self.assertEqual((status, body["id"]), (200, str(made[0])))

    def test_a_run_GitHub_does_not_list_in_time_has_no_id(self):
        self.fake.run_delay = 60
        with mock.patch.object(runs, "WAIT", 0.2):
            status, body = self.post()
        self.assertEqual(status, 200)
        self.assertEqual(body, {"id": None, "code": "TV", "month": self.month, "status": "running",
                                "steps": [{"name": n, "state": "waiting"} for n in STEPS], "error": None,
                                "busy": None})

    def test_trouble_while_looking_for_the_new_run_is_tried_again(self):
        self.fake.on_next("POST", "/dispatches", lambda: self.fake.on_next("GET", "/runs", self.fake.fail_next))
        status, body = self.post()
        self.assertEqual(status, 200, body)
        self.assertIsNotNone(body["id"])

class Busy(RunsTest):
    def busy(self, query=""):
        status, body = self.get(query)
        self.assertEqual(status, 200, body)
        return body["busy"]

    def test_the_page_says_who_is_busy_in_any_month(self):
        self.assertIsNone(self.busy())
        earlier = runs.month_choices(runs.today())[5]
        run = self.fake.add_run("MOC", earlier)
        expected = {"code": "MOC", "name": "The Morgan At Ocala Apartments", "month": earlier, "id": str(run),
                    "startedAt": self.fake.runs[run]["json"]["created_at"]}
        self.assertEqual(self.busy(), expected)
        done = self.run_of()
        self.fake.finish(done)
        self.assertEqual(self.busy(f"?id={done}"), expected)
        self.fake.finish(run)
        self.assertIsNone(self.busy())
        self.assertIsNone(self.busy(f"?id={done}"))

    def test_a_run_that_waits_names_the_one_ahead_of_it(self):
        going = self.run_of("MOC", created_at=ago(hours=0.5))
        self.fake.step(going, "Download")
        waiting = self.run_of()
        self.fake.hold(waiting)
        self.assertEqual(self.busy(f"?id={waiting}")["id"], str(going))
        self.assertEqual(self.busy(f"?id={going}")["id"], str(going))


class Stale(RunsTest):
    """A run that is still not over after 75 minutes is taken for dead: it must not block the others."""

    def stale_run(self, code="MOC", status="queued", **age):
        run = self.run_of(code, created_at=ago(**(age or {"days": 20})))
        self.fake.runs[run]["json"]["status"] = status
        return run

    def cancels(self):
        return [r.path.rsplit("/", 2)[1:] for r in self.fake.requests if r.path.endswith("cancel")]

    def test_it_is_no_longer_busy_and_shows_as_failed(self):
        for status in ("queued", "pending", "waiting", "requested", "in_progress"):
            self.fake.runs.clear()
            run = self.stale_run(status=status, hours=76 / 60)
            body = self.get()[1]
            row = {r["code"]: r for r in body["rows"]}["MOC"]
            self.assertEqual((body["busy"], row["status"], row["runId"]), (None, "failed", str(run)), status)
            progress = self.progress(run)
            self.assertEqual((progress["status"], progress["busy"]), ("failed", None), status)
            self.assertEqual(progress["error"], {"step": "Sign in", "message": STOPPED, "asked": None, "got": None})

    def test_a_step_left_running_shows_as_failed(self):
        run = self.run_of(created_at=ago(hours=1.5))
        self.fake.step(run, "Download")
        self.assertEqual(self.states(run), ["done", "done", "failed", "waiting", "waiting"])

    def test_up_to_75_minutes_it_is_still_going(self):
        self.stale_run(hours=74 / 60)
        self.assertEqual(self.post()[0], 409)

    def test_a_run_started_again_counts_from_its_new_start(self):
        run = self.stale_run(status="in_progress", days=2)
        self.fake.runs[run]["json"]["run_started_at"] = ago(hours=1 / 60)
        body = self.get()[1]
        self.assertEqual((body["busy"]["id"], body["busy"]["startedAt"]),
                         (str(run), self.fake.runs[run]["json"]["run_started_at"]))
        status, refused = self.post()
        self.assertEqual(status, 409)
        self.assertIn("about 2 minutes.", refused["error"])  # one minute in, not two days

    def test_a_start_cancels_it_first(self):
        stale = self.stale_run()
        same = self.stale_run("TV", hours=2)
        status, body = self.post()
        self.assertEqual(status, 200, body)
        self.assertNotIn(body["id"], (str(stale), str(same)))
        for run in (stale, same):
            self.assertEqual(self.fake.runs[run]["json"]["conclusion"], "cancelled")
        posts = [r.path.rsplit("/", 1)[1] for r in self.fake.requests if r.method == "POST"]
        self.assertEqual(posts, ["cancel", "cancel", "dispatches"])

    def test_force_cancel_when_cancel_fails(self):
        stale = self.stale_run()
        self.fake.on_next("POST", "/cancel", self.fake.fail_next)
        self.assertEqual(self.post()[0], 200)
        self.assertEqual(self.cancels(), [[str(stale), "cancel"], [str(stale), "force-cancel"]])
        self.assertEqual(self.fake.runs[stale]["json"]["conclusion"], "cancelled")

    def test_a_run_that_cannot_be_cancelled_does_not_stop_the_start(self):
        self.stale_run()
        self.fake.on_next("POST", "/cancel", self.fake.fail_next)
        self.fake.on_next("POST", "/force-cancel", self.fake.fail_next)
        status, body = self.post()
        self.assertEqual((status, body["status"]), (200, "running"))
        self.assertEqual(len(self.dispatches()), 1)

    def test_nothing_is_cancelled_while_a_report_is_being_made(self):
        self.stale_run()
        going = self.run_of("AP")
        self.assertEqual(self.post()[0], 409)
        self.assertEqual(self.cancels(), [])
        self.assertEqual(self.fake.runs[going]["json"]["status"], "queued")


class Named(RunsTest):
    """A run started again can wait while a newer one is being made: the one being made is named."""

    def setUp(self):
        super().setUp()
        self.waiting = self.run_of("MOC", created_at=ago(hours=0.3))
        self.going = self.run_of("AP", created_at=ago(hours=0.1))
        self.fake.step(self.going, "Download")

    def test_busy_and_the_message_name_the_one_in_progress(self):
        self.assertEqual(self.get()[1]["busy"]["id"], str(self.going))
        self.assertEqual(self.progress(self.waiting)["busy"]["id"], str(self.going))
        status, body = self.post()
        self.assertEqual((status, body["busy"]["id"]), (409, str(self.going)))
        self.assertIn("Arbor Place Apartments", body["error"])

    def test_the_older_run_is_still_the_one_followed(self):
        status, body = self.post("MOC")
        self.assertEqual((status, body["id"], body["busy"]["id"]), (200, str(self.waiting), str(self.going)))


class NotOurs(RunsTest):
    """The repo is public: anyone can make a run that carries our title, but not from our main branch."""

    def test_only_a_run_started_by_hand_on_our_own_main_counts(self):
        for change in ({"event": "pull_request"}, {"event": "push"}, {"head_branch": "fork-branch"},
                       {"head_repository": {"full_name": "someone/sns-daily-report"}}, {"head_repository": None}):
            with self.subTest(change):
                self.fake.runs.clear()
                run = self.run_of()
                self.fake.attach_draft(run, {"report.html": b"<p>not ours", "meta.json": json.dumps(
                    {"code": "TV", "month": self.month, "run": str(run)}).encode()})
                self.fake.finish(run)
                self.fake.runs[run]["json"].update(change)
                self.assertEqual(self.rows()["TV"]["status"], "none")
                self.assertEqual(self.get(f"?id={run}")[0], 404)
                with self.assertRaises(runs.DraftExpired):
                    runs.read_draft(self.gh, str(run))
                self.fake.step(run, "Download")  # going, and still no reason to hold anyone up
                self.fake.runs[run]["json"].update(change)
                self.assertIsNone(self.get()[1]["busy"])
                self.assertEqual(self.post()[0], 200)


class Progress(RunsTest):
    def test_each_step_follows_GitHub(self):
        run = self.run_of()
        self.assertEqual(self.states(run), ["waiting"] * 5)  # no job yet
        self.fake.step(run, "Install dependencies")  # the machine is still being prepared
        self.assertEqual(self.states(run), ["waiting"] * 5)
        for at, name in enumerate(STEPS):
            self.fake.step(run, name)
            body = self.progress(run)
            self.assertEqual([s["name"] for s in body["steps"]], STEPS)
            self.assertEqual([s["state"] for s in body["steps"]],
                             ["done"] * at + ["running"] + ["waiting"] * (4 - at))
            self.assertEqual((body["status"], body["error"]), ("running", None))
        self.fake.finish(run)
        body = self.progress(run)
        self.assertEqual((body["id"], body["code"], body["month"]), (str(run), "TV", self.month))
        self.assertEqual((body["status"], body["error"]), ("draft", None))
        self.assertEqual([s["state"] for s in body["steps"]], ["done"] * 5)

    def test_a_failed_run_says_what_error_json_says(self):
        run = self.run_of()
        self.fake.fail(run, "Check files")
        error = {"step": "Check files", "message": "T12 is for another month", "asked": "2026-09", "got": "2026-08"}
        self.fake.attach_failure(run, error, screenshot=b"made-up picture")
        body = self.progress(run)
        self.assertEqual((body["status"], body["error"]), ("failed", error))
        self.assertEqual([s["state"] for s in body["steps"]], ["done", "done", "done", "failed", "waiting"])

    def test_without_that_file_the_run_stopped_unexpectedly(self):
        run = self.run_of()
        self.fake.fail(run, "Download")
        plain = {"step": "Download", "message": STOPPED, "asked": None, "got": None}
        self.assertEqual(self.progress(run)["error"], plain)
        for files in ({"other.txt": b""}, {"error.json": b"not json"}, {"error.json": b"[1]"},
                      {"error.json": b'{"step": "Download"}'}, {"error.json": b" " * 200_000},
                      {"error.json": b'{"step": "Download", "message": ""}'},
                      {"error.json": b'{"step": "Download", "message": "  "}'}):
            artifact = self.fake.attach(run, f"failure-{run}", files)
            self.assertEqual(self.progress(run)["error"], plain, str(files)[:40])
            del self.fake.artifacts[artifact]
        self.fake.expire(self.fake.attach_failure(run, {"step": "Download", "message": "m"}))
        self.assertEqual(self.progress(run)["error"], plain)

    def test_a_cancelled_run_that_never_had_a_job(self):
        run = self.run_of()
        self.fake.cancel(run)
        body = self.progress(run)
        self.assertEqual(body["status"], "failed")
        self.assertEqual(body["error"], {"step": "Sign in", "message": STOPPED, "asked": None, "got": None})

    def test_asks_for_the_failure_file_only_after_a_failure(self):
        run = self.run_of()
        self.fake.step(run, "Download")
        # while it runs: the run and its job; once it is over, also the list, for who is busy now
        for end, calls in ((lambda: None, 2), (lambda: self.fake.finish(run), 3)):
            end()
            self.fake.requests.clear()
            self.progress(run)
            self.assertEqual(len(self.fake.requests), calls, [r.path for r in self.fake.requests])

    def test_the_newest_of_several_failure_files_is_read(self):
        run = self.run_of()
        self.fake.fail(run, "Download")
        ids = [self.fake.attach_failure(run, {"step": "Download", "message": m}) for m in ("first", "again")]
        for order in (ids, ids[::-1]):
            self.fake.artifacts = {i: self.fake.artifacts[i] for i in order}
            self.assertEqual(self.progress(run)["error"]["message"], "again")

    def test_an_id_that_is_not_digits_or_not_ours(self):
        for run_id in ("", "abc", "1.5", "-1", "1/../2", "%D9%A1"):
            self.assertEqual(self.get(f"?id={run_id}")[0], 400, run_id)
        other = self.run_of()
        self.fake.runs[other]["json"]["display_title"] = "Sync Renewals"
        elsewhere = self.run_of()
        self.fake.runs[elsewhere]["json"]["path"] = ".github/workflows/other.yml"
        for run_id in (5, other, elsewhere):
            self.assertEqual(self.get(f"?id={run_id}"), (404, {"error": "There is no such report run"}), run_id)


class Draft(RunsTest):
    def setUp(self):
        super().setUp()
        self.run_id = self.run_of()
        self.fake.finish(self.run_id)

    def files(self, **meta):
        meta = {"code": "TV", "month": self.month, "run": str(self.run_id), **meta}
        files = {"report.html": b"<p>made up", "meta.json": json.dumps(meta).encode()}
        files.update({f"source/{kind}.xlsx": kind.encode() for kind in ("t12", "bv", "cfs", "dq")})
        return files

    def test_unpacks_only_what_a_draft_holds(self):
        extra = {"source/other.xlsx": b"x", "../report.html": b"x", "auth.json": b"x"}
        self.fake.attach_draft(self.run_id, {**self.files(), **extra})
        self.assertEqual(runs.read_draft(self.gh, str(self.run_id)), self.files())

    def test_with_a_ledger(self):
        files = {**self.files(), "source/gl.xlsx": b"gl"}
        self.fake.attach_draft(self.run_id, files)
        self.assertEqual(runs.read_draft(self.gh, self.run_id), files)

    def assertExpired(self, run_id=None):
        with self.assertRaises(runs.DraftExpired) as caught:
            runs.read_draft(self.gh, str(run_id or self.run_id))
        self.assertEqual((caught.exception.status, caught.exception.body), (410, {"error": EXPIRED}))

    def test_a_missing_expired_or_deleted_draft(self):
        self.assertExpired()  # no artifact
        artifact = self.fake.attach_draft(self.run_id, self.files())
        self.fake.expire(artifact)
        self.assertExpired()
        self.fake.artifacts[artifact]["expired"] = False
        self.fake.on_next("GET", f"/artifacts/{artifact}/zip", lambda: self.fake.artifacts[artifact].update(expired=True))
        self.assertExpired()  # between being listed and being fetched
        self.assertExpired(5)  # the run itself is gone

    def assertBroken(self, files):
        artifact = self.fake.attach_draft(self.run_id, files)
        with self.assertRaisesRegex(StorageError, "This draft could not be read"):
            runs.read_draft(self.gh, str(self.run_id))
        del self.fake.artifacts[artifact]

    def test_a_draft_of_something_else_or_damaged_is_refused(self):
        for meta in ({"code": "MOC"}, {"month": "2001-01"}, {"run": "1"}):
            self.assertBroken(self.files(**meta))
        self.assertBroken({**self.files(), "meta.json": b"[]"})
        self.assertBroken({name: data for name, data in self.files().items() if name != "report.html"})
        with mock.patch.object(runs, "MAX_DRAFT_FILE", 100):
            self.assertBroken({**self.files(), "report.html": b"x" * 101})
        with mock.patch.object(runs, "MAX_DRAFT", 150):
            self.assertBroken({**self.files(), "report.html": b"x" * 90, "source/t12.xlsx": b"x" * 90})
        artifact = self.fake.attach_draft(self.run_id, self.files())
        self.fake.artifacts[artifact]["zip"] = b"not a zip"
        with self.assertRaisesRegex(StorageError, "This draft could not be read"):
            runs.read_draft(self.gh, str(self.run_id))

    def test_the_newest_of_several_drafts_is_read(self):
        old = {**self.files(), "report.html": b"<p>first try"}
        ids = [self.fake.attach_draft(self.run_id, old), self.fake.attach_draft(self.run_id, self.files())]
        for order in (ids, ids[::-1]):
            self.fake.artifacts = {i: self.fake.artifacts[i] for i in order}
            self.assertEqual(runs.read_draft(self.gh, self.run_id), self.files())

    def zipped(self, artifact, files, method=zipfile.ZIP_DEFLATED, declared=None):
        """Put this zip in the artifact; declared replaces the true size of the files of that size."""
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", method) as archive:
            for name, data in files.items():
                archive.writestr(name, data)
        content = buffer.getvalue()
        for true, said in (declared or {}).items():
            content = content.replace(struct.pack("<I", true), struct.pack("<I", said))
        self.fake.artifacts[artifact]["zip"] = content

    def test_a_file_that_lies_about_its_size_cannot_fill_the_memory(self):
        size = 64 * 1024 * 1024
        artifact = self.fake.attach_draft(self.run_id, self.files())
        self.zipped(artifact, {**self.files(), "report.html": bytes(size)}, declared={size: 10})
        failure = self.fake.attach_failure(self.run_id, {})
        self.zipped(failure, {"error.json": bytes(size)}, declared={size: 10})
        tracemalloc.start()
        try:
            with mock.patch.object(runs, "MAX_DRAFT_FILE", 1024 * 1024):
                with self.assertRaisesRegex(StorageError, "This draft could not be read"):
                    runs.read_draft(self.gh, self.run_id)
            self.fake.fail(self.run_id, "Download")
            self.assertEqual(self.progress(self.run_id)["error"]["message"], STOPPED)
            self.assertLess(tracemalloc.get_traced_memory()[1], size // 4)
        finally:
            tracemalloc.stop()

    def test_only_plain_and_deflated_files_are_unpacked(self):
        artifact = self.fake.attach_draft(self.run_id, self.files())
        self.zipped(artifact, self.files(), zipfile.ZIP_DEFLATED)
        self.assertEqual(runs.read_draft(self.gh, self.run_id), self.files())
        for method in (zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA):
            self.zipped(artifact, self.files(), method)
            with self.assertRaisesRegex(StorageError, "This draft could not be read"):
                runs.read_draft(self.gh, self.run_id)

    def test_only_our_runs(self):
        with self.assertRaises(runs.HttpError) as caught:
            runs.read_draft(self.gh, "abc")
        self.assertEqual(caught.exception.status, 400)


if __name__ == "__main__":
    unittest.main()
