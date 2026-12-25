"""What the browser tests share: one Chromium, a made-up site with faked functions, and built reports."""
from __future__ import annotations

import atexit
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from monthly.build_report import build, read_xlsx  # noqa: E402
from monthly.properties import load_properties  # noqa: E402
from monthly.state import only_property, set_state  # noqa: E402
from monthly.tests.browser import samples  # noqa: E402

SITE = "http://app.test"
CDN = "https://cdnjs.cloudflare.com/"
PROP = load_properties()["49thStr"]
AT = "2026-05-01T00:00:00Z"
TABS = ["summary", "t12", "bva", "cash", "del", "charts"]
_shared: dict = {}


def browser():
    """The one Chromium all browser tests use; closed when Python ends."""
    if not _shared:
        play = sync_playwright().start()
        _shared.update(play=play, browser=play.chromium.launch(), libraries={})
        atexit.register(lambda: (_shared["browser"].close(), play.stop()))
    return _shared["browser"]


def temp_folder(test_class) -> Path:
    folder = Path(tempfile.mkdtemp())
    test_class.addClassCleanup(shutil.rmtree, folder)
    return folder


def settings_with_leasing() -> dict:
    """The settings the app keeps for a property: projections, leasing months and renewal targets."""
    months = {m: dict(zip(("prospects", "signed", "budgetOcc", "renewals", "ntv"), v)) for m, v in samples.leasing_months().items()}
    months[samples.MONTH]["applicants"] = 16
    projections = {which: {m: dict(zip(("ni", "ni_capex", "ni_capex_principal"), v)) for m, v in rows.items()}
                   for which, rows in samples.projections().items()}
    return {"typed": {}, "principal": {}, "projections": projections,
            "leasing": {"months": months, "prior": 0.59, "budget": 0.65}, "combineRent": True}


def make_state(folder: Path, **changes) -> dict:
    """A draft's state as the app builds it: only this property's part of the EQ and CapEx budget files."""
    eq = read_xlsx(samples.equity(folder / "eq.xlsx", PROP.eq_name))
    capex = read_xlsx(samples.capex(folder / "capex.xlsx", PROP.capex_column))
    state = {"mode": "draft", "month": samples.MONTH, "run": "run-1", "version": None, "finalBy": None, "finalAt": None, "warnings": [], "notes": {}, "builtAt": AT, "capexIncomplete": False,
             "property": {"code": PROP.code, "name": PROP.name, "region": PROP.region, "eqName": PROP.eq_name, "capexColumn": PROP.capex_column},
             "settings": settings_with_leasing(), "capexHistory": {}, "rev": "rev-0",
             "eq": {"at": AT, "workbook": only_property(eq, "eq", PROP)},
             "capex": {"year": 2026, "at": AT, "workbook": only_property(capex, "capex", PROP)}}
    return {**state, **changes}


class Answer:
    """What a faked function sends back; body is JSON unless it is bytes."""

    def __init__(self, status=200, body=None, headers=None):
        self.status, self.body, self.headers = status, body, headers or {}


class BrowserTest(unittest.TestCase):
    """Opens reports. A test fails on any page error and on any request to an outside address other than cdnjs."""

    def setUp(self):
        self.page_errors, self.outside, self.calls, self.answers = [], [], [], {}
        self.contexts = []

    def tearDown(self):
        for context in self.contexts:
            context.close()
        self.assertEqual(self.page_errors, [])
        self.assertEqual(self.outside, [])

    # ---- the made-up site
    def answer(self, path, *answers):
        """What the function at this path answers, in order; the last answer repeats."""
        self.answers[path] = list(answers)

    def sent(self, path):
        """The JSON bodies POSTed to a function."""
        return [c["body"] for c in self.calls if c["path"] == path and c["method"] == "POST"]

    def _serve(self, route, html):
        request = route.request
        url = urlsplit(request.url)
        if url.scheme in ("file", "blob", "data"):
            return route.continue_()
        if request.url.startswith(CDN):
            return self._library(route)
        if not request.url.startswith(SITE):
            self.outside.append(request.url)
            return route.abort()
        if request.is_navigation_request():
            if url.path != "/api/monthly_report":
                return route.fulfill(content_type="text/html", body=f"<title>{url.path}</title>")
            return route.fulfill(content_type="text/html; charset=utf-8", body=html)
        body = json.loads(request.post_data) if request.post_data else None
        self.calls.append({"path": url.path, "method": request.method, "body": body, "headers": request.headers,
                           "query": {k: v[0] for k, v in parse_qs(url.query).items()}})
        waiting = self.answers.get(url.path)
        if not waiting:
            return route.fulfill(status=500, json={"error": f"The test has no answer for {url.path}"})
        answer = waiting.pop(0) if len(waiting) > 1 else waiting[0]
        if isinstance(answer.body, bytes):
            return route.fulfill(status=answer.status, body=answer.body, headers=answer.headers)
        return route.fulfill(status=answer.status, json=answer.body, headers=answer.headers)

    @staticmethod
    def _library(route):
        """cdnjs files are fetched once and then served from memory. The page still checks their integrity."""
        kept, url = _shared["libraries"], route.request.url
        if url not in kept:
            kept[url] = route.fetch().body()
        route.fulfill(body=kept[url], content_type="application/javascript", headers={"Access-Control-Allow-Origin": "*"})

    # ---- opening pages
    def new_page(self, html="", width=1440, height=900, storage=None, init=None, blocked=()):
        """A page in its own browser profile. storage is what localStorage holds before the report opens."""
        context = browser().new_context(viewport={"width": width, "height": height}, accept_downloads=True, reduced_motion="reduce")
        context.set_default_timeout(8000)
        self.contexts.append(context)
        context.route("**/*", lambda route: route.abort() if route.request.url.startswith(tuple(blocked)) else self._serve(route, html))
        if storage:
            pairs = json.dumps(storage)
            context.add_init_script(f"if(!sessionStorage.seeded){{sessionStorage.seeded=1;for(const [k,v] of Object.entries({pairs}))localStorage.setItem(k,v);}}")
        if init:
            context.add_init_script(init)
        page = context.new_page()
        page.on("pageerror", lambda e: self.page_errors.append(str(e)))
        return page

    def open_served(self, html, query="run=run-1", **options):
        """The report opened through the app."""
        page = self.new_page(html, **options)
        page.goto(f"{SITE}/api/monthly_report?{query}")
        return page

    def open_file(self, html, folder, **options):
        """The report opened from disk."""
        path = Path(folder) / f"{self.id().rsplit('.', 1)[-1]}.html"
        path.write_text(html, encoding="utf-8")
        page = self.new_page(**options)
        page.goto(path.as_uri())
        self.wait_until_drawn(page)
        return page

    def wait_until_drawn(self, page):
        """The stand-alone page reads the browser's database first, so it is not ready when it has loaded."""
        page.wait_for_function("document.querySelector('#files-message, #view > *')&&document.querySelector('#tabs [aria-current]')")

    def go(self, page, tab):
        page.click(f'#tabs [data-tab="{tab}"]')

    def text(self, page, selector):
        return re.sub(r"\s+", " ", page.inner_text(selector)).strip()


def built(folder: Path, files, state=None) -> str:
    """The HTML build() writes for these files."""
    out = folder / "built.html"
    build([str(f) for f in files], str(out), quiet=True, state=state)
    return out.read_text(encoding="utf-8")


def with_state(html: str, state: dict) -> str:
    return set_state(html, state)
