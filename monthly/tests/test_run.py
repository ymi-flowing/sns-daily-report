"""The command line of a run, without a browser: check, build, the failures, and the workflow file.

The steps that need ResMan's imitation are in browser/test_run_commands.py. All data is made up.
"""
from __future__ import annotations

import contextlib
import datetime
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from monthly import build_report, run  # noqa: E402
from monthly.build_report import key_figures, read_xlsx  # noqa: E402
from monthly.properties import load_properties  # noqa: E402
from monthly.tests.browser import samples  # noqa: E402

PROP = load_properties()["49thStr"]
ROOT = Path(__file__).resolve().parents[2]
ADDRESS = "https://sns.myresman.com/Documents/DownloadFolder?objectID=made-up"


def hide_a_sheet(path: Path) -> None:
    wb = openpyxl.load_workbook(path)
    wb.create_sheet("Old").sheet_state = "hidden"
    wb.save(path)


class StoppedTest(unittest.TestCase):
    """The command for a run that stopped without saying why. It must work when the install failed."""

    BLOCKED = ("import runpy, sys; sys.modules.update(dict.fromkeys(['playwright', 'openpyxl', 'tzdata'])); "
               "runpy.run_module('monthly.stopped', run_name='__main__')")

    def setUp(self):
        self.work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.work)

    def stopped(self, *outcomes):
        env = {**os.environ, "MONTHLY_WORK": str(self.work)}
        env.update(zip(("OUTCOME_SIGNIN", "OUTCOME_BATCH", "OUTCOME_DOWNLOAD", "OUTCOME_CHECK", "OUTCOME_BUILD"), outcomes))
        done = subprocess.run([sys.executable, "-c", self.BLOCKED], cwd=ROOT, env=env, capture_output=True,
                              encoding="utf-8", timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads((self.work / "failure" / "error.json").read_text(encoding="utf-8"))

    def test_the_step_that_did_not_succeed_is_named(self):
        ok = "success"
        cases = [(["skipped"] * 5, "Sign in"), ([""] * 5, "Sign in"),
                 ([ok, "failure", "skipped", "skipped", "skipped"], "Run reports in ResMan"),
                 ([ok, ok, "cancelled", "skipped", "skipped"], "Download"),
                 ([ok, ok, ok, "skipped", "skipped"], "Check files"),
                 ([ok] * 5, "Build report")]
        for outcomes, step in cases:
            with self.subTest(outcomes=outcomes):
                self.assertEqual(self.stopped(*outcomes), {
                    "step": step, "message": "The run stopped before it finished", "asked": None, "got": None})
                shutil.rmtree(self.work / "failure")

    def test_a_reason_already_written_is_kept(self):
        (self.work / "failure").mkdir()
        (self.work / "failure" / "error.json").write_text('{"step": "Download"}', encoding="utf-8")
        self.assertEqual(self.stopped("failure"), {"step": "Download"})


class RequirementsTest(unittest.TestCase):
    """What is installed next to the ResMan password is pinned to the exact file."""

    def test_every_package_has_a_version_and_a_hash(self):
        text = (ROOT / "monthly" / "requirements-run.txt").read_text(encoding="utf-8")
        entries = [line for line in text.replace("\\\n", " ").splitlines() if line and not line.startswith(("#", "--"))]
        names = []
        for entry in entries:
            self.assertRegex(entry, r"^[a-z_-]+==[0-9.]+( +--hash=sha256:[0-9a-f]{64})+$")
            names.append(entry.split("==")[0])
        self.assertEqual(sorted(names), ["et-xmlfile", "greenlet", "openpyxl", "playwright", "pyee",
                                         "typing-extensions", "tzdata"])
        self.assertIn("\n--only-binary :all:\n", text)


class GeneratedTimeTest(unittest.TestCase):
    def test_the_time_a_report_was_made_is_new_york_time(self):
        class Noon(datetime.datetime):
            @classmethod
            def now(cls, tz=None):
                noon = datetime.datetime(2026, 1, 15, 12, tzinfo=datetime.timezone.utc)
                return noon.astimezone(tz) if tz else noon.replace(tzinfo=None)

        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        files = samples.make_reports(folder, PROP.name)
        fake = SimpleNamespace(datetime=Noon, date=datetime.date, time=datetime.time)
        with patch.object(build_report, "dt", fake):
            build_report.build([str(files["bv"])], str(folder / "r.html"), quiet=True)
        self.assertIn('"generated":"2026-01-15 07:00"', (folder / "r.html").read_text(encoding="utf-8"))


class CommandTest(unittest.TestCase):
    """A work folder as it is after the download step. No browser may start."""

    def setUp(self):
        self.work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.work)
        self.env = {"MONTHLY_CODE": "49thStr", "MONTHLY_MONTH": samples.MONTH, "MONTHLY_WORK": str(self.work),
                    "MONTHLY_RUN": "4242"}
        patcher = patch.object(run, "open_browser", side_effect=AssertionError("a browser was started"))
        self.browser = patcher.start()
        self.addCleanup(patcher.stop)

    def downloaded(self):
        files = samples.make_reports(self.work / "source", PROP.name)
        state = {"code": "49thStr", "month": samples.MONTH, "dq_month": "2026-10", "address": ADDRESS, "warnings": []}
        (self.work / "run.json").write_text(json.dumps(state), encoding="utf-8")
        (self.work / "auth.json").write_text('{"cookies": []}', encoding="utf-8")
        return files

    def command(self, name, **env):
        """Exit code and everything printed."""
        said = io.StringIO()
        with patch.dict(os.environ, {**self.env, **env}), contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            code = run.main([name])
        self.said = said.getvalue()
        return code

    def json(self, name):
        return json.loads((self.work / name).read_text(encoding="utf-8"))

    def names(self, folder):
        return sorted(p.relative_to(self.work / folder).as_posix() for p in (self.work / folder).rglob("*") if p.is_file())

    def assert_quiet(self):
        self.assertNotRegex(self.said, r"\d{5}|Example Resident|http|@")

    def test_check_and_build_write_the_draft(self):
        files = self.downloaded()
        rows = {kind: read_xlsx(path)["sheets"][0]["rows"] for kind, path in files.items()}
        self.assertEqual(self.command("check"), 0, self.said)
        self.assert_quiet()
        self.assertEqual(self.command("build"), 0, self.said)
        self.assert_quiet()

        self.assertEqual(self.names("draft"), ["meta.json", "report.html", "source/bv.xlsx", "source/cfs.xlsx",
                                               "source/dq.xlsx", "source/gl.xlsx", "source/t12.xlsx"])
        meta = self.json("draft/meta.json")
        self.assertRegex(meta.pop("built_at"), r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        t12, dq = key_figures("t12", rows["t12"]), key_figures("dq", rows["dq"])
        self.assertEqual(meta, {
            "code": "49thStr", "month": samples.MONTH, "run": "4242", "warnings": [],
            "figures": {"noi": t12["net_operating_income"], "net_income": t12["net_income"],
                        "occupancy": t12["occupancy"], "delinquency": dq["total"]},
            "capex": {c: float(m) for c, _, m, _ in samples.INVESTING}})
        self.assertIsNotNone(meta["figures"]["occupancy"])

        page = (self.work / "draft" / "report.html").read_text(encoding="utf-8")
        state = json.loads(re.search(r'<script id="report-state" type="application/json">(.*?)</script>', page, re.S)[1])
        self.assertEqual(state, {
            "mode": "view",
            "property": {"code": "49thStr", "name": PROP.name, "region": PROP.region, "eqName": PROP.eq_name,
                         "capexColumn": PROP.capex_column},
            "month": samples.MONTH, "run": "4242", "warnings": [], "notes": {}, "settings": {}, "capexHistory": {},
            "eq": None, "capex": None})
        self.assertFalse((self.work / "failure").exists())

    def test_a_missing_general_ledger_is_a_warning(self):
        self.downloaded()["gl"].unlink()
        self.assertEqual(self.command("check"), 0, self.said)
        self.assertEqual(self.command("build"), 0, self.said)
        warnings = self.json("draft/meta.json")["warnings"]
        self.assertEqual(warnings, ["The General Ledger was not downloaded, so the report has no ledger notes."])
        self.assertNotIn("source/gl.xlsx", self.names("draft"))

    def test_a_wrong_general_ledger_is_left_out_of_the_draft(self):
        files = self.downloaded()
        shutil.copy(files["t12"], files["gl"])
        self.assertEqual(self.command("check"), 0, self.said)
        self.assertEqual(self.command("build"), 0, self.said)
        self.assertEqual(len(self.json("draft/meta.json")["warnings"]), 1)
        self.assertNotIn("source/gl.xlsx", self.names("draft"))

    def test_a_wrong_report_says_which_and_what_was_asked(self):
        files = self.downloaded()
        samples.cash_flow(files["cfs"], PROP.name, "2026-08")
        self.assertEqual(self.command("check"), 1)
        self.assertEqual(self.json("failure/error.json"), {
            "step": "Check files", "message": "Cash Flow Statement is for another month",
            "asked": "2026-09", "got": "2026-08"})
        self.assertEqual(self.said.strip().splitlines()[-1], "Cash Flow Statement is for another month")
        self.assert_quiet()

    def test_each_kind_of_wrong_report_has_its_own_sentence(self):
        cases = {
            "Budget Variance was not in the ResMan download": lambda files: files["bv"].unlink(),
            "Budget Variance could not be opened": lambda files: files["bv"].write_bytes(b"not a workbook"),
            "Budget Variance is for another property": lambda files: samples.budget(files["bv"], "Somewhere Else"),
            "Budget Variance is not the right report": lambda files: shutil.copy(files["t12"], files["bv"]),
            "Budget Variance has a hidden sheet": lambda files: hide_a_sheet(files["bv"]),
        }
        for message, break_it in cases.items():
            with self.subTest(message):
                break_it(self.downloaded())
                self.assertEqual(self.command("check"), 1)
                self.assertEqual(self.json("failure/error.json")["message"], message)

    def test_an_unexpected_error_shows_only_its_type(self):
        self.downloaded()
        with patch.object(run, "check_files", side_effect=ValueError("123456 Example Resident")):
            self.assertEqual(self.command("check"), 1)
        self.assertEqual(self.json("failure/error.json"), {
            "step": "Check files", "message": "Something went wrong in this step", "asked": None, "got": None})
        lines = self.said.splitlines()[1:]
        self.assertEqual(lines[0], "Something went wrong in this step (ValueError)")
        self.assertRegex(lines[1], r"^ValueError in \w+, line \d+ of run\.py$")
        self.assertEqual(len(lines), 2)
        self.assert_quiet()

    def test_a_run_that_is_interrupted_says_so_without_a_traceback(self):
        """A time limit or a cancel reaches the step as KeyboardInterrupt."""
        self.downloaded()
        with patch.object(run, "check_files", side_effect=KeyboardInterrupt("123456 Example Resident")):
            self.assertEqual(self.command("check"), 1)
        self.assertEqual(self.json("failure/error.json"), {
            "step": "Check files", "message": "The run stopped before it finished", "asked": None, "got": None})
        self.assertEqual(self.said.splitlines()[1:], ["The run stopped before it finished"])

    def test_a_real_interrupt_ends_even_if_closing_the_browser_would_never_return(self):
        """Once Ctrl+C has hit Playwright, closing the browser hangs: nothing may wait for the step to unwind."""
        self.downloaded()
        script = ("import signal, sys, time\n"
                  "from monthly import run\n"
                  "def check(*args):\n"
                  "    try:\n"
                  "        signal.raise_signal(signal.SIGINT)\n"
                  "    finally:\n"
                  "        time.sleep(120)\n"
                  "run.check_files = check\n"
                  "sys.exit(run.main(['check']))\n")
        done = subprocess.run([sys.executable, "-c", script], cwd=ROOT, env={**os.environ, **self.env},
                              capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual((done.returncode, done.stderr), (1, ""))
        self.assertEqual(done.stdout.splitlines(), ["Checking the files", "The run stopped before it finished"])
        self.assertEqual(self.json("failure/error.json"), {
            "step": "Check files", "message": "The run stopped before it finished", "asked": None, "got": None})

    def test_a_build_that_exits_is_a_failure_like_any_other(self):
        self.downloaded()
        with patch.object(run, "build", side_effect=SystemExit("123456")):
            self.assertEqual(self.command("build"), 1)
        self.assertEqual(self.json("failure/error.json")["step"], "Build report")
        self.assert_quiet()

    def test_wrong_input_stops_before_any_browser(self):
        cases = [("MONTHLY_CODE", "nowhere", "There is no property with this code"),
                 ("MONTHLY_MONTH", "2026-9", "The month must be written like 2026-01"),
                 ("MONTHLY_MONTH", "2026-13", "The month must be written like 2026-01"),
                 ("MONTHLY_MONTH", "2026-09-01", "The month must be written like 2026-01"),
                 ("MONTHLY_MONTH", "", "The month must be written like 2026-01"),
                 ("MONTHLY_MONTH", "2099-01", "This month has not started yet")]
        login = {"RESMAN_USER": "made-up-user", "RESMAN_PASS": "made-up-password"}
        for name, value, message in cases:
            with self.subTest(name=name, value=value):
                self.assertEqual(self.command("signin", **{name: value}, **login), 1)
                self.assertEqual(self.json("failure/error.json"),
                                 {"step": "Sign in", "message": message, "asked": None, "got": None})
        self.browser.assert_not_called()

    def test_without_a_sign_in_no_browser_starts(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("RESMAN_USER", None)
            os.environ.pop("RESMAN_PASS", None)
            self.assertEqual(self.command("signin"), 1)
        self.assertEqual(self.json("failure/error.json")["message"], "The ResMan sign-in is not set up")
        self.browser.assert_not_called()

    def test_the_test_addresses_can_only_be_on_this_computer(self):
        login = {"RESMAN_USER": "made-up-user", "RESMAN_PASS": "made-up-password"}
        with patch.object(run.dl, "AUTH_URL", run.dl.AUTH_URL):
            self.assertEqual(self.command("signin", MONTHLY_TEST_RESMAN_AUTH="https://elsewhere.test", **login), 1)
            self.assertEqual(run.dl.AUTH_URL, "https://sns.auth.myresman.com")
        self.browser.assert_not_called()


class WorkflowTest(unittest.TestCase):
    """Rules of the workflow file, read as text (PyYAML is not installed)."""

    @classmethod
    def setUpClass(cls):
        cls.text = (ROOT / ".github" / "workflows" / "monthly-report.yml").read_text(encoding="utf-8")
        steps = cls.text.split("\n    steps:\n")[1]
        cls.head = cls.text.split("\n    steps:\n")[0]
        cls.steps = {block.splitlines()[0].removeprefix("name: "): block
                     for block in re.split(r"^      - ", steps, flags=re.M)[1:]}

    def test_the_steps_are_the_ones_the_app_reads(self):
        names = list(self.steps)
        commands = {"Sign in": "signin", "Run reports in ResMan": "batch", "Download": "download",
                    "Check files": "check", "Build report": "build"}
        self.assertEqual([n for n in names if n in commands], list(commands))
        for name, command in commands.items():
            self.assertIn(f"run: python -m monthly.run {command}\n", self.steps[name])
            self.assertEqual(run.STEPS[command][0], name)

    def test_start_name_limits_and_rights(self):
        for line in ('name: Monthly Report', 'run-name: monthly ${{ inputs.code }} ${{ inputs.month }} ${{ inputs.request_id }}',
                     "  workflow_dispatch:", "permissions:\n  contents: read\n",
                     "\nconcurrency:\n  group: monthly-report\n  cancel-in-progress: false\n",
                     "container: mcr.microsoft.com/playwright/python:v1.62.0-noble@sha256:aa81288e738725378becba5b3e06cb0f3a7f012a610e87e8d767a090ea3f740d\n",
                     "    timeout-minutes: 30",
                     "MONTHLY_RUN: ${{ github.run_id }}"):
            self.assertIn(line, self.text)
        for trigger in ("push:", "schedule:", "pull_request"):
            self.assertNotIn(trigger, self.text)
        for name in ("code", "month", "request_id"):
            self.assertRegex(self.text, rf"\n      {name}:\n")
        self.assertIn("persist-credentials: false", self.text)
        self.assertIn("run: pip install --require-hashes -r monthly/requirements-run.txt\n", self.text)
        self.assertEqual(self.text.count("pip install"), 1)

    def test_the_sign_in_reaches_only_the_sign_in_step(self):
        self.assertNotIn("secrets.", self.head)
        with_secrets = [name for name, block in self.steps.items() if "secrets." in block]
        self.assertEqual(with_secrets, ["Sign in"])
        self.assertEqual(self.text.count("secrets."), 2)

    def test_inputs_are_never_inside_a_shell_line(self):
        for block in self.steps.values():
            for line in block.split("run:")[1:]:
                self.assertNotIn("${{", line.split("\n      ")[0])
        self.assertNotIn("run: |", self.text)

    def test_actions_are_pinned_to_a_commit(self):
        used = re.findall(r"uses: (\S+)( +# v\S+)?", self.text)
        self.assertEqual(len(used), 3)
        for action, version in used:
            self.assertRegex(action, r"^actions/[a-z-]+@[0-9a-f]{40}$")
            self.assertTrue(version)

    def test_the_resman_steps_stop_before_the_job_does(self):
        limit = lambda block: int(re.search(r"\n        timeout-minutes: (\d+)", block)[1])
        limits = {name: limit(self.steps[name]) for name in ("Sign in", "Run reports in ResMan", "Download")}
        self.assertGreaterEqual(limits["Run reports in ResMan"], 14)  # two tries of 6 minutes and the form
        self.assertLess(sum(limits.values()), int(re.search(r"\n    timeout-minutes: (\d+)", self.head)[1]))

    def test_only_the_draft_and_the_failure_are_uploaded(self):
        uploads = [block for block in self.steps.values() if "upload-artifact" in block]
        self.assertEqual(len(uploads), 2)
        draft, failure = uploads
        for line in ("name: draft-${{ inputs.code }}-${{ inputs.month }}-${{ github.run_id }}",
                     "path: monthly-work/draft/", "retention-days: 30", "if-no-files-found: error"):
            self.assertIn(line, draft)
        self.assertNotIn("if: ", draft)
        for line in ("if: failure() || cancelled()", "name: failure-${{ github.run_id }}", "path: monthly-work/failure/",
                     "retention-days: 7", "if-no-files-found: error"):
            self.assertIn(line, failure)

    def test_a_run_that_stops_says_why_and_the_session_goes_first(self):
        names = list(self.steps)
        order = ["Build report", "Remove the session", "Keep the draft", "Note why it stopped", "Keep what went wrong"]
        self.assertEqual(names[names.index("Build report"):], order)
        clean = self.steps["Remove the session"]
        self.assertIn("if: always()", clean)
        self.assertIn("run: rm -f monthly-work/auth.json monthly-work/run.json", clean)
        note = self.steps["Note why it stopped"]
        self.assertIn("if: failure() || cancelled()", note)
        self.assertIn("run: python -m monthly.stopped\n", note)
        for command in ("signin", "batch", "download", "check", "build"):
            self.assertIn(f"\n        id: {command}\n", self.steps[run.STEPS[command][0]])
            self.assertIn(f"OUTCOME_{command.upper()}: ${{{{ steps.{command}.outcome }}}}", note)

    def test_a_run_by_hand_leaves_nothing_to_commit(self):
        self.assertIn("\n/monthly-work/\n", (ROOT / ".gitignore").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
