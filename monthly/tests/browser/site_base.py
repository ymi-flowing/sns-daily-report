"""The Monthly site for browser tests: its pages and functions as they are, on one local server, with the
imitation of GitHub behind them. All data is made up."""
from __future__ import annotations

import json
import os
import time
from unittest import mock
from urllib.parse import urlsplit

from monthly import runs, web
from monthly.build_report import read_xlsx
from monthly.tests.browser import samples
from monthly.tests.browser.base import AT, CDN, PROP, BrowserTest, built, make_state, temp_folder
from monthly.tests.fake_github import FakeGitHub
from monthly.tests.web_base import ROOT, WebTest, cookie_at, load_function

DATA = "monthly-data"
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".json": "application/json", ".png": "image/png"}
FUNCTIONS = ("session", "runs", "report", "notes", "final", "setup")


def site():
    """One handler for the whole site: the functions, and the files the page loads."""
    functions = {name: load_function(f"monthly_{name}") for name in FUNCTIONS}

    def function(request):
        return functions[request.path.split("?")[0].removeprefix("/api/monthly_")]

    class Site(web.MonthlyHandler):
        def open_to_all(self):
            return function(self).open_to_all(self)

        def get(self, query):
            return function(self).get(self, query)

        def post(self, body):
            return function(self).post(self, body)

        def delete(self, body):
            return function(self).delete(self, body)

        def _send(self, status, body, headers):
            try:
                super()._send(status, body, headers)
            except ConnectionError:
                pass  # the page was left or closed while its answer was on the way

        def do_GET(self):
            path = self.path.split("?")[0]
            if path.startswith("/api/"):
                return super().do_GET()
            file = ROOT / path.lstrip("/")
            known = path == "/monthly.html" or path.startswith("/monthly/") and ".." not in path
            data = file.read_bytes() if known and file.is_file() else b"<title>Daily Report</title>"
            self.send_response(200 if known and file.is_file() or path == "/" else 404)
            self.send_header("Content-Type", TYPES.get(file.suffix if known else ".html", "text/plain"))
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return Site


class SiteTest(BrowserTest, WebTest):
    """Fails on any page error and on any request to an outside address other than cdnjs.

    calls lists what the page asked the functions. fake_function() answers in place of a real one.
    """

    def setUp(self):
        BrowserTest.setUp(self)
        WebTest.setUp(self)
        self.fake = FakeGitHub()
        self.addCleanup(self.fake.close)
        self.patch(mock.patch.dict(os.environ, {"GITHUB_TOKEN": self.fake.token, "GITHUB_API_URL": self.fake.url}))
        self.patch(mock.patch.object(runs, "WAIT", 1.0))
        self.patch(mock.patch.object(runs, "POLL", 0.02))
        self.fake.push({"README.md": b"data\n"}, DATA)
        self.month = runs.month_choices(runs.today())[1]  # last month, the page's own choice
        self.site = f"http://127.0.0.1:{self.serve(site())}"
        self.under_way = set()

    def fake_function(self, method, name, *answers):
        """What /api/monthly_<name> answers from now on, in order; the last answer repeats."""
        self.answer(f"{method} /api/monthly_{name}", *answers)

    def _serve(self, route, html):
        request, url = route.request, urlsplit(route.request.url)
        if url.scheme in ("blob", "data"):
            return route.continue_()
        if request.url.startswith(CDN):
            return self._library(route)
        if not request.url.startswith(self.site + "/"):
            self.outside.append(request.url)
            return route.abort()
        if url.path.startswith("/api/") and not request.is_navigation_request():
            self.calls.append({"method": request.method, "path": url.path, "query": url.query,
                               "body": json.loads(request.post_data) if request.post_data else None})
        waiting = self.answers.get(f"{request.method} {url.path}")
        if not waiting:
            return route.continue_()
        answer = waiting.pop(0) if len(waiting) > 1 else waiting[0]
        return route.fulfill(status=answer.status, json=answer.body, headers=answer.headers)

    def new_page(self, *args, **options):
        page = super().new_page(*args, **options)
        page.on("request", lambda r: "/api/" in r.url and self.under_way.add(r))
        page.on("response", lambda r: self.under_way.discard(r.request))  # an answer nobody reads never counts as finished
        page.on("requestfailed", lambda r: self.under_way.discard(r))
        return page

    def settle(self, page):
        """Waits until the page has asked everything it wanted to and has used the answers."""
        quiet = 0
        while quiet < 3:
            page.wait_for_timeout(20)
            quiet = 0 if self.under_way else quiet + 1

    def asked(self, name, method="GET", having=""):
        """The page's requests to a function whose query holds this text."""
        return [c for c in self.calls if (c["method"], c["path"]) == (method, f"/api/monthly_{name}") and having in c["query"]]

    def signed_in(self, **options):
        """A page in a browser that has signed in before."""
        page = self.new_page(**options)
        page.context.add_cookies([{"name": "monthly_session", "value": cookie_at(time.time()).split("=", 1)[1], "url": self.site}])
        return page


class WithReport(SiteTest):
    """Adds a real, made-up report of the first property, as a run builds it."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_folder(cls)
        cls.files = samples.make_reports(cls.tmp / "in", PROP.name)
        make_state(cls.tmp)  # writes the made-up setup files
        cls.setup_files = {"eq-unit": "eq.xlsx", f"capex-budget-{samples.MONTH[:4]}": "capex.xlsx"}

    def draft_on_github(self, run=None) -> int:
        """A run that is over, with the report as the run builds it, and the setup files on the data branch."""
        setups = {f"setup/{name}.json": json.dumps({"at": AT, "file": file, "workbook": read_xlsx(self.tmp / file)}).encode()
                  for name, file in self.setup_files.items()}
        self.fake.push(setups, DATA)
        run = run or self.fake.add_run(PROP.code, samples.MONTH)
        self.fake.finish(run)
        blank = {"mode": "view", "property": {"code": PROP.code, "name": PROP.name, "region": PROP.region,
                                              "eqName": PROP.eq_name, "capexColumn": PROP.capex_column},
                 "month": samples.MONTH, "run": str(run), "warnings": [], "notes": {}, "settings": {},
                 "capexHistory": {}, "eq": None, "capex": None}
        meta = {"code": PROP.code, "month": samples.MONTH, "run": str(run), "warnings": [], "capex": {"1750-0010": 2100}, "built_at": AT,
                "figures": {"noi": 1000, "net_income": 500, "occupancy": 0.9, "delinquency": 40}}
        saved = {"report.html": built(self.tmp, self.files.values(), blank).encode(), "meta.json": json.dumps(meta).encode()}
        saved.update({f"source/{kind}.xlsx": path.read_bytes() for kind, path in self.files.items()})
        self.fake.attach_draft(run, saved)
        return run
