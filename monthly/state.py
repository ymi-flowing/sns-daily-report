"""The state a report carries inside its own HTML: notes, settings, CapEx history and the two setup files."""
from __future__ import annotations

import hashlib
import json
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .properties import Property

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
    return text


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
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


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
        # it stays only next to this property's own amount.
        if _ACCOUNT.match(text) or text.casefold() in _TOTALS or heading or isinstance(value, (int, float)):
            out[r] = _keep(row, {label, column})
    return out
