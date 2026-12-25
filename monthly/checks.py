"""Are the downloaded exports the right reports, property and month?"""
from __future__ import annotations

import re
from pathlib import Path

from .build_report import ACCOUNT_RE, LABELS, REQUIRED, detect, key_figures, read_xlsx
from .properties import Property, matches_name

_MONTHS = ("january", "february", "march", "april", "may", "june",
           "july", "august", "september", "october", "november", "december")
_NUMBER_OF = {word: i for i, name in enumerate(_MONTHS, 1) for word in (name, name[:3])}
_WORD_OR_YEAR = re.compile(r"\b(?:[A-Za-z]+|\d{4})\b")
# why a file was refused (CheckError.why)
MISSING, UNREADABLE, NOT_THIS_REPORT = "missing", "unreadable", "not this report"
SEVERAL, HIDDEN, OTHER_PROPERTY, OTHER_MONTH = "several", "hidden", "other property", "other month"


class CheckError(Exception):
    """A required file is not what was asked for. kind, asked and got can be shown to a person."""

    def __init__(self, kind: str, asked: str, got: str, why: str):
        super().__init__(f"{kind}: asked for {asked}, got {got}")
        self.kind, self.asked, self.got, self.why = kind, asked, got, why


def _text(v) -> str:
    return "" if v is None else str(v).strip()


def _header_row(rows, first: str) -> int | None:
    return next((i for i, r in enumerate(rows) if r and _text(r[0]) == first), None)


def _months_in(text: str) -> list[str]:
    """The different months named in a period label, as YYYY-MM.

    A year counts for every month named since the year before it, as in "Nov - Dec 2026".
    """
    found, waiting = set(), []
    for word in _WORD_OR_YEAR.findall(text):
        if word.isdigit():
            found.update(f"{word}-{number:02d}" for number in waiting)
            waiting = []
        elif word.lower() in _NUMBER_OF:
            waiting.append(_NUMBER_OF[word.lower()])
    return sorted(found)


def _period_text(kind: str, rows) -> str:
    if kind in ("t12", "bv"):
        h = _header_row(rows, "Account")
        if h is None:
            return ""
        if kind == "t12":
            actual = [_text(v) for v in rows[h] if "Actual" in _text(v)]
            return actual[-1] if actual else ""
        above = rows[h - 1] if h else []
        return next((_text(v) for v in above if _text(v)), "")
    return _text(rows[3][0]) if len(rows) > 3 and rows[3] else ""


def report_month(kind: str, rows) -> str | None:
    """The month a report is for, or None if it does not name exactly one month."""
    months = _months_in(_period_text(kind, rows))
    return months[0] if len(months) == 1 else None


def capex_by_account(rows) -> dict[str, float]:
    """The month's spending per 1750 account in a Cash Flow Statement, spending positive."""
    h = _header_row(rows, "Account")
    if h is None:
        return {}
    month_col = next((c for c, v in enumerate(rows[h])
                      if c > 0 and _text(v) and "year to date" not in _text(v).lower()), None)
    if month_col is None:
        return {}
    spent: dict[str, float] = {}
    for row in rows[h + 1:]:
        match = next((m for v in row[:month_col] if (m := ACCOUNT_RE.match(_text(v)))), None)
        if not match:
            continue
        code, name = match.groups()
        if not code.startswith("1750-") or code.endswith("-9999") or name.lower().startswith("total"):
            continue
        value = row[month_col] if len(row) > month_col else None
        amount = value if isinstance(value, (int, float)) else 0
        spent[code] = round(spent.get(code, 0.0) - amount, 2)
    return spent


def _checked_rows(kind: str, path: Path | None, prop: Property, month: str):
    """The rows of the report in path; CheckError if it is not this report, property and month."""
    if path is None or not Path(path).is_file():
        raise CheckError(kind, LABELS[kind], "nothing", MISSING)
    try:
        every = read_xlsx(Path(path))["sheets"]
        sheets = [s["rows"] for s in every if not s["hidden"]]
        kinds = [detect(rows) for rows in sheets]
    except Exception as e:  # noqa: BLE001  (openpyxl raises many types on a bad file)
        raise CheckError(kind, LABELS[kind], "a file that could not be opened", UNREADABLE) from e
    if len(sheets) != len(every):  # it would be stored and put into the report without being seen
        raise CheckError(kind, LABELS[kind], "a file with a hidden sheet", HIDDEN)
    if kind not in kinds:
        other = next((LABELS[k] for k in kinds if k), "an unknown file")
        raise CheckError(kind, LABELS[kind], other, NOT_THIS_REPORT)
    if sum(k is not None for k in kinds) > 1:  # the report page would read them all
        raise CheckError(kind, LABELS[kind], "more than one report", SEVERAL)
    rows = sheets[kinds.index(kind)]
    name = _text(rows[0][0]) if rows and rows[0] else ""
    if not matches_name(prop, name):
        raise CheckError(kind, prop.name, name or "no property name", OTHER_PROPERTY)
    got = report_month(kind, rows)
    if got != month:
        named = _months_in(_period_text(kind, rows))
        raise CheckError(kind, month, got or " and ".join(named) or "no month", OTHER_MONTH)
    return rows


def _ledger_warning(path: Path | None, prop: Property, month: str) -> str | None:
    """Why the General Ledger cannot be used, or None if it can."""
    try:
        _checked_rows("gl", path, prop, month)
    except CheckError as e:
        if e.why == MISSING:
            return "The General Ledger was not downloaded, so the report has no ledger notes."
        problem = {OTHER_PROPERTY: "is for a different property", OTHER_MONTH: "is for a different month",
                   SEVERAL: "holds more than one report", HIDDEN: "has a hidden sheet"}.get(
                       e.why, "could not be read as a General Ledger")
        return f"The General Ledger {problem}, so it was left out."
    return None


def check_files(files: dict[str, Path], prop: Property, month: str, dq_month: str) -> list[str]:
    """Check the downloaded files (report kind -> path) and return warnings for the reader.

    Raises CheckError for a required report that is missing or wrong. A General Ledger that is
    wrong is only warned about, and is removed from `files` so it is not built into the report.
    """
    rows = {kind: _checked_rows(kind, files.get(kind), prop, dq_month if kind == "dq" else month)
            for kind in REQUIRED}
    warnings = []
    ledger = _ledger_warning(files.get("gl"), prop, month)
    if ledger:
        files.pop("gl", None)
        warnings.append(ledger)
    t12 = key_figures("t12", rows["t12"]).get("net_income")
    bv = key_figures("bv", rows["bv"]).get("net_income_actual")
    if t12 is None or bv is None:
        warnings.append("Net income could not be compared between the T12 and the Budget Variance.")
    elif round(abs(t12 - bv), 6) > 0.01:
        warnings.append("Net income is not the same in the T12 and the Budget Variance.")
    return warnings
