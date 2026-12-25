"""What the Setup page saves: the EQ file, the yearly CapEx budget files and what is typed for a property.

An upload is checked and shown, and saved only when confirmed: the file as it is (setup/<name>.xlsx)
and the copy the reports are read from (setup/<name>.json). The same commit removes the typed values
the file takes over from. A typed value carries the time the server saw it change, which engine.js
compares with the file's.
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import io
import json
import re
import unicodedata
import zipfile
from concurrent.futures import ThreadPoolExecutor

from . import runs, web
from .build_report import TooManyCells, TooMuchText, detect, read_upload
from .github_store import DataStore, StorageError, json_file
from .reports import MONTH, WORKERS, XLSX
from .state import _same, _text, file_bytes, only_property, read_object, script_json, settings_path
from .web import HttpError

MB = 1024 * 1024
MAX_FILE, MAX_UNPACKED = 3 * MB, 10 * MB
MAX_CELLS = 500_000
MAX_SHEETS = 60
MAX_WORKBOOK = 1_500_000  # bytes of the JSON copy: every answer must stay under Vercel's 4.5 MB
MAX_SETTINGS = 200_000    # bytes of one property's settings
MAX_NAME = 120            # characters of a file name
YEARS = range(2020, 2101)
# kind -> what detect() calls the file, and what people call it
KINDS = {"eq": ("propbook", "an EQ Unit file"), "capex": ("capexbudget", "a CapEx budget file")}
EQ_FIELDS = ("equity", "units", "prefRates", "prefAmount", "prefBasis")
ACCOUNT = re.compile(r"[0-9]{4}-[0-9]{4}")
# the start of a cell and of a sheet in the XML of an .xlsx, with or without a prefix
CELL_TAG = re.compile(rb"<(?:[^\s<>/:]+:)?c[\s/>]")
SHEET_TAG = re.compile(rb"<(?:[^\s<>/:]+:)?sheet[\s/>]")
YEAR = re.compile(r"20[2-9][0-9]|2100")
UNREADABLE = "That request could not be read"
CANNOT_OPEN = "This file could not be opened."
FAR_CELLS = ("This file is too large to read. Delete the empty rows and columns at the end of each sheet "
             "and try again.")
TOO_MUCH = "This file holds too much to be used. Remove the sheets that are not needed and try again."
STALE_PREVIEW = "Something changed since you checked this file. Check it again and confirm."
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
    """Unpack the whole file and count, before openpyxl builds anything from it.

    The sizes a zip states cannot be believed. A row is built whole, so cells are counted here too.
    """
    total = cells = sheets = 0
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            for info in archive.infolist():
                # zipfile unpacks these two a bounded piece at a time; the others it does not
                if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    raise _bad(CANNOT_OPEN)
                with archive.open(info) as member:
                    data = member.read(MAX_UNPACKED - total + 1)
                total += len(data)
                if total > MAX_UNPACKED:
                    raise _bad("This file is too large once unpacked.")
                cells += sum(1 for _ in CELL_TAG.finditer(data))
                sheets += sum(1 for _ in SHEET_TAG.finditer(data))
    except runs.BAD_FILE:
        raise _bad(CANNOT_OPEN) from None
    if sheets > MAX_SHEETS:  # each sheet is opened on its own, even if many are the same one
        raise _bad("This file has too many sheets. Remove the ones that are not needed and try again.")
    if cells > MAX_CELLS:
        raise _bad(FAR_CELLS)


def _workbook(content: bytes, name: str) -> dict:
    _check_unpacked(content)
    try:
        workbook = read_upload(content, name, MAX_CELLS, MAX_WORKBOOK)
    except TooManyCells:
        raise _bad(FAR_CELLS) from None
    except TooMuchText:
        raise _bad(TOO_MUCH) from None
    except Exception:  # openpyxl raises many kinds of error for a damaged file
        raise _bad(CANNOT_OPEN) from None
    if len(script_json(workbook).encode("utf-8")) > MAX_WORKBOOK:
        raise _bad(TOO_MUCH)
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
        name = prop.eq_name if kind == "eq" else prop.capex_column
        sheets = only_property(workbook, kind, prop)["sheets"]
        found[code] = any(_same(v, name) for s in sheets for row in s["rows"] for v in row)
    return found


def _check_tabs(workbook: dict) -> None:
    """Of several budget tabs the report reads the one called Summary, so there must be one."""
    tabs = [s["name"] for s in workbook["sheets"] if not s["hidden"] and detect(s["rows"]) == "capexbudget"]
    if len(tabs) > 1 and not any(_same(tab, "Summary") for tab in tabs):
        raise _bad("This file has several budget tabs. Name the one to use Summary and try again.")


# ------------------------------------------------------------------------------- the figures in a file
# The cells are found as parsePropertyBook and parseCapexBudget of engine.js find them. The engine
# reads what it can of a cell and takes the rest for 0 or leaves it out; here that is refused.
def _cell_number(v) -> float | None:
    """The number in a cell, or in text that is wholly a number such as "$1,200" or "(5)"; else None."""
    if type(v) in (int, float):
        return v
    if not isinstance(v, str):
        return None
    text = re.sub(r"[$,\s]", "", v)
    if re.fullmatch(r"\(.*\)", text):
        text = "-" + text[1:-1]
    return float(text) if re.fullmatch(r"-?([0-9]+(\.[0-9]*)?|\.[0-9]+)", text) else None


def _rates_fine(v) -> bool:
    """A blank cell (no pref), or up to four rates from 0 to 1, written as 0.06 or 6%."""
    if type(v) in (int, float):
        return 0 <= v <= 100  # parseRates takes more than 1 for a percentage
    if not isinstance(v, str):
        return v is None
    rate = r"([0-9]*\.?[0-9]+)\s*(%?)"
    between = r"\s*(?:&|\+|;|,\s|and\s)\s*"
    text = v.strip()
    if text and not re.fullmatch(f"{rate}(?:{between}{rate}){{0,3}}", text):
        return False
    # "0.5%" would be read as 0.5, so a % goes only with more than 1
    return all(float(n) <= 100 and not (percent and float(n) <= 1) for n, percent in re.findall(rate, text))


def _check_eq(workbook: dict) -> None:
    for prop in runs.PROPERTIES.values():
        sheets = only_property(workbook, "eq", prop)["sheets"]
        rows = [row for row in sheets[0]["rows"] if row] if sheets else []
        if len(rows) < 2:  # the headings and nothing for this property
            continue
        heads, row = [_text(v).casefold() for v in rows[0]], rows[1]

        def cell(words: str):
            column = next((c for c, head in enumerate(heads) if re.search(words, head)), None)
            return row[column] if column is not None and column < len(row) else None

        for field, high in (("equity", 1e10), ("units", 10_000)):
            value = cell(f"^{field}$")
            if _text(value) == "":
                raise _bad(f"{prop.name} has no {field} in this file.")
            number = _cell_number(value)
            if number is None or not 0 <= number <= high or (field == "units" and number != int(number)):
                raise _bad(f"The {field} of {prop.name} in this file {'are' if field == 'units' else 'is'} not right.")
        if not _rates_fine(cell("pref rate")):
            raise _bad(f"The pref rate of {prop.name} in this file is not right.")
        amount = cell("pref amount")
        number = _cell_number(amount)
        if _text(amount) and (number is None or not 0 <= number <= 1e10):
            raise _bad(f"The pref amount of {prop.name} in this file is not right.")


def _check_budget(workbook: dict) -> None:
    for prop in runs.PROPERTIES.values():
        cut = only_property(workbook, "capex", prop)["sheets"]
        if not cut:
            continue
        rows = next(s["rows"] for s in workbook["sheets"] if s["name"] == cut[0]["name"])
        first, label = next((r, c) for r, row in enumerate(rows) for c, v in enumerate(row)
                            if isinstance(v, str) and re.match(r"\s*1750-[0-9]{4}", v))
        head = next((r for r in range(first - 1, -1, -1)
                     if any(isinstance(v, str) and v.strip() for v in rows[r][label + 1:])), None)
        columns = [c for c, v in enumerate(rows[head] if head is not None else [])
                   if c > label and isinstance(v, str) and _same(v, prop.capex_column)]
        if not columns:
            continue
        mode, amounts = "account", 0
        for r in range(first, len(rows)):
            text = _text(rows[r][label]) if label < len(rows[r]) else ""
            word = text.casefold()
            if word in ("total projects", "total capex"):
                break
            if word == "total":
                mode = None
            elif word.startswith("project"):
                mode = "project"
            elif mode == "project" and text or mode == "account" and re.match(r"[0-9]{4}-[0-9]{4}\s", text):
                for value in (rows[r][c] for c in columns if c < len(rows[r])):
                    if _text(value) == "":
                        continue
                    if type(value) not in (int, float) or not -1e10 <= value <= 1e10:
                        raise _bad(f"The budget of {prop.name} in this file is not a number in row {r + 1}.")
                    amounts += mode == "account"
        if not amounts:
            raise _bad(f"{prop.name} has no budget amount in this file.")


# ------------------------------------------------------------------------------------ preview, confirm
def _preview(read, kind: str, year: int | None, content: bytes, workbook: dict, found: dict):
    """(what the page is shown, whether this very file is the one in use, the settings files that change).

    The last is {code: the settings file without the typed values the upload takes over from}.
    """
    stem = _stem(kind, year)
    current = _saved(read, stem)
    same = current is not None and read(f"{stem}.xlsx") == content
    lost, replaces, changed = [], [], {}
    if not same:
        before = _found(current["workbook"], kind) if current else {}
        lost = [code for code, there in found.items() if before.get(code) and not there]
        keys = [(field,) for field in EQ_FIELDS] if kind == "eq" else [("capexBudget", str(year))]
        codes = [code for code, there in found.items() if there]
        with ThreadPoolExecutor(WORKERS) as pool:
            stored = list(pool.map(lambda code: _settings(read, code), codes))
        for code, (kept, settings) in zip(codes, stored):
            typed = _typed(settings)
            taken = [key for key in keys if key in typed]
            replaces += [{"code": code, "field": key[0], "value": typed[key]["value"]} for key in taken]
            if taken:
                changed[code] = {**kept, "settings": _without(settings, taken)}
    basis = json.dumps([replaces, current and current["at"]], sort_keys=True)
    seen = hashlib.sha256(basis.encode("utf-8")).hexdigest()
    return {"workbook": workbook, "found": found, "lost": lost, "replaces": replaces, "seen": seen}, same, changed


def _without(settings: dict, keys: list) -> dict:
    """The settings without these typed entries (keys as _typed names them)."""
    typed = dict(settings["typed"])
    for key in keys:
        if len(key) == 1:
            del typed[key[0]]
            continue
        field, year = key
        typed[field] = {y: entry for y, entry in typed[field].items() if y != year}
        if not typed[field]:
            del typed[field]
    return {**settings, "typed": typed}


def _upload(store: DataStore, body: dict) -> dict:
    kind, year, confirm = body.get("kind"), body.get("year"), body.get("confirm", False)
    if not (isinstance(kind, str) and kind in KINDS and type(confirm) is bool):
        raise _bad(UNREADABLE)
    if kind == "capex" and not (type(year) is int and year in YEARS):
        raise _bad(f"Choose the year of the budget, from {YEARS[0]} to {YEARS[-1]}.")
    if kind == "eq" and year is not None:
        raise _bad("An EQ Unit file has no year.")
    seen = body.get("seen")
    if confirm and not isinstance(seen, str):
        raise _bad(UNREADABLE)
    name, content = _file_name(body.get("file")), _content(body.get("data"))
    workbook = _workbook(content, name)
    _check_kind(workbook, kind)
    if kind == "capex":
        _check_tabs(workbook)
    found = _found(workbook, kind)
    if not any(found.values()):
        raise _bad("None of the nine properties is in this EQ Unit file." if kind == "eq" else
                   "None of the nine properties has a column in this CapEx budget file.")
    (_check_eq if kind == "eq" else _check_budget)(workbook)

    if not confirm:
        return _preview(store.reader(), kind, year, content, workbook, found)[0]
    stem, answer = _stem(kind, year), {}

    def change(read):
        preview, same, changed = _preview(read, kind, year, content, workbook, found)
        if not same and preview["seen"] != seen:
            raise HttpError(409, STALE_PREVIEW, **preview)
        answer.update(preview, saved=True)
        if same:  # in use already: an earlier answer may have been lost
            return {}
        kept = {"at": stamp(), "file": name, "workbook": workbook}
        return {f"{stem}.xlsx": content, f"{stem}.json": file_bytes(kept),
                **{settings_path(code): file_bytes(data) for code, data in changed.items()}}

    store.commit("Setup: EQ file" if kind == "eq" else f"Setup: CapEx budget {year}", change)
    return answer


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
    # the files as they are now, so that the page can notice a newer upload
    return {**answer, "files": _files(*_setup_files(store.reader()))}


# ------------------------------------------------------------------------------------------------- both
def save(store: DataStore, body: dict) -> dict:
    """A POST: an upload (it has `kind`) or one property's settings (it has `code`)."""
    if ("kind" in body) == ("code" in body):
        raise _bad(UNREADABLE)
    return _upload(store, body) if "kind" in body else _save_settings(store, body)


def _setup_files(read) -> tuple[dict | None, dict]:
    """(the EQ file in use or None, {year: the budget file of that year})."""
    with ThreadPoolExecutor(WORKERS) as pool:
        eq = pool.submit(_saved, read, _stem("eq", None))
        # a year without a file costs no call: the commit's list of files says so
        budgets = list(pool.map(lambda year: _saved(read, _stem("capex", year)), YEARS))
        return eq.result(), {str(year): kept for year, kept in zip(YEARS, budgets) if kept}


def _files(eq: dict | None, capex: dict) -> dict:
    def about(kept):
        return {"file": kept["file"], "at": kept["at"]}

    return {"eq": eq and about(eq), "capex": {year: about(kept) for year, kept in capex.items()}}


def read_setup(store: DataStore) -> dict:
    """What the Setup page shows. All from one commit; a file it lists but cannot read is a StorageError."""
    read = store.reader()
    eq, capex = _setup_files(read)
    with ThreadPoolExecutor(WORKERS) as pool:
        settings = list(pool.map(lambda code: _settings(read, code)[1], runs.PROPERTIES))
    return {"files": _files(eq, capex),
            "settings": dict(zip(runs.PROPERTIES, settings)),
            "workbooks": {"eq": eq and eq["workbook"], "capex": {year: k["workbook"] for year, k in capex.items()}}}


def _download(store: DataStore, query: dict):
    """The .xlsx in use, byte for byte as it was uploaded, under its own name."""
    kind, year = query.get("file"), query.get("year")
    if kind == "eq" and set(query) == {"file"}:
        stem, missing = _stem(kind, None), "There is no EQ file yet."
    elif kind == "capex" and set(query) == {"file", "year"} and YEAR.fullmatch(year):
        stem, missing = _stem(kind, int(year)), f"There is no {year} budget yet."
    else:
        raise _bad(UNREADABLE)
    read = store.reader()
    kept = _saved(read, stem)
    if kept is None:
        raise HttpError(404, missing)
    content = read(f"{stem}.xlsx")
    if content is None:  # the copy is there, so the file should be
        raise StorageError()
    return 200, content, {"Content-Type": XLSX, "Content-Disposition": web.attachment(kept["file"])}


def answer_get(store: DataStore, query: dict, accept: str):
    """A GET: one file to download, or with no parameters what the page shows, compressed if accepted."""
    if query:
        return _download(store, query)
    body, headers = read_setup(store), {"Vary": "Accept-Encoding"}
    if not web.takes_gzip(accept):
        return 200, body, headers
    data = gzip.compress(json.dumps(body).encode("utf-8"), 6, mtime=0)
    return 200, data, {**headers, "Content-Type": "application/json", "Content-Encoding": "gzip"}
