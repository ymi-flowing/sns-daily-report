"""Opening a report, downloading its files and saving its notes.

A draft is what a run saved: it is opened with today's notes, settings and setup files put into it.
A final is served exactly as it was stored.
"""
from __future__ import annotations

import gzip
import io
import json
import re
import urllib.parse
import zipfile
from concurrent.futures import ThreadPoolExecutor

from . import runs, web
from .final_index import MONTH, VERSION
from .github_store import DataStore, GitHub, StorageError
from .state import (capex_runs, data_paths, file_bytes, load_state, notes_path, read_parts, record_capex, set_state,
                    state_rev)
from .web import HttpError

KINDS = {"t12": "T12", "bv": "Budget Variance", "cfs": "Cash Flow Statement", "dq": "Delinquency",
         "gl": "General Ledger"}
FILES = ("report", *KINDS, "zip")
# an account number, or an unnumbered line of the Cash Flow Statement, as report-notes.js names them
NOTE_KEY = re.compile(r"[0-9]{4}-[0-9]{4}|cf:[^\x00-\x1f\x7f-\x9f]{1,80}")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")  # all but tab and line breaks
MAX_NOTE = 4000  # characters
EARLIER = 3  # earlier runs read at most when a draft is opened, to record their CapEx
WORKERS = 4  # calls to GitHub made side by side
HTML = "text/html; charset=utf-8"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# The libraries of the PDF and Excel exports, as report-export.js loads them (a test checks that they
# are all here). A stored final keeps the addresses of its day and is served with today's policy, so
# when a version changes, add the new address and leave the old one in the list.
CDN = "https://cdnjs.cloudflare.com/ajax/libs/"
LIBRARIES = ("xlsx/0.18.5/xlsx.full.min.js", "html2canvas/1.4.1/html2canvas.min.js", "jspdf/2.5.1/jspdf.umd.min.js")
# What a report page may load and reach: itself and those three files.
POLICY = (f"default-src 'none'; script-src 'unsafe-inline' {' '.join(CDN + name for name in LIBRARIES)}; "
          "style-src 'unsafe-inline'; "
          "img-src data: blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
TOO_LARGE = "Too large to send together. Download the files one by one."
NO_FINAL = "There is no such final report"
CAPEX_WARNING = "CapEx by month could not be updated"


def _bad(message: str = "That report address is not right") -> HttpError:
    return HttpError(400, message)


# -------------------------------------------------------------------------------------------- sending
def _takes_gzip(accept: str) -> bool:
    for part in accept.split(","):
        name, *params = part.split(";")
        if name.strip().lower() == "gzip":
            return not any(re.fullmatch(r"\s*q\s*=\s*0(\.0*)?\s*", p) for p in params)
    return False


def _answer(data: bytes, content_type: str, accept: str, name: str | None = None):
    """The answer that sends these bytes, as a download if it has a file name."""
    headers = {"Content-Type": content_type}
    if content_type == HTML:
        headers.update({"Content-Security-Policy": POLICY, "Vary": "Accept-Encoding"})
        if _takes_gzip(accept):
            data = gzip.compress(data, 6, mtime=0)
            headers["Content-Encoding"] = "gzip"
    if name:
        plain = re.sub(r'[^ -~]|["\\]', "_", name)
        headers["Content-Disposition"] = (f'attachment; filename="{plain}"; '
                                          f"filename*=UTF-8''{urllib.parse.quote(name, safe='')}")
    if len(data) > web.MAX_BODY:
        raise HttpError(413, TOO_LARGE)
    return 200, data, headers


def _zipped(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def _download(what: str, stem: str, report, source, accept: str):
    """One file of a report, or all of them. report() and source(kind) give the bytes; a source may be None."""
    if what == "report":
        return _answer(report(), HTML, accept, f"{stem} - Report.html")
    if what == "zip":
        files = {f"{stem} - Report.html": report()}
        for kind, label in KINDS.items():
            data = source(kind)
            if data is not None:
                files[f"{stem} - {label}.xlsx"] = data
            elif kind != "gl":  # only the ledger may be missing: a zip without the others would mislead
                raise StorageError()
        return _answer(_zipped(files), "application/zip", accept, f"{stem}.zip")
    data = source(what)
    if data is None:
        raise HttpError(404, f"This report has no {KINDS[what]} file")
    return _answer(data, XLSX, accept, f"{stem} - {KINDS[what]}.xlsx")


# --------------------------------------------------------------------------------------------- drafts
def _record_capex(gh: GitHub, store: DataStore, meta: dict, listing, pool: ThreadPoolExecutor) -> bool:
    """Record the CapEx of this run and of earlier ones that are not recorded yet. False if something failed.

    A draft is kept for 30 days only, so this is when its figures are saved for later months.
    listing is the future of runs.list_runs.
    """
    complete, metas, code = True, [meta], meta["code"]
    try:
        have = capex_runs(store, code)
        have[meta["month"]] = max(have.get(meta["month"], 0), int(meta["run"]))
        newest = {}
        for run in listing.result():
            if run.code == code and run.result == "draft" and (run.month not in newest or run.id > newest[run.month].id):
                newest[run.month] = run
        missing = sorted((run for run in newest.values() if run.id > have.get(run.month, 0)),
                         key=lambda run: run.id, reverse=True)
        for reading in [pool.submit(runs.read_draft, gh, run.id, run) for run in missing[:EARLIER]]:
            try:
                metas.append(json.loads(reading.result()["meta.json"]))
            except runs.DraftExpired:
                pass  # its figures are gone, and there is nothing anyone can do about it
            except StorageError:
                complete = False
        return record_capex(store, code, metas) and complete
    except (StorageError, HttpError):
        return False


def _draft(gh: GitHub, run_id: str, what: str | None, accept: str):
    """The draft of a run: its page, or with what a file to download."""
    store, recorded = DataStore(gh), True
    with ThreadPoolExecutor(WORKERS) as pool:
        if what is None:  # opening the page: what needs nothing from the draft is asked for meanwhile
            listing, ahead = pool.submit(runs.list_runs, gh), pool.submit(store.reader)
        files = runs.read_draft(gh, run_id)
        meta = json.loads(files["meta.json"])
        if what is None:  # only this writes anything
            list(pool.map(ahead.result(), data_paths(meta["code"], meta["month"])))  # the store keeps them
            recorded = _record_capex(gh, store, meta, listing, pool)

    def report() -> bytes:
        state = load_state(store, meta, "draft" if what is None else "view")
        if not recorded:
            state["warnings"].append(CAPEX_WARNING)
            state["capexIncomplete"] = True  # the page sends it back when it is marked final
        try:
            return set_state(files["report.html"].decode("utf-8"), state).encode("utf-8")
        except ValueError:
            raise StorageError(runs.BROKEN) from None

    if what is None:
        return _answer(report(), HTML, accept)
    name = runs.PROPERTIES[meta["code"]].name
    return _download(what, f"{name} - {meta['month']}", report, lambda kind: files.get(f"source/{kind}.xlsx"), accept)


# --------------------------------------------------------------------------------------------- finals
def _final(gh: GitHub, final: str, what: str | None, accept: str):
    parts = final.split("/")
    if not (len(parts) == 3 and parts[0] in runs.PROPERTIES and MONTH.fullmatch(parts[1])
            and VERSION.fullmatch(parts[2])):
        raise _bad(NO_FINAL)
    code, month, version = parts
    read, folder = DataStore(gh).reader(), f"finals/{month}/{code}/{version}"
    page = read(f"{folder}/report.html")
    if page is None:
        raise HttpError(404, NO_FINAL)
    if what is None:
        return _answer(page, HTML, accept)
    stem = f"{runs.PROPERTIES[code].name} - {month} {version}"
    return _download(what, stem, lambda: page, lambda kind: read(f"{folder}/source/{kind}.xlsx"), accept)


def open_report(gh: GitHub, query: dict, accept: str):
    """What GET /api/monthly_report answers. accept is the browser's Accept-Encoding."""
    run, final = query.get("run"), query.get("final")
    download, what = query.get("download"), query.get("file")
    if (run is None) == (final is None) or download not in (None, "1"):
        raise _bad()
    if what is not None and (what not in FILES or download is None):
        raise _bad()
    if download:
        what = what or "report"
    return _draft(gh, run, what, accept) if final is None else _final(gh, final, what, accept)


# ---------------------------------------------------------------------------------------------- notes
def save_note(store: DataStore, body: dict) -> dict:
    """Save, change or remove one note: {rev, changed}. HttpError 409 if someone else changed it."""
    code, month, key = body.get("code"), body.get("month"), body.get("key")
    text, was, rev = body.get("text"), body.get("was"), body.get("rev")
    if not isinstance(code, str) or code not in runs.PROPERTIES:
        raise _bad("There is no such property")
    if not (isinstance(month, str) and MONTH.fullmatch(month) and month <= f"{runs.today():%Y-%m}"):
        raise _bad("That month is not right")
    if not (isinstance(key, str) and NOTE_KEY.fullmatch(key)):
        raise _bad("A note cannot be saved on this line")
    if not (isinstance(text, str) and len(text) <= MAX_NOTE and not CONTROL.search(text)):
        raise _bad("A note can be up to 4,000 characters of plain text")
    if not (isinstance(was, str) and isinstance(rev, str)):
        raise _bad("That request could not be read")
    saved = {}

    def change(read):
        # Read at the commit being built on, so that the answer is right even when saves collide.
        parts = read_parts(read, runs.PROPERTIES[code], month)
        notes, before, files = parts["notes"], state_rev(parts), {}
        stored = notes.get(key, "")
        if stored != text:  # the same text counts as saved: an earlier answer may have been lost
            if stored != was:
                raise HttpError(409, "Someone else changed this note. Check theirs before you save yours.", text=stored)
            if text:
                notes[key] = text
            else:
                del notes[key]
            files = {notes_path(code, month): file_bytes(notes) if notes else None}
        saved.update(rev=state_rev(parts), changed=before != rev)
        return files

    store.commit(f"Note for {code} {month}", change)
    return saved
