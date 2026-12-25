"""Marking a draft final, and the list of finals that History shows.

A final is the folder finals/<month>/<code>/v<N>/ of the data branch: report.html (the page with
everything that was stored for it at that moment, in "view" mode), source/<kind>.xlsx and meta.json.
It is never written again. finals/index.json lists them all, one per property and month marked
current. Everything that decides is read from the commit the files are added to.
"""
from __future__ import annotations

import json
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor

from . import runs
from .final_index import INDEX, BROKEN_INDEX, entries_of
from .github_store import DataStore, GitHub, StorageError
from .reports import CAPEX_WARNING, KINDS, WORKERS
from .state import data_paths, file_bytes, load_state, set_state
from .web import HttpError

SHOWN = ("code", "month", "version", "current", "finalAt", "finalBy", "run", "figures")  # what GET gives
ANSWER = ("version", "finalBy", "finalAt")  # of the stored final
FIGURES = ("noi", "net_income", "occupancy", "delinquency")
MAX_NAME = 60  # characters
# control characters, line ends, and the invisible and direction-changing ones
UNSEEN = ("Cc", "Cf", "Zl", "Zp")
JOINERS = "\u200c\u200d"  # invisible too, but some scripts and emoji are written with them
CHANGED = "Something changed since you opened this report. Reload it first."
UNREADABLE = "That request could not be read"


def _number(entry: dict) -> int:
    return int(entry["version"][1:])


def list_finals(gh: GitHub) -> dict:
    """{finals: [...]}: newest month first, then the properties in their order, then newest version."""
    entries = entries_of(DataStore(gh).reader()(INDEX))
    order = list(runs.PROPERTIES)
    entries.sort(key=lambda e: (order.index(e["code"]), -_number(e)))
    entries.sort(key=lambda e: e["month"], reverse=True)  # keeps the order within a month
    return {"finals": [{key: e[key] for key in SHOWN} for e in entries]}


def _name(by) -> str:
    name = by.strip() if isinstance(by, str) else ""
    if not name.strip(JOINERS + " "):
        raise HttpError(400, "Please enter your name")
    if len(name) > MAX_NAME or any(unicodedata.category(c) in UNSEEN and c not in JOINERS for c in name):
        raise HttpError(400, f"Write your name on one line, up to {MAX_NAME} characters")
    return name


def mark_final(gh: GitHub, body: dict) -> dict:
    """Keep a draft as the next final version: {version, code, month, finalBy, finalAt}.

    body is {run, by, rev, built, capexIncomplete}: rev, builtAt and capexIncomplete as the page of
    the draft holds them. HttpError 409 if what is stored, or the draft itself, has changed since;
    410 if the draft has expired.
    """
    run_id, rev = body.get("run"), body.get("rev")
    built, incomplete = body.get("built"), body.get("capexIncomplete")
    if not (isinstance(run_id, str) and re.fullmatch(r"[0-9]{1,20}", run_id) and isinstance(rev, str)
            and isinstance(built, str) and type(incomplete) is bool):
        raise HttpError(400, UNREADABLE)
    by = _name(body.get("by"))
    draft = runs.read_draft(gh, run_id)  # read once: these very files are what would be stored
    for kind, label in KINDS.items():
        if kind != "gl" and f"source/{kind}.xlsx" not in draft:
            raise StorageError(f"This draft has no {label} file. Run it again.")
    meta = json.loads(draft["meta.json"])
    code, month, run = meta["code"], meta["month"], str(meta["run"])
    if built != str(meta.get("built_at") or ""):  # the run was started again since the page was opened
        raise HttpError(409, CHANGED)
    figures = meta.get("figures")
    if not isinstance(figures, dict):
        raise StorageError(runs.BROKEN)
    store, saved = DataStore(gh), {}

    def change(read):
        # Called again after a collision, so nothing here is left over from an earlier try.
        paths = (INDEX, *data_paths(code, month))
        with ThreadPoolExecutor(WORKERS) as pool:
            got = dict(zip(paths, pool.map(read, paths)))
        entries = entries_of(got[INDEX])
        versions = [e for e in entries if (e["code"], e["month"]) == (code, month)]
        for e in versions:
            # the same draft as it was marked before: the earlier answer may have been lost
            if e["current"] and (e["run"], e["rev"], e["builtAt"]) == (run, rev, built):
                saved.update({key: e[key] for key in ANSWER})
                return {}
        state = load_state(store, meta, "view", got.__getitem__)
        if state["rev"] != rev:
            raise HttpError(409, CHANGED)

        version = f"v{1 + max(map(_number, versions), default=0)}"
        folder = f"finals/{month}/{code}/{version}"
        if read(f"{folder}/report.html") is not None:  # the index has lost it: never write over a final
            raise StorageError(BROKEN_INDEX)
        stamp = {"version": version, "finalBy": by, "finalAt": f"{runs.now():%Y-%m-%dT%H:%M:%SZ}"}
        if incomplete:  # the draft showed this warning; the sentence is ours, never one from the page
            state["warnings"].append(CAPEX_WARNING)
            state["capexIncomplete"] = True
        try:
            page = set_state(draft["report.html"].decode("utf-8"), {**state, **stamp})
        except ValueError:
            raise StorageError(runs.BROKEN) from None
        for e in versions:
            e["current"] = False
        entries.append({"code": code, "month": month, "current": True, "run": run, "rev": rev, "builtAt": built, **stamp,
                        "figures": {key: figures.get(key) for key in FIGURES}})
        saved.update(stamp)
        return {f"{folder}/report.html": page.encode("utf-8"),
                f"{folder}/meta.json": file_bytes({**meta, **stamp, "rev": rev}),
                **{f"{folder}/{name}": data for name, data in draft.items() if name in runs.SOURCES},
                INDEX: file_bytes({"finals": entries})}

    store.commit(lambda: f"Final {code} {month} {saved['version']}", change)
    return {"code": code, "month": month, **{key: saved[key] for key in ANSWER}}
