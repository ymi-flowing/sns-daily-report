"""One step of a monthly run, as one command: python -m monthly.run signin|batch|download|check|build

Each step is its own process and finds what the earlier ones left in the folder MONTHLY_WORK:
run.json (what is being made), auth.json (the signed-in ResMan session) and source/ (the files).
The session and the download address are removed when the download step ends.
The result goes to draft/, or failure/ says what went wrong. Only those two are ever uploaded.

Read from the environment: MONTHLY_CODE, MONTHLY_MONTH (YYYY-MM), MONTHLY_WORK, MONTHLY_RUN and,
for signin only, RESMAN_USER and RESMAN_PASS. The run's log is public: it gets short sentences only.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import re
import shutil
import signal
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from . import download_reports as dl
from .build_report import KINDS, build, detect, read_xlsx
from .checks import (HIDDEN, MISSING, NOT_THIS_REPORT, OTHER_MONTH, OTHER_PROPERTY, SEVERAL, UNREADABLE, CheckError,
                     capex_by_account, check_files)
from .properties import Property, load_properties
from .stopped import MESSAGE as STOPPED
from .stopped import NAMES as STEP_NAMES
from .stopped import write_error

NAMES = {"t12": "T12", "bv": "Budget Variance", "cfs": "Cash Flow Statement", "dq": "Delinquency",
         "gl": "General Ledger"}
UNEXPECTED = "Something went wrong in this step"


class RunError(Exception):
    """The run cannot go on. The message can be shown to a person."""


@dataclass(frozen=True)
class Job:
    prop: Property
    month: str
    run: str
    work: Path

    def read(self) -> dict:
        return json.loads((self.work / "run.json").read_text(encoding="utf-8"))

    def write(self, state: dict) -> None:
        _write_json(self.work / "run.json", state)

    def sources(self) -> dict[str, Path]:
        """The downloaded reports that are there, by kind."""
        paths = {kind: self.work / "source" / f"{kind}.xlsx" for kind in KINDS}
        return {kind: path for kind, path in paths.items() if path.is_file()}


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _job() -> Job:
    """What the environment asks for, refused before anything is started if it makes no sense."""
    prop = load_properties().get(os.environ.get("MONTHLY_CODE", ""))
    if not prop:
        raise RunError("There is no property with this code")
    month = os.environ.get("MONTHLY_MONTH", "")
    if not re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])", month):
        raise RunError("The month must be written like 2026-01")
    if month > dl.current_month():
        raise RunError("This month has not started yet")
    return Job(prop, month, os.environ.get("MONTHLY_RUN", ""), Path(os.environ["MONTHLY_WORK"]))


def _use_test_site() -> None:
    """Point the downloader at the tests' imitation of ResMan.

    Only the tests set these two variables; the workflow never does, and no input of a run can.
    An address on another computer is refused, so the password cannot be sent anywhere else.
    """
    for variable, name in (("MONTHLY_TEST_RESMAN_APP", "APP_URL"), ("MONTHLY_TEST_RESMAN_AUTH", "AUTH_URL")):
        address = os.environ.get(variable)
        if not address:
            continue
        if urlsplit(address).hostname not in ("127.0.0.1", "localhost"):
            raise RunError("A test address must be on this computer")
        setattr(dl, name, address)


# ----------------------------------------------------------------------------------------- browser
@contextlib.contextmanager
def open_browser():
    with sync_playwright() as play:
        browser = play.chromium.launch()
        try:
            yield browser
        finally:
            browser.close()


def _screenshot(page, path: Path) -> None:
    """A picture of the report form, with what could name a person covered.

    No other page is photographed: the app has pages that list residents, the sign-in pages can
    show parts of an account, and anyone can download what a run keeps. A picture that cannot be
    taken is left out, so that it never hides the error itself.
    """
    with contextlib.suppress(Exception):
        address = urlsplit(page.url)
        if (address[:2] != urlsplit(dl.APP_URL)[:2]) or not address.fragment.startswith("/Reports"):
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        hidden = page.locator('#FromObjectInput, [id^="SendToAddresses_"], input[value*="@"]')
        page.screenshot(path=path, mask=[hidden, page.get_by_text("@")], timeout=10_000)


@contextlib.contextmanager
def _browser_page(job: Job, signed_in: bool = True):
    """A page with the run's ResMan session, which is saved again when the step is over.

    The sign-in step starts without one, and no picture is taken when it fails.
    """
    auth = job.work / "auth.json"
    with open_browser() as browser:
        context = browser.new_context(storage_state=str(auth) if signed_in else None, viewport=dl.VIEWPORT)
        try:
            page = context.new_page()
            try:
                yield page
            except Exception:
                if signed_in:
                    _screenshot(page, job.work / "failure" / "screenshot.png")
                raise
            context.storage_state(path=auth)
        finally:
            with contextlib.suppress(Exception):
                context.close()


# ------------------------------------------------------------------------------------------- steps
def _signin(job: Job) -> None:
    user, password = os.environ.get("RESMAN_USER"), os.environ.get("RESMAN_PASS")
    if not user or not password:
        raise RunError("The ResMan sign-in is not set up")
    # what an earlier run by hand left in the same folder must not be taken for this one
    for name in ("draft", "failure", "source"):
        shutil.rmtree(job.work / name, ignore_errors=True)
    (job.work / "auth.json").unlink(missing_ok=True)
    job.write({"code": job.prop.code, "month": job.month, "dq_month": dl.current_month(), "warnings": []})
    with _browser_page(job, signed_in=False) as page:
        dl.sign_in(page, user, password)


def _batch(job: Job) -> None:
    state = job.read()
    with _browser_page(job) as page:
        state["address"] = dl.run_batch(page, job.prop, job.month, state["dq_month"])
    job.write(state)


def _download(job: Job) -> None:
    try:
        address = job.read()["address"]
        with _browser_page(job) as page:
            dl.download_batch(page, address, job.work / "source")
    finally:  # ResMan is not needed any more, whatever happened
        (job.work / "auth.json").unlink(missing_ok=True)
        with contextlib.suppress(FileNotFoundError):
            state = job.read()
            state.pop("address", None)
            job.write(state)


def _check(job: Job) -> None:
    print("Checking the files")
    state = job.read()
    files = job.sources()
    state["warnings"] = check_files(files, job.prop, job.month, state["dq_month"])
    if "gl" not in files:  # a ledger that was refused must not reach the draft
        (job.work / "source" / "gl.xlsx").unlink(missing_ok=True)
    job.write(state)


def _build(job: Job) -> None:
    print("Building the report")
    prop, warnings = job.prop, job.read()["warnings"]
    files = job.sources()
    draft = job.work / "draft"
    shutil.rmtree(draft, ignore_errors=True)
    (draft / "source").mkdir(parents=True)
    for kind, path in files.items():
        shutil.copyfile(path, draft / "source" / f"{kind}.xlsx")
    # the app adds notes, settings and the setup files when it opens the draft
    state = {"mode": "view",
             "property": {"code": prop.code, "name": prop.name, "region": prop.region, "eqName": prop.eq_name,
                          "capexColumn": prop.capex_column},
             "month": job.month, "run": job.run, "warnings": warnings, "notes": {}, "settings": {},
             "capexHistory": {}, "eq": None, "capex": None}
    built = build([str(path) for path in files.values()], str(draft / "report.html"), quiet=True, state=state)
    figures = {f["kind"]: f for f in built["figures"]}
    cash = next(s["rows"] for s in read_xlsx(files["cfs"])["sheets"] if not s["hidden"] and detect(s["rows"]) == "cfs")
    _write_json(draft / "meta.json", {
        "code": prop.code, "month": job.month, "run": job.run,
        "built_at": f"{dt.datetime.now(dt.timezone.utc):%Y-%m-%dT%H:%M:%SZ}", "warnings": warnings,
        "figures": {"noi": figures["t12"].get("net_operating_income"), "net_income": figures["t12"].get("net_income"),
                    "occupancy": figures["t12"].get("occupancy"), "delinquency": figures["dq"].get("total")},
        "capex": capex_by_account(cash)})
    print("The report is ready")


# the command -> the name of its step in the workflow, and what it does
_DOES = {"signin": _signin, "batch": _batch, "download": _download, "check": _check, "build": _build}
STEPS = {command: (name, _DOES[command]) for command, name in STEP_NAMES.items()}


# ------------------------------------------------------------------------------------------- main
_SENTENCES = {MISSING: "was not in the ResMan download", UNREADABLE: "could not be opened",
              SEVERAL: "holds more than one report", HIDDEN: "has a hidden sheet",
              OTHER_PROPERTY: "is for another property", OTHER_MONTH: "is for another month",
              NOT_THIS_REPORT: "is not the right report"}


def _sentence(e: CheckError) -> str:
    """Which report is wrong and how, without any value from the file."""
    return f"{NAMES[e.kind]} {_SENTENCES[e.why]}"


@contextlib.contextmanager
def _ends_on_interrupt(work: Path, step: str):
    """The time limit or a cancel (Ctrl+C) ends the program there and then, after saying so.

    Left to unwind, the step would hang: an interrupted Playwright never answers when the browser is
    closed. The workflow removes the session itself.
    """
    def stop(*_):
        write_error(work, step, STOPPED)
        print(STOPPED, flush=True)
        os._exit(1)

    before = signal.signal(signal.SIGINT, stop)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, before)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 or args[0] not in STEPS:
        print(f"Use: python -m monthly.run {'|'.join(STEPS)}")
        return 2
    work = os.environ.get("MONTHLY_WORK")
    if not work:
        print("MONTHLY_WORK is not set")
        return 1
    step, function = STEPS[args[0]]
    asked = got = None
    try:
        with _ends_on_interrupt(Path(work), step):
            _use_test_site()
            job = _job()
            function(job)
    except (RunError, dl.DownloadError) as e:
        message = str(e)
    except CheckError as e:
        message, asked, got = _sentence(e), e.asked, e.got
    except KeyboardInterrupt:  # one that did not come as a signal; a traceback must not reach the public log
        message = STOPPED
    except (Exception, SystemExit) as e:  # noqa: BLE001  (its text can quote a file, so only its type is shown)
        message = UNEXPECTED
        print(f"{UNEXPECTED} ({type(e).__name__})", flush=True)
        print(dl.where(e), flush=True)
    else:
        return 0
    if message != UNEXPECTED:
        print(message, flush=True)
    write_error(Path(work), step, message, asked, got)
    return 1


if __name__ == "__main__":
    sys.exit(main())
