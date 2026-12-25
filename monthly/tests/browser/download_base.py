"""What the two test files of the downloader share: the local imitation and a signed-in page.

The downloader's time limits are cut to what the imitation needs, so that the tests are quick.
"""
from __future__ import annotations

import atexit
import contextlib
import io
import unittest
from unittest.mock import patch

from monthly import download_reports as dl
from monthly.properties import load_properties
from monthly.tests.browser import base
from monthly.tests.browser.resman_site import REPORT_ROWS, SESSION, TWO_PERIODS, Site

PROP = load_properties()["49thStr"]
_shared: dict = {}


def browser():
    """A second Chromium that does not wait for screen frames, so that clicks on the form are quick."""
    if not _shared:
        base.browser()  # starts Playwright, of which a process can have only one
        _shared["browser"] = base._shared["play"].chromium.launch(args=["--disable-frame-rate-limit", "--disable-gpu-vsync"])
        atexit.register(_shared["browser"].close)
    return _shared["browser"]


class SiteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.site = Site()
        cls.addClassCleanup(cls.site.close)

    def setUp(self):
        self.site.reset()
        self.site.delay, self.site.periods_delay = 0.05, 0.02
        for name, value in {"APP_URL": self.site.app, "AUTH_URL": self.site.auth, "SIGN_IN_TIMEOUT": 0.8,
                            "FIELD_TIMEOUT": 3, "RUN_TIMEOUT": 4, "DOWNLOAD_TIMEOUT": 4,
                            "SETTLE_TIMEOUT": 0.3, "QUIET": 0.01}.items():
            patcher = patch.object(dl, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.context = browser().new_context()
        self.addCleanup(self.context.close)
        self.page = self.context.new_page()
        errors = []
        self.page.on("pageerror", lambda e: errors.append(str(e)))
        self.addCleanup(lambda: self.assertEqual(errors, []))
        self.said = io.StringIO()
        quiet = contextlib.redirect_stdout(self.said)
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def signed_in(self):
        name, value = SESSION.split("=")
        self.context.add_cookies([{"name": name, "value": value, "url": self.site.app}])

    def assert_fails(self, kind, message, call, *args):
        with self.assertRaises(dl.DownloadError) as caught:
            call(*args)
        self.assertEqual((caught.exception.kind, str(caught.exception)), (kind, message))
        self.assertTrue(caught.exception.__suppress_context__ or caught.exception.__context__ is None)


class RunTest(SiteTest):
    """A signed-in page and the ways to say what a run did."""

    def setUp(self):
        super().setUp()
        self.signed_in()

    def run_batch(self, month="2027-02", dq_month="2027-03", prop=PROP):
        return dl.run_batch(self.page, prop, month, dq_month)

    def reports(self, month, dq_month):
        """What each report's periods must be when they arrive."""
        return {name: [dq_month if name == "Delinquency" else month] * (2 if name in TWO_PERIODS else 1)
                for name in REPORT_ROWS}

    def assert_nothing_sent(self):
        if not self.page.is_closed():
            self.page.wait_for_timeout(300)  # a request on its way would arrive meanwhile
        self.assertEqual(self.site.runs, [])

    def assert_stops(self, field):
        self.assert_fails("batch", f"The ResMan form does not show the right {field}, so the reports were not run",
                          self.run_batch)
        self.assert_nothing_sent()

    def after_the_read_back(self, script):
        """Change the page between the read-back and OK."""
        check = dl._check_form

        def changed(page, *args):
            check(page, *args)
            page.wait_for_function("() => " + script[0])
            page.evaluate(script[1])
        return patch.object(dl, "_check_form", changed)

    def assert_stopped_at_the_request(self, field):
        self.assert_stops(field)
        self.assertEqual(self.said.getvalue().count("Filling in"), 1)  # not tried again
