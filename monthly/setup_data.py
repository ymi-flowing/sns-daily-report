"""What the Setup page saves: the EQ file, the yearly CapEx budget files and what is typed for a property.

An upload is checked and shown, and saved only when confirmed: the file as it is (setup/<name>.xlsx)
and the copy the reports are read from (setup/<name>.json). A typed value carries the time the server
saw it change; engine.js lets it count while that is later than the file's.
"""
from __future__ import annotations

import base64
import datetime as dt
import gc
import io
import json
import re
import tempfile
import unicodedata
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import runs
from .build_report import TooManyCells, detect, read_xlsx
from .github_store import DataStore, StorageError, json_file
from .reports import MONTH, WORKERS
from .state import file_bytes, only_property, read_object, script_json, settings_path
from .web import HttpError

MB = 1024 * 1024
MAX_FILE, MAX_UNPACKED = 3 * MB, 50 * MB
MAX_CELLS = 500_000
MAX_WORKBOOK = 1_500_000  # bytes of the JSON copy: every answer must stay under Vercel's 4.5 MB
MAX_SETTINGS = 200_000    # bytes of one property's settings
MAX_NAME = 120            # characters of a file name
YEARS = range(2020, 2101)
# kind -> what detect() calls the file, and what people call it
KINDS = {"eq": ("propbook", "an EQ Unit file"), "capex": ("capexbudget", "a CapEx budget file")}
EQ_FIELDS = ("equity", "units", "prefRates", "prefAmount", "prefBasis")
ACCOUNT = re.compile(r"[0-9]{4}-[0-9]{4}")
YEAR = re.compile(r"20[2-9][0-9]|2100")
UNREADABLE = "That request could not be read"
CANNOT_OPEN = "This file could not be opened."
CHANGED = "Someone else changed these settings. Check them and save again."


def stamp() -> str:
    """The server's time, as `at` is written."""
    return runs.now().isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _bad(message: str) -> HttpError:
    return HttpError(400, message)


def _stem(kind: str, year: int | None) -> str:
    return "setup/eq-unit" if kind == "eq" else f"setup/capex-budget-{year}"


def _saved(read, stem: str) -> dict | None:
    """The JSON copy of a setup file, {at, file, workbook}, or None if it was never saved."""
    kept = json_file(read, f"{stem}.json", None)
    if kept is not None and not (isinstance(kept, dict) and {"at", "file", "workbook"} <= kept.keys()):
        raise StorageError()
    return kept


def _settings(read, code: str) -> tuple[dict, dict]:
    """(the settings file, the settings in it) of a property."""
    kept = read_object(read, settings_path(code))
    settings = kept.get("settings") or {}
    if not isinstance(settings, dict):
        raise StorageError()
    return kept, settings


def _typed(settings: dict) -> dict:
    """The typed entries that hold something, keyed (field,) or ("capexBudget", year)."""
    typed = settings.get("typed")
    entries = {}
    for field, entry in (typed.items() if isinstance(typed, dict) else ()):
        if field == "capexBudget" and isinstance(entry, dict):
            entries.update({(field, year): one for year, one in entry.items()
                            if isinstance(one, dict) and one.get("value")})
        elif isinstance(entry, dict) and entry.get("value") is not None:
            entries[(field,)] = entry
    return entries


# ----------------------------------------------------------------------------------------------- upload
def _content(data) -> bytes:
    too_large = _bad("This file is too large. The most is 3 MB.")
    if not isinstance(data, str):
        raise _bad(UNREADABLE)
    if len(data) > (MAX_FILE + 2) // 3 * 4:
        raise too_large
    try:
        content = base64.b64decode(data, validate=True)
    except ValueError:
        raise _bad(UNREADABLE) from None
    if len(content) > MAX_FILE:
        raise too_large
    return content


def _file_name(name) -> str:
    """The name without a path or control characters, cut to MAX_NAME."""
    if isinstance(name, str):
        name = re.split(r"[/\\]", name)[-1]
        # every kind of control, format and line-ending character, and half an emoji
        name = "".join(c for c in name if unicodedata.category(c)[0] != "C" and c not in "\u2028\u2029")[:MAX_NAME]
        if name.strip():
            return name
    raise _bad(UNREADABLE)


def _check_unpacked(content: bytes) -> None:
    """Unpack the whole file a piece at a time and count: the sizes a zip states cannot be believed."""
    try:
        total = 0
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            for info in archive.infolist():
                # zipfile unpacks these two a bounded piece at a time; the others it does not
                if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    raise _bad(CANNOT_OPEN)
                with archive.open(info) as member:
                    while piece := member.read(65536):
                        total += len(piece)
                        if total > MAX_UNPACKED:
                            raise _bad("This file is too large once unpacked.")
    except runs.BAD_FILE:
        raise _bad(CANNOT_OPEN) from None


def _workbook(content: bytes, name: str) -> dict:
    _check_unpacked(content)
    workbook = failed = None
    # openpyxl can leave a damaged file open, which Windows will not delete until it is let go
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        path = Path(folder) / "upload.xlsx"
        path.write_bytes(content)
        try:
            workbook = read_xlsx(path, MAX_CELLS)
        except TooManyCells:
            failed = ("This file is too large to read. Delete the empty rows and columns "
                      "at the end of each sheet and try again.")
        except Exception:  # openpyxl raises many kinds of error for a damaged file
            failed = CANNOT_OPEN
        if failed:
            gc.collect()  # lets go of the file
    if failed:
        raise _bad(failed)
    workbook["file"] = name
    if len(script_json(workbook).encode("utf-8")) > MAX_WORKBOOK:
        raise _bad("This file holds too much to be used. Remove the sheets that are not needed and try again.")
    return workbook


def _check_kind(workbook: dict, kind: str) -> None:
    found = {detect(sheet["rows"]) for sheet in workbook["sheets"] if not sheet["hidden"]}
    wanted, label = KINDS[kind]
    if wanted in found:
        return
    for other, other_label in KINDS.values():
        if other in found:
            raise _bad(f"This looks like {other_label}. {label[0].upper()}{label[1:]} was expected.")
    raise _bad(f"This is not {label}.")


def _found(workbook: dict, kind: str) -> dict[str, bool]:
    """code -> whether the report of that property finds its row (EQ) or column (CapEx) in the file."""
    found = {}
    for code, prop in runs.PROPERTIES.items():
        name = (prop.eq_name if kind == "eq" else prop.capex_column).casefold()
        sheets = only_property(workbook, kind, prop)["sheets"]
        found[code] = any(str(v).strip().casefold() == name for s in sheets for row in s["rows"] for v in row)
    return found


def _time(text) -> dt.datetime | None:
    try:
        time = dt.datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    return time if time.tzinfo else None


def _replaces(read, kind: str, year: int | None, found: dict) -> list[dict]:
    """The typed values in use now that the new file would take over from, as engine.js decides it."""
    current = _saved(read, _stem(kind, year))
    before = _found(current["workbook"], kind) if current else {}
    keys = [(field,) for field in EQ_FIELDS] if kind == "eq" else [("capexBudget", str(year))]
    codes = [code for code, there in found.items() if there]
    with ThreadPoolExecutor(WORKERS) as pool:
        stored = list(pool.map(lambda code: _typed(_settings(read, code)[1]), codes))
    out = []
    for code, typed in zip(codes, stored):
        for key in keys:
            entry = typed.get(key)
            if entry is None:
                continue
            if before.get(code):  # the file in use has this property: only a later typed value counts
                at, since = _time(entry.get("at")), _time(current["at"])
                if not (at and since and at > since):
                    continue
            out.append({"code": code, "field": key[0], "value": entry["value"]})
    return out


def _upload(store: DataStore, body: dict) -> dict:
    kind, year, confirm = body.get("kind"), body.get("year"), body.get("confirm", False)
    if not (isinstance(kind, str) and kind in KINDS and type(confirm) is bool):
        raise _bad(UNREADABLE)
    if kind == "capex" and not (type(year) is int and year in YEARS):
        raise _bad(f"Choose the year of the budget, from {YEARS[0]} to {YEARS[-1]}.")
    if kind == "eq" and year is not None:
        raise _bad("An EQ Unit file has no year.")
    name, content = _file_name(body.get("file")), _content(body.get("data"))
    workbook = _workbook(content, name)
    _check_kind(workbook, kind)
    found = _found(workbook, kind)
    if not any(found.values()):
        raise _bad("None of the nine properties is in this EQ Unit file." if kind == "eq" else
                   "None of the nine properties has a column in this CapEx budget file.")

    answer = {"workbook": workbook, "found": found}
    if not confirm:
        return {**answer, "replaces": _replaces(store.reader(), kind, year, found)}
    stem = _stem(kind, year)

    def change(read):
        answer["replaces"] = _replaces(read, kind, year, found)
        kept = {"at": stamp(), "file": name, "workbook": workbook}
        return {f"{stem}.xlsx": content, f"{stem}.json": file_bytes(kept)}

    store.commit("Setup: EQ file" if kind == "eq" else f"Setup: CapEx budget {year}", change)
    return {**answer, "saved": True}


# --------------------------------------------------------------------------------------------- settings
# A check is check(value, name) -> the value as it is stored, or HttpError 400 naming it.
def _wrong(name: str) -> HttpError:
    return _bad(f"This setting is not right: {name[:80]}")


def _number(low: float, high: float):
    def check(value, name):
        # NaN and the infinities are outside every range
        if type(value) not in (int, float) or not low <= value <= high:
            raise _wrong(name)
        return value
    return check


def _whole(low: int, high: int):
    number = _number(low, high)

    def check(value, name):
        if number(value, name) != int(value):
            raise _wrong(name)
        return int(value)
    return check


def _is(kind: type, good=lambda value: True):
    def check(value, name):
        if type(value) is not kind or not good(value):
            raise _wrong(name)
        return value
    return check


def _or_none(inner):
    return lambda value, name: None if value is None else inner(value, name)


def _list_of(inner, most: int):
    def check(value, name):
        if type(value) is not list or len(value) > most:
            raise _wrong(name)
        return [inner(v, name) for v in value]
    return check


def _mapping(check_for):
    """An object. check_for(key) gives the check of that key's value, or None for a key not known."""
    def check(value, name):
        if type(value) is not dict:
            raise _wrong(name)
        out = {}
        for key, one in value.items():
            path = f"{name}.{key}" if name else key
            inner = check_for(key)
            if inner is None:
                raise _bad(f"This setting is not known: {path[:80]}")
            out[key] = inner(one, path)
        return out
    return check


def _object(**checks):
    return _mapping(checks.get)


def _keyed(pattern: re.Pattern, inner):
    return _mapping(lambda key: inner if pattern.fullmatch(key) else None)


def _entry(inner):
    """A typed entry {value, at}: {value} as checked, or None if it is to be removed.

    The time the page sends is not used: the server sets it.
    """
    shape = _object(value=_or_none(inner), at=_or_none(_is(str)))

    def check(value, name):
        if value is None:
            return None
        entry = shape(value, name)
        if "value" not in entry:
            raise _wrong(f"{name}.value")
        return None if entry["value"] is None or entry["value"] == {} else {"value": entry["value"]}
    return check


_AMOUNT, _RATE, _COUNT = _number(-1e10, 1e10), _number(0, 1), _number(0, 1e10)
_PROJECTION = _keyed(MONTH, _object(ni=_AMOUNT, ni_capex=_AMOUNT, ni_capex_principal=_AMOUNT))
_LEASING = _object(prospects=_COUNT, applicants=_COUNT, signed=_COUNT, renewals=_COUNT, ntv=_COUNT, budgetOcc=_RATE)
_SETTINGS = _object(
    typed=_object(equity=_entry(_number(0, 1e10)), units=_entry(_whole(0, 10_000)),
                  prefRates=_entry(_list_of(_RATE, 4)), prefAmount=_entry(_AMOUNT),
                  prefBasis=_entry(_is(str, lambda v: v in ("30/360", "actual/360"))),
                  capexBudget=_keyed(YEAR, _entry(_keyed(ACCOUNT, _AMOUNT)))),
    principal=_keyed(MONTH, _AMOUNT),
    projections=_object(ops=_PROJECTION, inv=_PROJECTION),
    leasing=_object(months=_keyed(MONTH, _LEASING), prior=_or_none(_RATE), budget=_or_none(_RATE)),
    combineRent=_is(bool))


def _checked(settings) -> dict:
    """The settings as they will be stored, still without times."""
    if type(settings) is not dict:
        raise _bad(UNREADABLE)
    out = _SETTINGS(settings, "")
    typed = out.get("typed")
    if typed is not None:
        if "capexBudget" in typed:
            typed["capexBudget"] = {year: e for year, e in typed["capexBudget"].items() if e}
        out["typed"] = {field: entry for field, entry in typed.items() if entry}
    return out


def _values(settings: dict) -> tuple[dict, dict]:
    """What two settings are compared by: everything but the times and the entries that hold nothing."""
    return ({k: v for k, v in settings.items() if k != "typed"},
            {key: entry["value"] for key, entry in _typed(settings).items()})


def _save_settings(store: DataStore, body: dict) -> dict:
    code, was = body.get("code"), body.get("was")
    if not (isinstance(code, str) and code in runs.PROPERTIES):
        raise _bad("There is no such property")
    if type(was) is not dict:
        raise _bad(UNREADABLE)
    new = _checked(body.get("settings"))
    answer = {}

    def change(read):
        kept, stored = _settings(read, code)
        if _values(stored) == _values(new):  # saved already: an earlier answer may have been lost
            answer["settings"] = stored
            return {}
        if _values(was) != _values(stored):
            raise HttpError(409, CHANGED, settings=stored)
        now, before = stamp(), _typed(stored)
        for key, entry in _typed(new).items():
            old = before.get(key)
            entry["at"] = old["at"] if old and old.get("at") and old["value"] == entry["value"] else now
        if len(json.dumps(new)) > MAX_SETTINGS:
            raise _bad("These settings are too large to save.")
        answer["settings"] = new
        return {settings_path(code): file_bytes({**kept, "settings": new,
                                                 "capexHistory": kept.get("capexHistory") or {}})}

    store.commit(f"Setup: settings for {code}", change)
    return answer


# ------------------------------------------------------------------------------------------------- both
def save(store: DataStore, body: dict) -> dict:
    """A POST: an upload (it has `kind`) or one property's settings (it has `code`)."""
    if ("kind" in body) == ("code" in body):
        raise _bad(UNREADABLE)
    return _upload(store, body) if "kind" in body else _save_settings(store, body)


def read_setup(store: DataStore) -> dict:
    """What the Setup page shows. All from one commit; a file it lists but cannot read is a StorageError."""
    read = store.reader()
    with ThreadPoolExecutor(WORKERS) as pool:
        eq = pool.submit(_saved, read, _stem("eq", None))
        # a year without a file costs no call: the commit's list of files says so
        budgets = list(pool.map(lambda year: _saved(read, _stem("capex", year)), YEARS))
        settings = list(pool.map(lambda code: _settings(read, code)[1], runs.PROPERTIES))
        eq = eq.result()
    capex = {str(year): kept for year, kept in zip(YEARS, budgets) if kept}

    def about(kept):
        return {"file": kept["file"], "at": kept["at"]}

    return {"files": {"eq": eq and about(eq), "capex": {year: about(kept) for year, kept in capex.items()}},
            "settings": dict(zip(runs.PROPERTIES, settings)),
            "workbooks": {"eq": eq and eq["workbook"], "capex": {year: k["workbook"] for year, k in capex.items()}}}
