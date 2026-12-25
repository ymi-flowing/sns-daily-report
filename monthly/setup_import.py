"""Read the app's own Excel files (setup_files.py) back in, turned into the layouts engine.js reads.

A file is known by its headings. What is not clear is refused with a sentence that names the cell or
the property; nothing in the table is left out silently. Totals and "Pref per month" are not read.
"""
from __future__ import annotations

import re
from decimal import Decimal

from openpyxl.utils import get_column_letter

from . import runs
from .properties import Property, matches_name
from .setup_files import (ACCOUNT, ACCOUNTS, BASES, EQ_HEADS, PREF_MONTH, PROJECTS, PROPERTY, TOTAL_ACCOUNTS,
                          TOTAL_CAPEX, TOTAL_PROJECTS, YEAR, YEARS)
from .state import _same, _text
from .web import HttpError

KNOWN_EQ_HEADS = ("Name", "Equity", "Units", "Pref rate", "Pref amount", "Principal paid monthly",
                  "Principal paid (30 days)", "Principal paid (31 days)")
AGAIN = " Download the file again and fill in that one."
NO_NUMBERS = "This file has no numbers yet. Fill it in and import it again."
MOST, MOST_UNITS = 1e10, 10_000
NUMBER = re.compile(r"(-?)(\$?)\s*((?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?|\.[0-9]+)\s*(%?)")
ACCOUNT_LABEL = re.compile(r"(1750-[0-9]{4})\s+\S.*", re.S)
# engine.js takes these for the start or the end of a block, or for the name of an account
NOT_A_PROJECT = re.compile(r"project|total|[0-9]{4}-[0-9]{4}", re.I)


def _bad(message: str) -> HttpError:
    return HttpError(400, message)


# ------------------------------------------------------------------------------------------ finding a table
def _is_eq_head(row: list) -> bool:
    words = {_text(v).casefold() for v in row}
    return {"property", "equity", "units"} <= words and "name" not in words


def _is_capex_head(row: list) -> bool:
    return any(_same(v, ACCOUNT) for v in row) and any(_property(_text(v)) for v in row)


def _tables(workbook: dict, kind: str) -> list[tuple[list, int]]:
    """(rows, the heading row) of each visible tab that holds the app's own table."""
    is_head = _is_eq_head if kind == "eq" else _is_capex_head
    found = []
    for sheet in workbook["sheets"]:
        head = next((r for r, row in enumerate(sheet["rows"]) if is_head(row)), None)
        if head is not None and not sheet["hidden"]:
            found.append((sheet["rows"], head))
    return found


def is_own_file(workbook: dict, kind: str) -> bool:
    return bool(_tables(workbook, kind))


def to_known_layout(workbook: dict, kind: str, year: int | None = None) -> dict:
    """The app's own file as today's EQ file or budget Summary; any other workbook as it is.

    year is the one chosen on the page, which the budget file must be for. HttpError 400 for a file
    of ours that is not clear.
    """
    tables = _tables(workbook, kind)
    if not tables:
        return workbook
    if len(tables) > 1:
        raise _bad("This file has the table on two tabs. Delete one of them and try again.")
    rows, head = tables[0]
    name, known = ("Sheet1", _eq(rows, head)) if kind == "eq" else ("Summary", _capex(rows, head, year))
    return {"file": workbook["file"], "sheets": [{"name": name, "hidden": False, "rows": known}]}


# --------------------------------------------------------------------------------------------------- cells
def _at(r: int, c: int) -> str:
    return f"{get_column_letter(c + 1)}{r + 1}"


def _value(rows: list, r: int, c: int):
    return rows[r][c] if c < len(rows[r]) else None


def _filled(rows: list, r: int) -> list[int]:
    return [c for c, v in enumerate(rows[r]) if _text(v)]


def _shown(v) -> str:
    """A cell's value as a sentence quotes it."""
    text = v["__date"] if isinstance(v, dict) else str(v).upper() if isinstance(v, bool) else " ".join(_text(v).split())
    return text if len(text) <= 60 else text[:60] + "..."


def _only_in(columns, rows: list, r: int) -> None:
    for c in _filled(rows, r):
        if c not in columns:
            raise _bad(f"Cell {_at(r, c)} is outside the table. Fill in only the light yellow cells.")


def _property(text: str) -> Property | None:
    return next((prop for prop in runs.PROPERTIES.values() if matches_name(prop, text)), None)


def _known_property(rows: list, r: int, c: int, seen: dict) -> Property:
    """The property a cell names. seen: {code: the cell it was named in}."""
    text = _value(rows, r, c)
    prop = _property(_text(text))
    if prop is None:
        raise _bad(f'Cell {_at(r, c)} holds "{_shown(text)}", which is not the full name of a property in the app.')
    _once(seen, prop.code, prop.name, _at(r, c))
    return prop


def _once(seen: dict, key: str, what: str, cell: str) -> None:
    if key in seen:
        raise _bad(f"{what} is there twice, in cells {seen[key]} and {cell}.")
    seen[key] = cell


def _parsed(v) -> tuple[float, str] | None:
    """(the number in a cell, the sign written with it: "$", "%" or ""), or None if it is not clear."""
    if type(v) in (int, float):
        return v, ""
    found = NUMBER.fullmatch(v.strip()) if isinstance(v, str) else None
    if not found or found[2] and found[4]:
        return None
    number = float(found[1] + found[3].replace(",", ""))
    return number / 100 if found[4] else number, found[2] or found[4]


def _amount(v, cell: str, what: str, most: float = MOST) -> float | None:
    """The number in a cell of the table, or None if it is empty."""
    if not _text(v):
        return None
    number, sign = _parsed(v) or (None, "")
    if number is None or sign == "%":
        raise _bad(f'Cell {cell} ({what}) holds "{_shown(v)}", which is not a number.')
    if number < 0:
        raise _bad(f"Cell {cell} ({what}) must be 0 or more.")
    if number > most:
        raise _bad(f"Cell {cell} ({what}) is too large.")
    return number


def _rate(v, cell: str, what: str) -> float | None:
    if not _text(v):
        return None
    number, sign = _parsed(v) or (None, "")
    if number is None or sign == "$" or not 0 <= number <= 1:
        raise _bad(f"Cell {cell} ({what}) must be a percentage from 0% to 100%, such as 6%.")
    return number


# --------------------------------------------------------------------------------------------- the EQ file
def _eq(rows: list, head: int) -> list[list]:
    columns = _eq_columns(rows, head)
    known, seen = [list(KNOWN_EQ_HEADS)], {}
    for r in range(head + 1, len(rows)):
        cells = {field: _value(rows, r, c) for field, c in columns.items()}
        cells.pop("month", None)
        _only_in(columns.values(), rows, r)
        if not any(_text(v) for v in cells.values()):
            continue
        if not _text(cells["property"]):
            raise _bad(f"Cell {_at(r, columns['property'])} is empty, and there are numbers in its row.")
        prop = _known_property(rows, r, columns["property"], seen)
        if any(_text(v) for field, v in cells.items() if field != "property"):
            known.append(_eq_row(prop, cells, {field: _at(r, c) for field, c in columns.items()}))
    for code, prop in runs.PROPERTIES.items():
        if code not in seen:
            raise _bad(f"The row of {prop.name} is missing.{AGAIN}")
    if len(known) == 1:
        raise _bad(NO_NUMBERS)
    return known


def _eq_columns(rows: list, head: int) -> dict[str, int]:
    """field -> its column; also "property", and "month" if Pref per month is there."""
    fields = {text.casefold(): field for field, text in {"property": PROPERTY, **EQ_HEADS}.items()}
    columns = {}
    for c in _filled(rows, head):
        text = " ".join(_text(rows[head][c]).casefold().split())
        field = "month" if text.startswith(PREF_MONTH.casefold()) else fields.get(text)
        if field is None or field in columns:
            raise _bad(f'Cell {_at(head, c)} holds "{_shown(rows[head][c])}", which is not a heading of this file.{AGAIN}')
        columns[field] = c
    for field, text in EQ_HEADS.items():
        if field not in columns:
            raise _bad(f'The heading "{text}" is missing in row {head + 1}.{AGAIN}')
    return columns


def _eq_row(prop: Property, cells: dict, at: dict) -> list:
    """A property's row in today's layout. Which "Principal paid" column is filled says how the pref is calculated."""
    def named(field: str) -> tuple:
        return cells[field], at[field], f"{EQ_HEADS[field].lower()} of {prop.name}"

    equity, units, amount = _amount(*named("equity")), _amount(*named("units"), MOST_UNITS), _amount(*named("amount"))
    if units is not None and units != int(units):
        raise _bad(f"Cell {at['units']} (units of {prop.name}) must be a whole number.")
    rates = [rate for rate in (_rate(*named("rate1")), _rate(*named("rate2"))) if rate is not None]
    if amount and not rates:
        raise _bad(f"{prop.name} has a pref amount but no pref rate. Fill in cell {at['rate1']} or empty cell {at['amount']}.")
    if any(rates) and amount is None:
        raise _bad(f"{prop.name} has a pref rate but no pref amount. Fill in cell {at['amount']} or empty the rate.")
    chosen = next((basis for label, basis in BASES.items() if _same(cells["basis"], label)), None)
    if chosen is None and (_text(cells["basis"]) or any(rates) or amount):
        raise _bad(f"Cell {at['basis']} (pref calculated of {prop.name}) must be {' or '.join(BASES)}.")

    year = (amount or 0) * sum(rates)
    paid = [None, year * 30 / 360, year * 31 / 360] if chosen == "actual/360" else [year / 12] if any(rates) else []
    return [prop.eq_name, equity, units and int(units), _rates_text(rates), amount, *paid]


def _rates_text(rates: list[float]):
    """One rate as a number, two as "0.06 & 0.065"."""
    above = [rate for rate in rates if rate]
    if len(above) == 2:
        return " & ".join(format(Decimal(repr(float(rate))), "f") for rate in above)
    return above[0] if above else 0 if rates else None


# --------------------------------------------------------------------------------------- the CapEx budget
def _capex(rows: list, head: int, year: int | None) -> list[list]:
    _check_year(rows, head, year)
    label = next(c for c, v in enumerate(rows[head]) if _same(v, ACCOUNT))
    seen = {}
    props = {c: _known_property(rows, head, c, seen) for c in _filled(rows, head) if c != label}
    for code, prop in runs.PROPERTIES.items():
        if code not in seen:
            raise _bad(f"The column of {prop.name} is missing.{AGAIN}")
    end_accounts, start_projects, end_projects, end = _marks(rows, head, label)
    for r in range(end_accounts, len(rows)):
        if r in (end_accounts, end_projects, end):
            _only_in({label, *props}, rows, r)
        elif r == start_projects:
            _only_in({label}, rows, r)
        elif not start_projects < r < end_projects:  # between the blocks, or below the table
            _only_in((), rows, r)

    accounts = _accounts(_block(rows, head + 1, end_accounts, label, props, ""), label)
    projects = _projects(_block(rows, start_projects + 1, end_projects, label, props, "project "), label)
    used = [c for c in props if any(amounts[c] is not None for _, _, amounts in (*accounts, *projects))]
    if not used:
        raise _bad(NO_NUMBERS)

    def known(block):
        return [[text, *[amounts[c] for c in used]] for _, text, amounts in block]

    return [[None, *[props[c].capex_column for c in used]], *known(accounts), ["Total"], ["Project"], *known(projects),
            ["Total Projects"], ["Total Capex"]]


def _check_year(rows: list, head: int, year: int | None) -> None:
    found = next(((r, c) for r in range(head) for c in _filled(rows, r) if _same(rows[r][c], YEAR)), None)
    if found is None:
        raise _bad(f'The cell "{YEAR}" above the table is missing.{AGAIN}')
    r, c = found[0], found[1] + 1
    number, _ = _parsed(_value(rows, r, c)) or (None, "")
    if number not in YEARS:
        raise _bad(f"Cell {_at(r, c)} must hold the year of the budget, such as 2026.")
    if year is not None and number != year:
        raise _bad(f"This file is for {int(number)} (cell {_at(r, c)}), and you chose {year}. "
                   f"Choose {int(number)} or change the cell.")


def _marks(rows: list, head: int, label: int) -> list[int]:
    """The rows that end and start the blocks of the table."""
    marks = []
    for text in (TOTAL_ACCOUNTS, PROJECTS, TOTAL_PROJECTS, TOTAL_CAPEX):
        found = next((r for r in range(marks[-1] + 1 if marks else head + 1, len(rows)) if _same(_value(rows, r, label), text)), None)
        if found is None:
            raise _bad(f'The row "{text}" is missing.{AGAIN}')
        marks.append(found)
    return marks


def _block(rows: list, start: int, end: int, label: int, props: dict, what: str) -> list[tuple]:
    """(row, label, {column: amount or None}) for each row of a block that is not empty."""
    out = []
    for r in range(start, end):
        _only_in({label, *props}, rows, r)
        if not _filled(rows, r):
            continue
        text = _text(_value(rows, r, label))
        if not text:
            raise _bad(f"Cell {_at(r, label)} is empty, and there are numbers in its row.")
        out.append((r, text, {c: _amount(_value(rows, r, c), _at(r, c), f"{what}{_shown(text)}, {prop.name}")
                              for c, prop in props.items()}))
    return out


def _accounts(block: list[tuple], label: int) -> list[tuple]:
    seen = {}
    for r, text, _ in block:
        found, cell = ACCOUNT_LABEL.fullmatch(text), _at(r, label)
        if not found:
            raise _bad(f'Cell {cell} holds "{_shown(text)}", which is not a 1750 account.')
        name = ACCOUNTS.get(found[1])
        if name and not _same(" ".join(text.split()), f"{found[1]} {name}"):
            raise _bad(f'Cell {cell} holds "{_shown(text)}". It should be "{found[1]} {name}".')
        _once(seen, found[1], f'"{_shown(text)}"', cell)
    for code, name in ACCOUNTS.items():
        if code not in seen:
            raise _bad(f'The row "{code} {name}" is missing.{AGAIN}')
    return block


def _projects(block: list[tuple], label: int) -> list[tuple]:
    seen = {}
    for r, text, amounts in block:
        cell = _at(r, label)
        if NOT_A_PROJECT.match(text):
            raise _bad(f'The project name in cell {cell} cannot start with "Project", "Total" or an account number. '
                       "Use a plain name, such as Roof.")
        if any(amount is not None for amount in amounts.values()):
            if text.casefold() in seen:
                raise _bad(f'Two projects are called "{_shown(text)}", in cells {seen[text.casefold()]} and {cell}. '
                           "Give them different names.")
            seen[text.casefold()] = cell
    return block
