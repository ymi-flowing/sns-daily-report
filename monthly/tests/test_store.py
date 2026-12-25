"""The data branch, against the imitation of GitHub. All data is made up."""
from __future__ import annotations

import io
import json
import os
import re
import socket
import sys
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from monthly import github_store  # noqa: E402
from monthly.github_store import REPO, DataStore, GitHub, StorageError  # noqa: E402
from monthly.tests.fake_github import STEPS, WORKFLOW, FakeGitHub  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
BRANCH = "monthly-data"


class Case(unittest.TestCase):
    def setUp(self):
        self.fake = FakeGitHub()
        self.addCleanup(self.fake.close)
        self.gh = GitHub(self.fake.token, self.fake.url)
        self.store = DataStore(self.gh)

    def sent(self, method, part=""):
        return [r for r in self.fake.requests if r.method == method and part in r.path]


class CommitTest(Case):
    def setUp(self):
        super().setUp()
        self.fake.push({"notes/a.json": b'{"n": 1}', "old.bin": b"old"}, BRANCH)

    def test_several_files_land_in_one_commit(self):
        before = self.fake.head(BRANCH)
        sha = self.store.commit("Save two", lambda read: {"notes/b.json": b"b", "setup/eq file.xlsx": b"\x00\xff"})
        self.assertEqual(self.fake.head(BRANCH), sha)
        commit = self.fake.commits[sha]
        self.assertEqual(commit["parents"], [before])
        self.assertEqual(commit["message"], "Save two")
        self.assertEqual(commit["author"], {"name": "Monthly Reports", "email": "actions@github.com"})
        self.assertEqual(self.fake.files(BRANCH), {"notes/a.json": b'{"n": 1}', "old.bin": b"old",
                                                   "notes/b.json": b"b", "setup/eq file.xlsx": b"\x00\xff"})
        self.assertEqual(self.store.read("setup/eq file.xlsx"), b"\x00\xff")
        self.assertIs(self.sent("PATCH")[0].body["force"], False)

    def test_none_deletes_and_a_missing_file_is_not_an_error(self):
        self.store.commit("Delete", lambda read: {"old.bin": None, "never.bin": None})
        self.assertEqual(list(self.fake.files(BRANCH)), ["notes/a.json"])

    def test_nothing_to_change_makes_no_commit(self):
        head = self.fake.head(BRANCH)
        self.assertEqual(self.store.commit("Nothing", lambda read: {}), head)
        self.assertEqual(self.store.commit("Nothing", lambda read: {"never.bin": None}), head)
        self.assertEqual(self.fake.head(BRANCH), head)
        self.assertEqual(self.sent("PATCH") + self.sent("POST"), [])

    def test_a_commit_in_between_runs_the_change_again_on_fresh_content(self):
        self.fake.on_next("PATCH", "/git/refs/", lambda: self.fake.push({"notes/a.json": b'{"n": 5}'}, BRANCH))
        seen = []

        def add_one(read):
            seen.append(json.loads(read("notes/a.json"))["n"])
            return {"notes/a.json": json.dumps({"n": seen[-1] + 1}).encode(), "mine.txt": b"mine"}

        self.store.commit("Add one", add_one)
        self.assertEqual(seen, [1, 5])
        self.assertEqual(self.fake.files(BRANCH)["notes/a.json"], b'{"n": 6}')
        self.assertEqual(self.fake.files(BRANCH)["mine.txt"], b"mine")

    def test_five_collisions_give_up(self):
        calls = []

        def change(read):
            calls.append(1)
            self.fake.push({"other.txt": str(len(calls)).encode()}, BRANCH)
            return {"mine.txt": b"mine"}

        with self.assertRaisesRegex(StorageError, "^Could not reach storage$"):
            self.store.commit("Never", change)
        self.assertEqual(len(calls), 5)
        self.assertNotIn("mine.txt", self.fake.files(BRANCH))

    def test_an_error_from_the_change_is_passed_on(self):
        def change(read):
            raise KeyError("mine")

        with self.assertRaises(KeyError):
            self.store.commit("No", change)


class ReadTest(Case):
    def test_missing_branch_and_missing_file(self):
        self.assertIsNone(self.store.read("a.json"))
        self.assertEqual(self.store.read_json("a.json", {"d": 1}), {"d": 1})
        with self.assertRaisesRegex(StorageError, "^The data branch does not exist yet$"):
            self.store.commit("No", lambda read: {"a.json": b"{}"})
        self.assertIsNone(self.fake.head(BRANCH))
        self.fake.push({"a.json": b'{"x": 2}'}, BRANCH)
        self.assertEqual(self.store.read_json("a.json", None), {"x": 2})
        self.assertIsNone(self.store.read("b.json"))

    def test_reads_stay_at_one_commit_until_commit_or_refresh(self):
        self.fake.push({"a": b"1", "b": b"1"}, BRANCH)
        self.assertEqual(self.store.read("a"), b"1")
        self.fake.push({"a": b"2", "b": b"2"}, BRANCH)
        self.assertEqual(self.store.read("b"), b"1")
        self.assertEqual(len(self.sent("GET", "/git/ref/")), 1)
        self.store.refresh()
        self.assertEqual(self.store.read("b"), b"2")
        self.fake.push({"a": b"3"}, BRANCH)
        self.store.commit("Mine", lambda read: {"c": b"c"})
        self.assertEqual((self.store.read("a"), self.store.read("c")), (b"3", b"c"))

    def test_a_file_over_one_megabyte_comes_whole(self):
        big = os.urandom(1_500_000)
        self.fake.push({"setup/big.bin": big}, BRANCH)
        self.assertEqual(self.store.read("setup/big.bin"), big)


class FalseMissingTest(Case):
    """A 404 for a file that is there must never let a change start from nothing."""

    def setUp(self):
        super().setUp()
        self.fake.push({"notes/a.json": b'{"n": 1}'}, BRANCH)

    def lose_the_next_read(self):
        self.fake.on_next("GET", "/contents/", lambda: self.fake.fail_next(1, 404))

    def test_the_change_is_stopped_and_nothing_is_written(self):
        head = self.fake.head(BRANCH)
        self.lose_the_next_read()
        with self.assertRaises(StorageError) as caught:
            self.store.commit("No", lambda read: {"notes/a.json": read("notes/a.json") or b"{}"})
        self.assertIsNone(caught.exception.status)
        self.assertEqual(self.fake.head(BRANCH), head)

    def test_a_deletion_is_not_skipped_either(self):
        self.lose_the_next_read()
        with self.assertRaises(StorageError):
            self.store.commit("No", lambda read: {"notes/a.json": None})
        self.assertIn("notes/a.json", self.fake.files(BRANCH))

    def test_files_that_really_are_missing_cost_one_tree_read(self):
        def change(read):
            self.assertEqual((read("new/a"), read("new/b"), read("new/c")), (None, None, None))
            return {"new/a": b"a", "gone": None}

        self.store.commit("New", change)
        self.assertEqual(self.fake.files(BRANCH)["new/a"], b"a")
        self.assertEqual(len(self.sent("GET", "/git/trees/")), 1)

    def test_no_tree_read_when_every_file_is_found(self):
        self.store.commit("Same", lambda read: {"notes/a.json": read("notes/a.json") + b" "})
        self.assertEqual(self.sent("GET", "/git/trees/"), [])

    def test_a_shortened_tree_cannot_say_a_file_is_missing(self):
        self.fake.truncate_trees = True
        with self.assertRaises(StorageError):
            self.store.commit("No", lambda read: {"new": read("new") or b"x"})
        self.assertNotIn("new", self.fake.files(BRANCH))


class OddAnswerTest(Case):
    def assert_plain(self, call):
        with self.assertRaises(StorageError) as caught:
            call()
        self.assertEqual(str(caught.exception), "Could not reach storage")
        self.assertTrue(caught.exception.__suppress_context__)

    def test_a_damaged_json_file(self):
        self.fake.push({"a.json": b'{"made up', "b.json": b"\xff\xfe\x00"}, BRANCH)
        self.assert_plain(lambda: self.store.read_json("a.json", {}))
        self.assert_plain(lambda: self.store.read_json("b.json", {}))

    def test_an_answer_of_another_shape(self):
        for answer in (None, {}, [], "text", {"object": None}, {"object": {"sha": 5}}):
            with patch.object(self.gh, "request", return_value=answer):
                self.assert_plain(lambda: DataStore(self.gh).read("a"))
                self.assert_plain(lambda: DataStore(self.gh).commit("No", lambda read: {"a": b"a"}))


class BranchTest(Case):
    def test_ensure_branch_starts_a_branch_of_its_own_once(self):
        self.store.ensure_branch()
        head = self.fake.head(BRANCH)
        self.assertEqual(self.fake.commits[head]["parents"], [])
        files = self.fake.files(BRANCH)
        self.assertEqual(sorted(files), ["README.md", "vercel.json"])
        self.assertEqual(json.loads(files["vercel.json"]), {"git": {"deploymentEnabled": False}})
        writes = len(self.sent("POST"))
        self.store.ensure_branch()
        self.assertEqual((self.fake.head(BRANCH), len(self.sent("POST"))), (head, writes))


class ErrorTest(Case):
    def assert_storage_error(self, status, call):
        with self.assertRaises(StorageError) as caught:
            call()
        self.assertEqual(str(caught.exception), "Could not reach storage")
        self.assertEqual(caught.exception.status, status)
        self.assertIsNone(caught.exception.__cause__)
        self.assertTrue(caught.exception.__suppress_context__)

    def get(self, gh=None):
        return (gh or self.gh).request("GET", f"/repos/{REPO}/git/ref/heads/main")

    def test_an_unreachable_server(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        gh = GitHub("made-up", f"http://127.0.0.1:{port}")
        with patch.object(github_store, "TIMEOUT", 0.2), patch.object(github_store, "RAW_TIMEOUT", 0.2):
            self.assert_storage_error(None, lambda: self.get(gh))
            self.assert_storage_error(None, lambda: DataStore(gh).read("a"))

    def test_a_server_that_takes_too_long(self):
        self.fake.delay = 0.5
        with patch.object(github_store, "TIMEOUT", 0.1):
            self.assert_storage_error(None, self.get)

    def test_answers_that_are_errors(self):
        for status in (500, 502, 401, 403, 404, 409, 422):
            self.fake.fail_next(1, status)
            self.assert_storage_error(status, self.get)
        self.assert_storage_error(401, lambda: self.get(GitHub("wrong", self.fake.url)))

    def test_a_failed_read_is_not_a_missing_file(self):
        self.fake.push({"a": b"1"}, BRANCH)
        self.fake.fail_next(1, 500)
        self.assert_storage_error(500, lambda: self.store.read("a"))
        self.assertEqual(self.store.read("a"), b"1")
        self.fake.fail_next(1, 500)
        self.assert_storage_error(500, lambda: self.store.read("a"))


class AddressTest(Case):
    def test_the_address_is_read_when_the_object_is_made(self):
        self.fake.push({"a": b"1"}, BRANCH)
        with patch.dict(os.environ, {"GITHUB_API_URL": self.fake.url}):
            gh = GitHub(self.fake.token)
        self.assertEqual(DataStore(gh).read("a"), b"1")
        with patch.dict(os.environ, clear=True):
            self.assertEqual(GitHub("made-up").api, "https://api.github.com")

    def test_the_token_is_not_sent_to_another_host(self):
        run = self.fake.add_run("49thStr", "2026-09")
        artifact = self.fake.attach_draft(run, {"report.html": b"<p>made up</p>"})
        data = self.gh.request("GET", f"/repos/{REPO}/actions/artifacts/{artifact}/zip", raw=True)
        self.assertEqual(zipfile.ZipFile(io.BytesIO(data)).read("report.html"), b"<p>made up</p>")
        first, second = self.fake.requests[-2:]
        self.assertEqual((first.auth, second.auth), (True, False))
        self.assertNotEqual(first.port, second.port)

    def test_the_token_is_kept_on_the_same_host(self):
        self.fake.push({"a": b"1"}, BRANCH)
        self.fake.moved["/old"] = f"/repos/{REPO}/git/ref/heads/{BRANCH}"
        self.assertEqual(self.gh.request("GET", "/old")["object"]["sha"], self.fake.head(BRANCH))
        self.assertTrue(self.fake.requests[-1].auth)


class FakeGitTest(Case):
    def test_paths_github_refuses(self):
        def tree(*paths, base=None):
            body = {"tree": [{"path": p, "mode": "100644", "type": "blob", "content": "x"} for p in paths]}
            if base:
                body["base_tree"] = base
            return self.gh.request("POST", f"/repos/{REPO}/git/trees", body)["sha"]

        for paths in (["/a"], ["a/../b"], ["./a"], ["a//b"], ["a/"], [""], ["a", "a/b"]):
            with self.assertRaises(StorageError, msg=paths) as caught:
                tree(*paths)
            self.assertEqual(caught.exception.status, 422)
        with self.assertRaises(StorageError):
            tree("a/b", base=tree("a"))
        tree("a.b/..c", "a-b")


class FakeRunsTest(Case):
    """What later tests lean on: a run from its start to its files."""

    RUNS = f"/repos/{REPO}/actions/workflows/{WORKFLOW}/runs"

    def test_its_steps_are_those_of_the_workflow(self):
        text = (ROOT / ".github" / "workflows" / WORKFLOW).read_text(encoding="utf-8")
        self.assertEqual(STEPS, tuple(re.findall(r"^      - name: (.+)$", text, re.M)))

    def test_the_list_of_runs_is_filtered_and_paged(self):
        old = self.fake.add_run("TV", "2026-08", created_at="2026-11-01T10:00:00Z")
        new = self.fake.add_run("TV", "2026-09", created_at="2026-12-02T10:00:00Z")
        self.fake.finish(old)

        def ids(query):
            return [r["id"] for r in self.gh.request("GET", f"{self.RUNS}?{query}")["workflow_runs"]]

        for query, expected in (("status=completed", [old]), ("status=success", [old]), ("status=queued", [new]),
                                ("event=workflow_dispatch&branch=main", [new, old]), ("event=push", []),
                                ("branch=other", []), ("created=>=2026-12-01", [new]), ("created=<2026-12-01", [old]),
                                ("created=2026-11-01..2026-12-02", [new, old]), ("created=2026-11-01", [old])):
            self.assertEqual(ids(query), expected, query)
        for query in ("actor=someone", "created=last-week", "head_sha=abc"):
            with self.assertRaises(StorageError, msg=query) as caught:
                ids(query)
            self.assertEqual(caught.exception.status, 422)
        for _ in range(101):
            self.fake.add_run("TV", "2026-09")
        self.assertEqual(len(ids("per_page=500")), 100)

    def test_a_started_run_appears_later_and_moves_through_its_steps(self):
        self.fake.run_delay = 0.2
        answer = self.gh.request("POST", f"/repos/{REPO}/actions/workflows/{WORKFLOW}/dispatches",
                                 {"ref": "main", "inputs": {"code": "TV", "month": "2026-09", "request_id": "r1"}})
        self.assertIsNone(answer)
        self.assertEqual(self.gh.request("GET", self.RUNS)["workflow_runs"], [])
        time.sleep(0.25)
        run = self.gh.request("GET", self.RUNS)["workflow_runs"][0]
        self.assertEqual((run["display_title"], run["status"], run["conclusion"]), ("monthly TV 2026-09 r1", "queued", None))
        self.assertEqual((run["run_attempt"], run["run_started_at"]), (1, run["created_at"]))
        no_jobs = {"total_count": 0, "jobs": []}
        jobs_path = f"/repos/{REPO}/actions/runs/{run['id']}/jobs"
        self.assertEqual(self.gh.request("GET", jobs_path), no_jobs)
        self.fake.hold(run["id"])
        self.assertEqual(self.gh.request("GET", self.RUNS)["workflow_runs"][0]["status"], "pending")
        self.assertEqual(self.gh.request("GET", jobs_path), no_jobs)

        def steps():
            jobs = self.gh.request("GET", f"/repos/{REPO}/actions/runs/{run['id']}/jobs")["jobs"]
            return {s["name"]: (s["status"], s["conclusion"]) for s in jobs[0]["steps"]}

        self.fake.step(run["id"], "Download")
        self.assertEqual(steps()["Sign in"], ("completed", "success"))
        self.assertEqual(steps()["Download"], ("in_progress", None))
        self.assertEqual(steps()["Build report"], ("queued", None))
        self.fake.fail(run["id"], "Download")
        self.assertEqual(steps()["Download"], ("completed", "failure"))
        self.assertEqual(steps()["Build report"], ("completed", "skipped"))
        artifact = self.fake.attach_failure(run["id"], {"step": "Download"})
        listed = self.gh.request("GET", f"/repos/{REPO}/actions/runs/{run['id']}/artifacts")["artifacts"]
        self.assertEqual([(a["id"], a["name"], a["expired"]) for a in listed], [(artifact, f"failure-{run['id']}", False)])
        self.fake.expire(artifact)
        with self.assertRaises(StorageError) as caught:
            self.gh.request("GET", f"/repos/{REPO}/actions/artifacts/{artifact}/zip", raw=True)
        self.assertEqual(caught.exception.status, 410)


if __name__ == "__main__":
    unittest.main()
