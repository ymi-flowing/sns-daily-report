"""The five commands of a run against the local imitation of ResMan, each as its own process."""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import Page

from monthly import download_reports as dl
from monthly import run
from monthly.tests.browser import samples
from monthly.tests.browser.base import browser as report_browser
from monthly.tests.browser.base import temp_folder
from monthly.tests.browser.download_base import PROP, SiteTest, browser
from monthly.tests.browser.resman_site import NEW_LINK, PASSWORD, USER, Site

ROOT = Path(__file__).resolve().parents[3]
COMMANDS = ("signin", "batch", "download", "check", "build")


def zip_of(files: dict[str, Path]) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for kind, path in files.items():
            archive.write(path, f"{kind} export.xlsx")
    return data.getvalue()


class WholeRunTest(unittest.TestCase):
    def test_five_commands_in_a_row(self):
        site = Site()
        self.addCleanup(site.close)
        folder = temp_folder(type(self))
        files = samples.make_reports(folder / "exports", PROP.name)
        samples.delinquency(files["dq"], PROP.name, month=dl.current_month())
        site.files = [zip_of(files)]
        work = folder / "work"
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "MONTHLY_CODE": PROP.code, "MONTHLY_MONTH": samples.MONTH,
               "MONTHLY_WORK": str(work), "MONTHLY_RUN": "4242",
               "MONTHLY_TEST_RESMAN_APP": site.app, "MONTHLY_TEST_RESMAN_AUTH": site.auth}
        login = {"RESMAN_USER": USER, "RESMAN_PASS": PASSWORD}
        env = {k: v for k, v in env.items() if k not in login}
        said = ""
        for command in COMMANDS:
            done = subprocess.run([sys.executable, "-m", "monthly.run", command], cwd=ROOT, capture_output=True,
                                  encoding="utf-8", timeout=90, env={**env, **(login if command == "signin" else {})})
            said += done.stdout + done.stderr
            self.assertEqual(done.returncode, 0, f"{command}: {done.stdout}{done.stderr}")
            if command == "batch":
                self.assertTrue((work / "auth.json").is_file())
            if command == "download":  # ResMan is not needed any more
                self.assertFalse((work / "auth.json").exists())
                self.assertNotIn("address", json.loads((work / "run.json").read_text(encoding="utf-8")))

        self.assertEqual(len(site.sign_in_posts), 1)
        self.assertEqual(site.runs[0]["period"], "September 2026")
        meta = json.loads((work / "draft" / "meta.json").read_text(encoding="utf-8"))
        self.assertEqual((meta["code"], meta["run"], meta["warnings"]), (PROP.code, "4242", []))
        self.assertEqual(sorted(p.name for p in (work / "draft" / "source").iterdir()),
                         ["bv.xlsx", "cfs.xlsx", "dq.xlsx", "gl.xlsx", "t12.xlsx"])
        self.assertFalse((work / "auth.json").exists())
        self.assertFalse((work / "failure").exists())
        for path in [work / "run.json", *(work / "draft").rglob("*")]:
            if path.is_file():
                data = path.read_bytes()
                for secret in (NEW_LINK.encode(), b"DownloadFolder", PASSWORD.encode(), b"session=made-up"):
                    self.assertNotIn(secret, data, path.name)
        self.assertNotRegex(said, r"\d{5}|Example Resident|http|127\.0|localhost|@|made-up")
        self.open_report(work / "draft" / "report.html")

    def open_report(self, path: Path):
        """The draft's page opens without an error and shows the property."""
        context = report_browser().new_context()
        self.addCleanup(context.close)
        context.route("http*://**/*", lambda route: route.abort())
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(path.as_uri())
        page.wait_for_function("name => document.getElementById('title').textContent === name", arg=PROP.name)
        self.assertEqual(errors, [])


class FailedStepTest(SiteTest):
    """A browser step that fails leaves error.json and, where it is safe, a screenshot."""

    def setUp(self):
        super().setUp()
        self.work = temp_folder(type(self))
        self.env = {"MONTHLY_CODE": PROP.code, "MONTHLY_MONTH": samples.MONTH, "MONTHLY_WORK": str(self.work),
                    "MONTHLY_RUN": "4242", "RESMAN_USER": USER, "RESMAN_PASS": PASSWORD}
        self.masked = []

        @contextlib.contextmanager
        def shared():
            yield browser()
        patcher = patch.object(run, "open_browser", shared)
        patcher.start()
        self.addCleanup(patcher.stop)
        take = Page.screenshot

        def screenshot(page, **how):
            self.masked.append([locator.count() for locator in how["mask"]])
            return take(page, **how)
        patcher = patch.object(Page, "screenshot", screenshot)
        patcher.start()
        self.addCleanup(patcher.stop)

    def command(self, name):
        with patch.dict(os.environ, self.env):
            return run.main([name])

    def error(self):
        return json.loads((self.work / "failure" / "error.json").read_text(encoding="utf-8"))

    def screenshot_taken(self):
        path = self.work / "failure" / "screenshot.png"
        return path.is_file() and path.read_bytes().startswith(b"\x89PNG")

    def test_a_failed_batch(self):
        self.assertEqual(self.command("signin"), 0, self.said.getvalue())
        self.site.answers = [("error",)]
        self.assertEqual(self.command("batch"), 1)
        self.assertEqual(self.error(), {"step": "Run reports in ResMan", "message": "ResMan did not finish the reports",
                                        "asked": None, "got": None})
        self.assertTrue(self.screenshot_taken())
        self.assertEqual(self.masked[0][0], 2)  # From and Send to

    def test_a_failed_download_still_removes_the_session_and_the_address(self):
        self.assertEqual(self.command("signin"), 0, self.said.getvalue())
        path = self.work / "run.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps({**state, "address": self.site.app + NEW_LINK}), encoding="utf-8")
        self.site.files = [None]
        self.assertEqual(self.command("download"), 1)
        self.assertEqual(self.error()["step"], "Download")
        self.assertFalse((self.work / "auth.json").exists())
        self.assertNotIn("address", json.loads(path.read_text(encoding="utf-8")))

    def test_a_failed_sign_in_takes_no_picture(self):
        self.env["RESMAN_PASS"] = "not-it"
        self.assertEqual(self.command("signin"), 1)
        message = "Could not sign in to ResMan. ResMan stayed on the sign-in page."
        self.assertEqual(self.error(), {"step": "Sign in", "message": message, "asked": None, "got": None})
        self.assertEqual(self.said.getvalue().splitlines()[-1], message)
        self.assertEqual(self.masked, [])
        self.assertFalse((self.work / "failure" / "screenshot.png").exists())
        self.assertEqual(len(self.site.sign_in_posts), 1)
        self.assertNotIn("not-it", self.said.getvalue())

    def batch_that_stops_at(self, address):
        """Sign in, then a batch step that fails while the page is at this address."""
        self.assertEqual(self.command("signin"), 0, self.said.getvalue())

        def stops(page, *args):
            page.goto(address)
            raise RuntimeError
        with patch.object(run.dl, "run_batch", stops):
            self.assertEqual(self.command("batch"), 1)
        self.assertEqual(self.error()["message"], "Something went wrong in this step")

    def test_no_picture_of_any_other_page_of_the_app(self):
        self.batch_that_stops_at(f"{self.site.app}/#/Dashboard")
        self.assertEqual(self.masked, [])

    def test_no_picture_of_the_sign_in_page_when_the_session_is_gone(self):
        self.batch_that_stops_at(f"{self.site.auth}/Account/Login")
        self.assertEqual(self.masked, [])

    def test_a_screenshot_that_fails_does_not_hide_the_error(self):
        self.assertEqual(self.command("signin"), 0, self.said.getvalue())
        self.site.answers = [("error",)]
        with patch.object(Page, "screenshot", side_effect=RuntimeError("no picture")):
            self.assertEqual(self.command("batch"), 1)
        self.assertEqual(self.error()["message"], "ResMan did not finish the reports")

if __name__ == "__main__":
    unittest.main()
