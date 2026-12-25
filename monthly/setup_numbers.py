"""The figures in the setup files in use, and the numbers the reports use now: a typed value where one
counts, else the file's.

The cells are found as parsePropertyBook and parseCapexBudget of engine.js find them, and a typed value
counts as in its typedValue. Change them together.
"""
from __future__ import annotations

import datetime as dt
import math
import re

from . import runs
from .properties import Property
from .state import _same, _text, only_property

# what engine.js looks for in the headings of the EQ file
EQ_COLUMNS = {"equity": "^equity$", "units": "^units$", "rate": "pref rate", "amount": "pref amount",
              "monthly": "monthly", "days": "30 days|31 days"}
NEVER = dt.datetime.min.replace(tzinfo=dt.timezone.utc)


# -------------------------------------------------------------------------------------------- in the files
def cell_number(v) -> float | None:
    """The number in a cell, or in text that is wholly a number such as "$1,200" or "(5)"; else None."""
    if type(v) in (int, float):
        return v
    if not isinstance(v, str):
        return None
    text = re.sub(r"[$,\s]", "", v)
    if re.fullmatch(r"\(.*\)", text):
        text = "-" + text[1:-1]
    return float(text) if re.fullmatch(r"-?([0-9]+(\.[0-9]*)?|\.[0-9]+)", text) else None


def eq_cells(workbook: dict, prop: Property) -> dict | None:
    """The property's cells of an EQ file, named as in EQ_COLUMNS; None if it is not in the file."""
    sheets = only_property(workbook, "eq", prop)["sheets"]
    rows = [row for row in sheets[0]["rows"] if row] if sheets else []
    if len(rows) < 2:  # the headings and nothing for this property
        return None
    heads, row = [_text(v).casefold() for v in rows[0]], rows[1]
    columns = {field: next((c for c, head in enumerate(heads) if re.search(words, head)), None)
               for field, words in EQ_COLUMNS.items()}
    return {field: row[c] if c is not None and c < len(row) else None for field, c in columns.items()}


def budget_cells(workbook: dict, prop: Property) -> list[tuple] | None:
    """(the row in Excel, "account" or "project", its label, the value) for each cell of the property's
    column in a budget file; None if it has no column there.
    """
    cut = only_property(workbook, "capex", prop)["sheets"]
    if not cut:
        return None
    rows = next(s["rows"] for s in workbook["sheets"] if s["name"] == cut[0]["name"])
    first, label = next((r, c) for r, row in enumerate(rows) for c, v in enumerate(row)
                        if isinstance(v, str) and re.match(r"\s*1750-[0-9]{4}", v))
    head = next((r for r in range(first - 1, -1, -1)
                 if any(isinstance(v, str) and v.strip() for v in rows[r][label + 1:])), None)
    columns = [c for c, v in enumerate(rows[head] if head is not None else [])
               if c > label and isinstance(v, str) and _same(v, prop.capex_column)]
    if not columns:
        return None
    out, mode = [], "account"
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
            out += [(r + 1, mode, text, rows[r][c] if c < len(rows[r]) else None) for c in columns]
    return out


# ---------------------------------------------------------------------------------------------- in use now
def _time(at) -> dt.datetime:
    try:
        time = dt.datetime.fromisoformat(at)
    except (TypeError, ValueError):
        return NEVER
    return time if time.tzinfo else time.replace(tzinfo=dt.timezone.utc)


def _counts(entry: dict | None, kept: dict | None, found: bool) -> bool:
    """A typed value counts when it is newer than the file, or when the file has nothing for the property."""
    return entry is not None and (not found or _time(entry.get("at")) > _time(kept["at"]))


def _rates(v) -> list[float]:
    """As parseRates of engine.js: 0.06, 6 and "6% & 6.5%"."""
    found = [v] if type(v) in (int, float) else [n for n in map(float, re.findall(r"[0-9]*\.?[0-9]+", _text(v))) if n > 0]
    return [n / 100 if n > 1 else n for n in found]


def eq_now(kept: dict | None, typed: dict) -> dict:
    """{property code: {equity, units, prefRates, prefAmount, prefBasis}}, each if there is one.

    kept is the EQ file in use or None; typed is {property code: {(field,): its typed entry}}.
    """
    out = {}
    for code, prop in runs.PROPERTIES.items():
        cells, row = eq_cells(kept["workbook"], prop) if kept else None, {}
        if cells:
            by_days = type(cells["days"]) in (int, float) and type(cells["monthly"]) not in (int, float)
            row = {"equity": cell_number(cells["equity"]), "units": int(cell_number(cells["units"]) or 0),
                   "prefRates": _rates(cells["rate"]), "prefAmount": cell_number(cells["amount"]) or 0,
                   "prefBasis": "actual/360" if by_days else "30/360"}
        for field in ("equity", "units", "prefRates", "prefAmount", "prefBasis"):
            entry = typed[code].get((field,))
            if _counts(entry, kept, cells is not None):
                row[field] = entry["value"]
        out[code] = row
    return out


def budget_now(kept: dict | None, typed: dict, year: int) -> dict:
    """The budget of a year as setup_files.capex_file takes it: {accounts, names, projects}.

    kept is that year's file or None; typed is {property code: {("capexBudget", year): its typed entry}}.
    What is typed replaces the accounts only; projects are in the file alone.
    """
    accounts, names, projects = {}, {}, {}
    for code, prop in runs.PROPERTIES.items():
        cells = budget_cells(kept["workbook"], prop) if kept else None
        own = {}
        for _, kind, label, value in cells or ():
            there = type(value) in (int, float)
            if kind == "project":
                amounts = projects.setdefault(label, {})
                if there:
                    amounts[code] = value
                continue
            account, name = label[:9], label[9:].strip()
            names[account] = name
            if there:
                own[account] = math.floor(value * 100 + 0.5) / 100  # to the cent, as engine.js reads it
        entry = typed[code].get(("capexBudget", str(year)))
        if _counts(entry, kept, cells is not None):
            own = entry["value"]
        for account, value in own.items():
            accounts.setdefault(account, {})[code] = value
    return {"accounts": accounts, "names": names, "projects": projects}
