"""Start the GitHub run that makes a report, follow it, and read what it saved.

A run is found in the workflow's own list and known only by its title, "monthly <code> <month>
<request_id>". Ids go to the page as text. Every GitHub failure is a StorageError.
"""
from __future__ import annotations

import datetime as dt
import io
import json
import os
import re
import secrets
import sys
import time
import urllib.parse
import zipfile
import zlib
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from .github_store import REPO, DataStore, GitHub, StorageError
from .properties import load_properties
from .stopped import NAMES
from .web import HttpError

WORKFLOW = "monthly-report.yml"
ACTIONS = f"/repos/{REPO}/actions"
STEPS = tuple(NAMES.values())
PROPERTIES = load_properties()
TITLE = re.compile(r"monthly (\S+) (20[0-9]{2}-(?:0[1-9]|1[0-2])) (\S+)")
NEW_YORK = ZoneInfo("America/New_York")
MONTHS = 25
DAYS = 30  # how far back runs are looked for; GitHub keeps a draft as long
PAGES = 3  # of 100 runs
WAIT, POLL = 8, 1  # seconds: how long for GitHub to list a new run, and how often to look
MB = 1024 * 1024
MAX_ZIP, MAX_DRAFT, MAX_DRAFT_FILE = 30 * MB, 40 * MB, 20 * MB
MAX_ERROR = 100_000  # bytes of error.json
DRAFT_FILES = ("report.html", "meta.json")
SOURCES = tuple(f"source/{kind}.xlsx" for kind in ("t12", "bv", "cfs", "dq", "gl"))
# what reading a damaged or oversized zip, or the JSON in it, can raise
BAD_FILE = (zipfile.BadZipFile, zlib.error, EOFError, KeyError, ValueError, NotImplementedError, RuntimeError)
STOPPED = "The run stopped unexpectedly"
BROKEN = "This draft could not be read. Run it again."
NO_RUN = "There is no such report run"

sleep = time.sleep


class DraftExpired(HttpError):
    def __init__(self):
        super().__init__(410, "This draft has expired. Run it again.")


@dataclass(frozen=True)
class Run:
    id: int
    code: str
    month: str
    request_id: str
    created: str  # ISO UTC, as GitHub writes it
    status: str
    conclusion: str | None

    @property
    def running(self) -> bool:
        return self.status != "completed"  # queued, pending, waiting, requested, in_progress

    @property
    def result(self) -> str:
        return "running" if self.running else "draft" if self.conclusion == "success" else "failed"


def github() -> GitHub:
    # Vercel's settings page can paste an invisible mark or a line break along with a value
    token = os.environ.get("GITHUB_TOKEN", "").lstrip("\ufeff").strip()
    if not token:
        print("monthly: GITHUB_TOKEN is missing", file=sys.stderr, flush=True)
        raise HttpError(500, "The Monthly page is not set up yet")
    return GitHub(token)


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def today() -> dt.date:
    return now().astimezone(NEW_YORK).date()


def month_choices(today: dt.date) -> list[str]:
    """The month of that day and the 24 before it, newest first."""
    first = today.year * 12 + today.month - 1
    return [f"{n // 12}-{n % 12 + 1:02}" for n in range(first, first - MONTHS, -1)]


# ------------------------------------------------------------------------------------------- GitHub
def _list(answer, key: str) -> list:
    if not isinstance(answer, dict) or not isinstance(answer.get(key), list):
        raise StorageError()
    return answer[key]


def _parse(item) -> Run | None:
    """The run, or None if it is not one of ours."""
    try:
        found = TITLE.fullmatch(item["display_title"] or "")
        if not found or found[1] not in PROPERTIES or item["path"].split("@")[0] != f".github/workflows/{WORKFLOW}":
            return None
        return Run(int(item["id"]), *found.groups(), item["created_at"], item["status"], item["conclusion"])
    except (KeyError, TypeError, ValueError, AttributeError):
        raise StorageError() from None


def list_runs(gh: GitHub) -> list[Run]:
    """Our runs of the last 30 days, newest first."""
    since = f"{now() - dt.timedelta(days=DAYS):%Y-%m-%dT%H:%M:%SZ}"
    found = {}  # by id: a run that starts between two pages moves one onto the next
    for page in range(1, PAGES + 1):
        query = urllib.parse.urlencode({"created": f">={since}", "per_page": 100, "page": page})
        items = _list(gh.request("GET", f"{ACTIONS}/workflows/{WORKFLOW}/runs?{query}"), "workflow_runs")
        found.update({run.id: run for run in map(_parse, items) if run})
        if len(items) < 100:
            break
    return sorted(found.values(), key=lambda run: (run.created, run.id), reverse=True)


def _run(gh: GitHub, run_id) -> Run:
    if not re.fullmatch(r"[0-9]{1,20}", str(run_id)):
        raise HttpError(400, "That is not a report run")
    try:
        run = _parse(gh.request("GET", f"{ACTIONS}/runs/{run_id}"))
    except StorageError as e:
        if e.status != 404:
            raise
        run = None
    if run is None:
        raise HttpError(404, NO_RUN)
    return run


def _jobs(gh: GitHub, run: Run) -> list:
    return _list(gh.request("GET", f"{ACTIONS}/runs/{run.id}/jobs"), "jobs")


def _artifact(gh: GitHub, run: Run, name: str) -> bytes | None:
    """The zip of the run's artifact of this name, or None if there is none or it has expired.

    ValueError if it is too large to be one of ours.
    """
    listed = _list(gh.request("GET", f"{ACTIONS}/runs/{run.id}/artifacts?per_page=100"), "artifacts")
    try:
        found = next((a for a in listed if a["name"] == name and not a["expired"]), None)
        if found is None:
            return None
        artifact_id, size = int(found["id"]), int(found["size_in_bytes"])
    except (KeyError, TypeError, ValueError):
        raise StorageError() from None
    if size > MAX_ZIP:
        raise ValueError("the artifact is too large")
    return gh.request("GET", f"{ACTIONS}/artifacts/{artifact_id}/zip", raw=True)


def _member(archive: zipfile.ZipFile, name: str, limit: int) -> bytes:
    info = archive.getinfo(name)
    if info.file_size > limit:  # zipfile never unpacks more than a file says it holds
        raise ValueError("a file in the artifact is too large")
    return archive.read(info)


# ----------------------------------------------------------------------------------------- progress
def _state(step: dict | None, run: Run) -> str:
    status, conclusion = (step.get("status"), step.get("conclusion")) if step else (None, None)
    if status == "in_progress":
        return "running" if run.running else "failed"
    if status == "completed" and conclusion == "success":
        return "done"
    return "failed" if conclusion in ("failure", "cancelled", "timed_out") else "waiting"


def _progress(run_id, code: str, month: str, status: str = "running", states=None, error=None) -> dict:
    """The answer about one run; with no states given, all its steps are waiting."""
    steps = [{"name": name, "state": state} for name, state in zip(STEPS, states or ["waiting"] * len(STEPS))]
    return {"id": None if run_id is None else str(run_id), "code": code, "month": month, "status": status,
            "steps": steps, "error": error}


def _told(gh: GitHub, run: Run) -> dict | None:
    """What the run itself wrote about why it stopped, if that can be read."""
    try:
        content = _artifact(gh, run, f"failure-{run.id}")
        if content is None:
            return None
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            told = json.loads(_member(archive, "error.json", MAX_ERROR))
    except StorageError as e:
        if e.status not in (404, 410):  # gone since it was listed
            raise
        return None
    except BAD_FILE:
        return None
    if not (isinstance(told, dict) and told.get("step") in STEPS and isinstance(told.get("message"), str)
            and all(isinstance(told.get(key), (str, type(None))) for key in ("asked", "got"))):
        return None
    return {key: told.get(key) for key in ("step", "message", "asked", "got")}


def _follow(gh: GitHub, run: Run) -> dict:
    by_name = {step.get("name"): step for job in _jobs(gh, run) for step in job.get("steps") or []}
    states = [_state(by_name.get(name), run) for name in STEPS]
    error = None
    if run.result == "failed":
        # all five done: keeping the draft is what failed, which belongs to the last of them
        stopped_at = next((name for name, state in zip(STEPS, states) if state != "done"), STEPS[-1])
        error = _told(gh, run) or {"step": stopped_at, "message": STOPPED, "asked": None, "got": None}
    return _progress(run.id, run.code, run.month, run.result, states, error)


def progress(gh: GitHub, run_id) -> dict:
    return _follow(gh, _run(gh, run_id))


# -------------------------------------------------------------------------------------------- start
def _going(listed: list[Run], code: str, month: str) -> list[Run]:
    """The unfinished runs for this property and month, oldest first."""
    return [run for run in reversed(listed) if run.running and (run.code, run.month) == (code, month)]


def start_run(gh: GitHub, code, month) -> dict:
    """Start a run, unless one is going for this property and month: then answer with that one."""
    if not isinstance(code, str) or code not in PROPERTIES:
        raise HttpError(400, "There is no such property")
    if month not in month_choices(today()):
        raise HttpError(400, "Choose a month from the list")
    going = _going(list_runs(gh), code, month)
    if going:
        return _follow(gh, going[0])

    request_id = secrets.token_hex(8)
    gh.request("POST", f"{ACTIONS}/workflows/{WORKFLOW}/dispatches",
               {"ref": "main", "inputs": {"code": code, "month": month, "request_id": request_id}})
    deadline = time.monotonic() + WAIT
    while True:
        try:
            listed = list_runs(gh)
        except StorageError:  # the run is started either way, so an error here would mislead
            listed = []
        own = next((run for run in listed if run.request_id == request_id), None)
        if own or time.monotonic() >= deadline:
            break
        sleep(POLL)
    if not own:
        return _progress(None, code, month)

    # someone else may have started one before GitHub listed it
    older = [run for run in _going(listed, code, month) if (run.created, run.id) < (own.created, own.id)]
    if not older:
        return _follow(gh, own)
    try:
        gh.request("POST", f"{ACTIONS}/runs/{own.id}/cancel")
    except StorageError as e:
        if e.status != 409:  # it has ended already
            raise
    return _follow(gh, older[0])


# ------------------------------------------------------------------------------------------ a month
def _time(text: str) -> dt.datetime:
    at = dt.datetime.fromisoformat(text)
    return at if at.tzinfo else at.replace(tzinfo=dt.timezone.utc)


def _finals(gh: GitHub, month: str) -> dict[str, dict]:
    """The current final of each property for the month, by code."""
    index = DataStore(gh).read_json("finals/index.json", {"finals": []})
    try:
        return {e["code"]: {"version": e["version"], "run": str(e["run"]), "at": e["finalAt"],
                            "when": _time(e["finalAt"])}
                for e in index["finals"] if e["month"] == month and e["current"]}
    except (KeyError, TypeError, ValueError):
        raise StorageError() from None


def _row(code: str, listed: list[Run], final: dict | None) -> dict:
    """One property's line: what is running, else the newest of its last run and its final."""
    going = [run for run in listed if run.running]
    finished = [run for run in listed if not run.running]
    status, at, run_id = "none", None, None
    if going:
        status, at, run_id = "running", going[-1].created, str(going[-1].id)  # the oldest is the one kept
    elif final and (not finished or final["when"] >= _time(finished[0].created)):
        status, at, run_id = "final", final["at"], final["run"]
    elif finished:
        status, at, run_id = finished[0].result, finished[0].created, str(finished[0].id)
    earlier = [{"runId": str(run.id), "at": run.created, "status": run.result}
               for run in finished if str(run.id) != run_id]
    return {"code": code, "status": status, "lastRun": at, "runId": run_id,
            "finalVersion": final["version"] if final else None, "earlier": earlier}


def month_page(gh: GitHub, month: str | None = None) -> dict:
    """What the Monthly page shows for a month, by default the last one."""
    months = month_choices(today())
    month = months[1] if month is None else month
    if month not in months:
        raise HttpError(400, "Choose a month from the list")
    # a cancelled run without a job never started, so it is not shown; only those take a call each
    listed = [run for run in list_runs(gh)
              if run.month == month and not (run.conclusion == "cancelled" and not _jobs(gh, run))]
    finals = _finals(gh, month)
    return {"months": months, "month": month,
            "properties": [{"code": p.code, "name": p.name, "region": p.region} for p in PROPERTIES.values()],
            "rows": [_row(code, [run for run in listed if run.code == code], finals.get(code))
                     for code in PROPERTIES]}


# ------------------------------------------------------------------------------------------- drafts
def read_draft(gh: GitHub, run_id) -> dict[str, bytes]:
    """report.html, meta.json and the source files a run saved. DraftExpired if it is gone."""
    try:
        run = _run(gh, run_id)
    except HttpError as e:
        if e.status != 404:
            raise
        raise DraftExpired() from None
    try:
        content = _artifact(gh, run, f"draft-{run.code}-{run.month}-{run.id}")
        if content is None:
            raise DraftExpired()
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            there = set(archive.namelist())
            names = [*DRAFT_FILES, *(name for name in SOURCES if name in there)]
            if sum(archive.getinfo(name).file_size for name in names) > MAX_DRAFT:
                raise ValueError("the draft is too large")
            files = {name: _member(archive, name, MAX_DRAFT_FILE) for name in names}
        meta = json.loads(files["meta.json"])
        if not isinstance(meta, dict) or (meta.get("code"), meta.get("month"), str(meta.get("run"))) != (
                run.code, run.month, str(run.id)):
            raise ValueError("the draft is of another run")
    except StorageError as e:
        if e.status in (404, 410):
            raise DraftExpired() from None
        raise
    except BAD_FILE:
        raise StorageError(BROKEN) from None
    return files
