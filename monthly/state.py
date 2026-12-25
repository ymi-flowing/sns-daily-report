"""The state a report carries inside its own HTML: notes, settings, CapEx history and the two setup files.

It is read from the data branch when a report is opened; store is a github_store.DataStore. Standard
library only, and build_report.py also imports this file when it is run as a script.
"""
from __future__ import annotations

import hashlib
import json
import math
import re

if __package__:
    from .github_store import StorageError, json_file
    from .properties import Property, load_properties
else:  # build_report.py run as a script
    from github_store import StorageError, json_file
    from properties import Property, load_properties

OPEN = '<script id="report-state" type="application/json">'
CLOSE = "</script>"
REV_KEYS = ("notes", "settings", "capexHistory", "eq", "capex")
_ACCOUNT = re.compile(r"^\s*\d{4}-\d{4}")
_ACCOUNT_1750 = re.compile(r"^\s*1750-\d{4}")
# The headings the page reads in the EQ file, and the total labels it reads in the budget file.
_EQ_HEADS = re.compile(r"^(name|equity|units)$|pref rate|pref amount|monthly|30 days|31 days")
_TOTALS = ("total", "total projects", "total capex")


def script_json(data) -> str:
    """JSON that is safe inside a <script> element.

    Every "<" is escaped, so no text in the data can end the element, open a comment in it
    or look like one of the page's own tags.
    """
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    for char in ("<", "\u2028", "\u2029"):
        text = text.replace(char, f"\\u{ord(char):04x}")
    # half an emoji can be typed or pasted, and has no UTF-8 form: it is written as JSON's \\udxxx
    return text.encode("utf-8", "backslashreplace").decode("utf-8")


def set_state(html: str, state: dict) -> str:
    """The report with its state replaced."""
    start = html.find(OPEN)
    end = html.find(CLOSE, start)
    if start < 0 or end < 0:
        raise ValueError("This is not a report: it has no place for the state.")
    return html[:start + len(OPEN)] + script_json(state) + html[end:]


def _plain(value):
    """Whole numbers written one way: the page saves 5.0 as 5."""
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def state_rev(state: dict) -> str:
    """A fingerprint of what people can change in a report, whatever the order of the keys."""
    kept = {k: _plain(state.get(k)) for k in REV_KEYS}
    text = json.dumps(kept, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8", "backslashreplace")).hexdigest()


# ------------------------------------------------------------------------------------ on the data branch
def notes_path(code: str, month: str) -> str:
    return f"notes/{code}/{month}.json"


def settings_path(code: str) -> str:
    return f"settings/{code}.json"


def file_bytes(data) -> bytes:
    """JSON as it is kept on the data branch."""
    return json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8", "backslashreplace")


def read_object(read, path: str) -> dict:
    """The JSON object in a file, {} if there is none. StorageError if it holds anything else."""
    value = json_file(read, path, {})
    if not isinstance(value, dict):
        raise StorageError()
    return value


def _history(kept: dict) -> dict:
    """capexHistory of a settings file: month -> {run, amounts}."""
    history = kept.get("capexHistory") or {}
    if not (isinstance(history, dict) and all(isinstance(e, dict) and str(e.get("run")).isdecimal()
                                              and isinstance(e.get("amounts"), dict) for e in history.values())):
        raise StorageError()
    return history


def _setup(read, path: str, kind: str, prop: Property) -> dict | None:
    """A setup file cut to this property, with the time it was saved."""
    kept = json_file(read, path, None)
    if kept is None:
        return None
    try:
        return {"at": kept["at"], "workbook": only_property(kept["workbook"], kind, prop)}
    except (KeyError, TypeError, AttributeError, IndexError):
        raise StorageError() from None


def data_paths(code: str, month: str) -> tuple[str, ...]:
    """The files of the data branch the report of a property and month is read from."""
    return (notes_path(code, month), settings_path(code), "setup/eq-unit.json",
            f"setup/capex-budget-{month[:4]}.json")


def read_parts(read, prop: Property, month: str) -> dict:
    """What people can change in the report of a property and month, as its state carries it (REV_KEYS).

    read(path) gives a file of the data branch or None. The setup files are cut to this property,
    and the CapEx history ends with the report's month.
    """
    notes, settings, eq, capex = data_paths(prop.code, month)
    kept = read_object(read, settings)
    budget = _setup(read, capex, "capex", prop)
    return {"notes": read_object(read, notes),
            "settings": kept.get("settings") or {},
            "capexHistory": {m: entry["amounts"] for m, entry in _history(kept).items() if m <= month},
            "eq": _setup(read, eq, "eq", prop),
            "capex": budget and {"year": int(month[:4]), **budget}}


def load_state(store, meta: dict, mode: str, read=None) -> dict:
    """The state of the report a run built, as things are stored now. meta is the run's meta.json.

    read(path), if given, is used in place of the store's files: those of a commit being built on.
    """
    prop = load_properties()[meta["code"]]
    state = {"mode": mode,
             "property": {"code": prop.code, "name": prop.name, "region": prop.region, "eqName": prop.eq_name,
                          "capexColumn": prop.capex_column},
             "month": meta["month"], "run": str(meta["run"]), "version": None, "finalBy": None, "finalAt": None,
             # when the run built this draft: a run started again saves another one under the same id
             "builtAt": str(meta.get("built_at") or ""), "capexIncomplete": False,
             "warnings": list(meta.get("warnings") or []), **read_parts(read or store.reader(), prop, meta["month"])}
    state["rev"] = state_rev(state)
    return state


def capex_runs(store, code: str) -> dict[str, int]:
    """month -> the run whose CapEx is recorded for it."""
    history = _history(read_object(store.reader(), settings_path(code)))
    return {month: int(entry["run"]) for month, entry in history.items()}


def _spent(meta) -> tuple[str, str, dict] | None:
    """(month, run, amounts) from a run's meta.json, or None if it does not hold them."""
    try:
        month, run, amounts = meta["month"], str(meta["run"]), meta["capex"]
    except (KeyError, TypeError):
        return None
    if not (isinstance(month, str) and run.isdecimal() and isinstance(amounts, dict)
            and all(type(v) in (int, float) and math.isfinite(v) for v in amounts.values())):
        return None
    return month, run, amounts


def record_capex(store, code: str, metas: list) -> bool:
    """Keep what these runs spent in settings/<code>.json, the newest run of each month.

    metas are meta.json files of finished runs of this property. Each is checked on its own: False
    if one did not hold its figures. Nothing new means no commit.
    """
    path = settings_path(code)
    spent = [_spent(meta) for meta in metas]

    def with_newer(read):
        """The settings file with what is new in it, or None."""
        kept = read_object(read, path)
        history, changed = _history(kept), False
        for month, run, amounts in filter(None, spent):
            if month not in history or int(run) > int(history[month]["run"]):
                history[month], changed = {"run": run, "amounts": amounts}, True
        return {**kept, "capexHistory": history} if changed else None

    def change(read):
        data = with_newer(read)
        return {} if data is None else {path: file_bytes(data)}

    if with_newer(store.reader()) is not None:
        store.commit(f"CapEx by month for {code}", change)
    return all(spent)


# -------------------------------------------------------------------------------------- the setup files
def only_property(workbook: dict, kind: str, prop: Property) -> dict:
    """A copy of the EQ file ("eq") or CapEx budget file ("capex") holding nothing about other properties.

    Only the table the report reads is kept, from one sheet, with everything outside the
    property's own row or column left empty. Rows and columns stay where they were.
    """
    if kind not in ("eq", "capex"):
        raise ValueError(f"Unknown setup file: {kind}")
    cut = _cut_eq if kind == "eq" else _cut_capex
    # The same choice of sheet as the page makes: visible ones first, and "Summary" for the budget.
    sheets = sorted(workbook["sheets"], key=lambda s: (bool(s["hidden"]), kind == "capex" and not _same(s["name"], "Summary")))
    for sheet in sheets:
        rows = cut(sheet["rows"], prop)
        if rows is not None:
            return {"file": workbook["file"], "sheets": [{**sheet, "rows": _trim(rows)}]}
    return {"file": workbook["file"], "sheets": []}


def _text(v) -> str:
    return "" if v is None else str(v).strip()


def _same(a, b) -> bool:
    return _text(a).casefold() == _text(b).casefold()


def _trim(rows: list[list]) -> list[list]:
    for row in rows:
        while row and row[-1] is None:
            row.pop()
    while rows and not rows[-1]:
        rows.pop()
    return rows


def _keep(row, columns) -> list:
    """The row with every column but these emptied."""
    return [v if c in columns else None for c, v in enumerate(row or [])]


def _cut_eq(rows, prop: Property) -> list[list] | None:
    """The header row and the property's row; None if the sheet is not an EQ file."""
    for h, row in enumerate(rows):
        heads = [_text(v).casefold() for v in row or []]
        if {"name", "equity", "units"} <= set(heads):
            break
    else:
        return None
    columns = {c for c, head in enumerate(heads) if _EQ_HEADS.search(head)}
    name = heads.index("name")
    out = [[] for _ in rows]
    out[h] = _keep(rows[h], columns)
    for r in range(h + 1, len(rows)):
        row = rows[r] or []
        if len(row) > name and _same(row[name], prop.eq_name):
            out[r] = _keep(row, columns)
            break
    return out


def _cut_capex(rows, prop: Property) -> list[list] | None:
    """The account labels and the property's column; None if the sheet is not a budget summary."""
    if not any(_text(v) == "Total Capex" for row in rows for v in row or []):
        return None
    first, label = next(((r, c) for r, row in enumerate(rows) for c, v in enumerate(row or [])
                         if isinstance(v, str) and _ACCOUNT_1750.match(v)), (None, None))
    if first is None:
        return None
    head = next((r for r in range(first - 1, -1, -1)
                 if any(isinstance(v, str) and v.strip() for v in (rows[r] or [])[label + 1:])), None)
    if head is None:
        return None
    column = next((c for c, v in enumerate(rows[head]) if c > label and _same(v, prop.capex_column)), None)
    last = next((r for r in range(first, len(rows))
                 if len(rows[r] or []) > label and _same(rows[r][label], "Total Capex")), len(rows) - 1)

    out = [[] for _ in rows]
    out[head] = _keep(rows[head], {column})
    projects = False
    for r in range(head + 1, last + 1):
        row = rows[r] or []
        text = _text(row[label]) if len(row) > label else ""
        value = row[column] if column is not None and len(row) > column else None
        heading = not projects and text.casefold().startswith("project")
        projects = projects or heading
        # Other text, such as a project's name, can say which property it is about:
        # it stays only next to an amount of this property's own.
        if _ACCOUNT.match(text) or text.casefold() in _TOTALS or heading or (isinstance(value, (int, float)) and value):
            out[r] = _keep(row, {label, column})
    return out
