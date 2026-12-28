#!/usr/bin/env python3
"""Build the Roi-Cap property report (one self-contained HTML file) from ResMan Excel exports.

    python monthly/build_report.py input/ -o report.html

Inputs (files or folders, any order; each file's type is detected from its contents):
  Required, one per property-month:
    * Trailing Profit And Loss Detail (T12)      * Budget Variance
    * Cash Flow Statement                        * Delinquency
  One-time setup files (constant, re-upload only when they change):
    * EQ Unit file (equity, units, pref)         * CapEx budget file (Summary tab)
  Optional:
    * General Ledger By Property (notes column + GL detail on hover)
    * Monthly leasing workbook (General / Vac+Inc+COC / Renew.NTV tabs)
    * A "T12 workbook" like 'T12 - 09.2026 - The Villas.xlsx' that holds several of the above as tabs

How it works: every sheet is read with openpyxl (values only, formulas' cached results) and
embedded as JSON in templates/report_template.html. The page's own JavaScript does the detection,
parsing and calculations (engine.js) and shows the result (report.js and the other report-*.js
files, with the look of report.css). All of them are put into the one HTML file.
Source files are opened read-only and never modified.
"""
from __future__ import annotations

import argparse
import base64
import csv
import datetime as dt
import io
import json
import re
import sys
import warnings
from pathlib import Path
from zoneinfo import ZoneInfo

warnings.filterwarnings("ignore", module="openpyxl")  # e.g. "Sparkline Group extension is not supported"

try:
    import openpyxl
except ImportError:  # pragma: no cover
    sys.exit("openpyxl is required: pip install -r requirements.txt")

if __package__:
    from .state import script_json, set_state
else:  # run as a script
    from state import script_json, set_state

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "templates" / "report_template.html"
ENGINE = HERE / "engine.js"
STYLES = HERE / "report.css"
# The page's code, in the order it goes into the report.
PAGE_PARTS = ("shared.js", "report.js", "report-charts.js", "report-notes.js", "report-marks.js", "report-widths.js", "report-server.js", "report-export.js", "report-files.js")
LOGOS = {"LOGO-LIGHT": HERE / "templates" / "logo-light.png", "LOGO-DARK": HERE / "templates" / "logo-dark.png"}
PLACEHOLDER = '<script id="embedded-data" type="application/json">null</script>'
EXTS = {".xlsx", ".xlsm", ".csv"}

# --------------------------------------------------------------------------- reading
ACCOUNT_RE = re.compile(r"^\s*(\d{4}-\d{4})\s+(.*?)\s*$")


def _cell(v):
    """JSON-safe cell value. Dates become {"__date": "YYYY-MM-DD"} (revived in the page)."""
    if v is None or isinstance(v, (bool, int, float, str)):
        if isinstance(v, float) and (v != v or v in (float("inf"), float("-inf"))):
            return None
        return v
    if isinstance(v, dt.datetime):
        # Spreadsheet dates are whole days; keep the calendar date (the page nudges to midday).
        return {"__date": v.date().isoformat()}
    if isinstance(v, dt.date):
        return {"__date": v.isoformat()}
    if isinstance(v, dt.time):
        return v.isoformat()
    return str(v)


def _trim(rows):
    out = []
    for r in rows:
        r = list(r)
        while r and r[-1] is None:
            r.pop()
        out.append(r)
    while out and not out[-1]:
        out.pop()
    return out


def read_xlsx(path: Path) -> dict:
    # read_only=False so hidden-tab state is available; data_only=True gives formula results.
    wb = openpyxl.load_workbook(path, data_only=True, read_only=False)
    sheets = []
    try:
        for ws in wb.worksheets:
            rows = [[_cell(v) for v in row] for row in ws.iter_rows(min_row=1, min_col=1, values_only=True)]
            sheets.append({"name": ws.title, "hidden": ws.sheet_state != "visible", "rows": _trim(rows)})
    finally:
        wb.close()
    return {"file": path.name, "sheets": sheets}


class TooManyCells(ValueError):
    pass


class TooMuchText(ValueError):
    pass


def read_upload(data: bytes, name: str, max_cells: int, max_text: int) -> dict:
    """What read_xlsx gives, for a file from outside: read a row at a time, and given up as soon as
    it has more cells or text than allowed. Merged ranges and sizes the file states are not used.
    """
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    sheets, cells, text = [], 0, 0
    try:
        for ws in wb.worksheets:
            ws.reset_dimensions()
            rows = []
            for row in ws.iter_rows(min_row=1, min_col=1, values_only=True):
                cells += len(row) + 1  # an empty row costs something too
                if cells > max_cells:
                    raise TooManyCells(name)
                values = [_cell(v) for v in row]
                text += sum(len(v) for v in values if isinstance(v, str))
                if text > max_text:
                    raise TooMuchText(name)
                rows.append(values)
            sheets.append({"name": ws.title, "hidden": ws.sheet_state != "visible", "rows": _trim(rows)})
    finally:
        wb.close()
    return {"file": name, "sheets": sheets}


def _csv_value(s: str):
    t = s.strip()
    if t == "":
        return None
    n = t.replace("$", "").replace(",", "")
    if re.fullmatch(r"\(?-?\d+(\.\d+)?\)?", n):
        neg = n.startswith("(") and n.endswith(")")
        n = n.strip("()")
        try:
            f = float(n)
            return -f if neg else f
        except ValueError:
            pass
    return t


def read_csv(path: Path) -> dict:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [[_csv_value(c) for c in r] for r in csv.reader(f)]
    return {"file": path.name, "sheets": [{"name": path.stem, "hidden": False, "rows": _trim(rows)}]}


def collect(inputs: list[str]) -> list[Path]:
    files = []
    for i in inputs:
        p = Path(i)
        if p.is_dir():
            files += sorted(x for x in p.iterdir() if x.suffix.lower() in EXTS and not x.name.startswith("~$"))
        elif p.is_file():
            files.append(p)
        else:
            sys.exit(f"Not found: {p}")
    return files


# ----------------------------------------------------------------- detection (mirror of the page)
def _s(v) -> str:
    return "" if v is None else str(v).strip()


def detect(rows) -> str | None:
    """Same rules, same order as detect() in the page."""
    head = " | ".join(" ".join(_s(v) for v in (r or [])) for r in rows[:8])
    col_a = [(_s(r[0]) if r else "") for r in rows]
    cells = lambda: (_s(v) for r in rows for v in (r or []))
    any_cell = lambda t: any(c == t for c in cells())
    has = lambda pat: any(re.search(pat, c, re.I) for c in cells())
    if re.search("General Ledger", head, re.I) and "Date" in col_a:
        return "gl"
    if re.search("Cash Flow Statement", head, re.I) and "Account" in col_a:
        return "cfs"
    if "Prosp" in col_a and "Lease Signed" in col_a:
        return "leasing"
    if has(r"^[A-Za-z]+\s*-\s*Conversion Rate"):
        return "conversion"
    if re.search("Trailing Profit And Loss", head, re.I) and "Account" in col_a:
        return "t12"
    if re.search("Budget Variance", head, re.I) and "Account" in col_a:
        return "bv"
    if re.search("Delinquency", head, re.I) and "Unit" in col_a:
        return "dq"
    if any(any(re.fullmatch("name", _s(v), re.I) for v in r or []) and any(re.fullmatch("equity", _s(v), re.I) for v in r or [])
           and any(re.fullmatch("units", _s(v), re.I) for v in r or []) for r in rows):
        return "propbook"
    if any_cell("Total Capex") and has(r"^\s*1750-\d{4}"):
        return "capexbudget"
    if any_cell("Yearly Budget") and has(r"^\s*1750-\d{4}"):
        return "capex"
    if any_cell("INV") and any_cell("OPS") and has("NI - Capex"):
        return "coc"
    return None


LABELS = {
    "t12": "T12 (Trailing Profit And Loss)", "bv": "Budget Variance", "cfs": "Cash Flow Statement",
    "dq": "Delinquency", "gl": "General Ledger (notes)", "capex": "CapEx tab (workbook)",
    "propbook": "EQ Unit file (equity/units/pref)", "capexbudget": "CapEx budget file",
    "coc": "OPS/INV projections (COC tab)", "leasing": "Leasing activity (General tab)",
    "conversion": "Conversion rates (Vac+Inc+COC tab)", "renew": "Renewal targets (Renew.NTV tab)",
}
REQUIRED = ["t12", "bv", "cfs", "dq"]
KINDS = (*REQUIRED, "gl")  # the reports of one monthly run
SETUP = ("propbook", "capexbudget")  # one file each for all properties


# ----------------------------------------------------------------- key figures (for checks)
def _num(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    return None


def _row_by_label(rows, label, upto_col):
    for r in rows:
        for v in (r or [])[:upto_col]:
            if _s(v).upper() == label.upper():
                return r
    return None


def _occupancy(rows, col):
    """1 + Vacancy Loss / Total Rental Income in one month column; None without rental income."""
    value = {}
    for r in rows:
        for v in (r or [])[:col]:
            for label in ("4200-0010 ", "4100-9999 Total "):
                if _s(v).startswith(label):
                    value[label] = _num(r[col]) if len(r) > col else None
    income = value.get("4100-9999 Total ")
    return 1 + (value.get("4200-0010 ") or 0) / income if income else None


def key_figures(kind: str, rows) -> dict:
    """A few figures read straight from each report (no calculation), for verification."""
    out = {"property": _s(rows[0][0]) if rows and rows[0] else ""}
    try:
        if kind == "t12":
            h = next(i for i, r in enumerate(rows) if r and _s(r[0]) == "Account")
            hdr = rows[h]
            mcols = [c for c, v in enumerate(hdr) if isinstance(v, str) and "Actual" in v]
            last = mcols[-1]
            out["last_month"] = hdr[last]
            out["occupancy"] = _occupancy(rows[h + 1:], last)
            for lab in ("TOTAL INCOME", "TOTAL EXPENSE", "NET OPERATING INCOME", "NET INCOME"):
                r = _row_by_label(rows[h:], lab, mcols[0])
                if r:
                    out[lab.lower().replace(" ", "_")] = _num(r[last])
                    out[lab.lower().replace(" ", "_") + "_12mo"] = round(sum(_num(r[c]) or 0 for c in mcols), 2)
        elif kind == "bv":
            h = next(i for i, r in enumerate(rows) if r and _s(r[0]) == "Account")
            p = [c for c, v in enumerate(rows[h]) if _s(v) == "Actual"][0]
            r = _row_by_label(rows[h:], "NET INCOME", p)
            if r:
                out["net_income_actual"], out["net_income_budget"] = _num(r[p]), _num(r[p + 1])
        elif kind == "dq":
            h = next(i for i, r in enumerate(rows) if r and _s(r[0]) == "Unit")
            idx = {_s(v): c for c, v in enumerate(rows[h])}
            foot = next((r for r in rows[h + 1:] if r and _num(r[0]) is not None), None)
            if foot:
                out["accounts"], out["total"] = int(foot[0]), _num(foot[idx["Total"]])
        elif kind == "cfs":
            h = next(i for i, r in enumerate(rows) if r and _s(r[0]) == "Account")
            hdr = rows[h]
            yc = next(c for c, v in enumerate(hdr) if re.search("year to date", _s(v), re.I))
            mc = next(c for c, v in enumerate(hdr) if c > 0 and c != yc and _s(v))
            out["month"] = _s(hdr[mc])
            for lab in ("TOTAL OPERATING ACTIVITIES", "TOTAL INVESTING ACTIVITIES", "TOTAL FINANCING ACTIVITIES", "Ending Cash Balance"):
                r = _row_by_label(rows[h:], lab, mc)
                if r:
                    k = lab.lower().replace(" ", "_")
                    out[k + "_month"] = _num(r[mc]) if len(r) > mc else None
                    out[k + "_ytd"] = _num(r[yc]) if len(r) > yc else None
    except (StopIteration, IndexError, KeyError):
        pass
    return out


# ----------------------------------------------------------------------------- main
def _page() -> str:
    """The template with styles, engine, page code and logos in place, so that the report is one file."""
    html = TEMPLATE.read_text(encoding="utf-8")
    parts = {"/*REPORT-CSS*/": STYLES.read_text(encoding="utf-8"), "/*ENGINE-JS*/": ENGINE.read_text(encoding="utf-8"),
             "/*REPORT-JS*/": "\n".join((HERE / name).read_text(encoding="utf-8") for name in PAGE_PARTS),
             **{mark: "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode() for mark, path in LOGOS.items()}}
    for mark in (*parts, PLACEHOLDER):
        if html.count(mark) != 1:
            sys.exit(f"The template must have {mark} exactly once.")
    for mark, text in parts.items():
        html = html.replace(mark, text)
    return html


def build(inputs: list[str], output: str, quiet=False, state: dict | None = None) -> dict:
    """Write the report. With a state the report carries it; without one it stands alone.

    With a state, the EQ and CapEx budget files are refused (ValueError): they would be embedded
    whole, with every property's figures. The state carries this property's part of them.
    """
    files = collect(inputs)
    if not files:
        sys.exit("No .xlsx/.xlsm/.csv files found in the inputs.")
    workbooks, found, figures = [], [], []
    for f in files:
        try:
            wb = read_csv(f) if f.suffix.lower() == ".csv" else read_xlsx(f)
        except Exception as e:  # noqa: BLE001
            print(f"  ! {f.name}: could not be read ({e})", file=sys.stderr)
            continue
        workbooks.append(wb)
        kinds = []
        for sh in wb["sheets"]:
            k = detect(sh["rows"])
            if not k and re.search("renew", sh["name"], re.I):
                k = "renew"
            if k:
                kinds.append((k, sh["name"], sh["hidden"]))
                if k in ("t12", "bv", "dq", "cfs") and not sh["hidden"]:
                    figures.append({"file": f.name, "sheet": sh["name"], "kind": k, **key_figures(k, sh["rows"])})
        if state is not None and any(k in SETUP for k, _, _ in kinds):
            raise ValueError(f"{f.name} is the EQ or CapEx budget file. It lists every property, "
                             "so it cannot go into a report as it is.")
        found.append((f.name, kinds))

    html = _page()
    payload = {"workbooks": workbooks, "reset": True,
               "generated": dt.datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d %H:%M")}
    page = html.replace(PLACEHOLDER, f'<script id="embedded-data" type="application/json">{script_json(payload)}</script>')
    doc = ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
           '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
           f'</head><body style="margin:0">{page}</body></html>')
    if state is not None:
        doc = set_state(doc, state)
    Path(output).write_text(doc, encoding="utf-8")

    visible = {k for _, ks in found for k, _, hid in ks if not hid}
    missing = [LABELS[k] for k in REQUIRED if k not in visible and not (k == "cfs" and "capex" in visible)]
    if not quiet:
        print(f"Wrote {output} ({len(doc) // 1024} KB) from {len(workbooks)} file(s):")
        for name, ks in found:
            seen = sorted({LABELS[k] for k, _, hid in ks if not hid}) or ["(no ResMan report recognised)"]
            print(f"  - {name}: {', '.join(seen)}")
        print("Missing required reports: " + (", ".join(missing) if missing else "none"))
    return {"output": output, "files": [n for n, _ in found], "missing": missing, "figures": figures}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("inputs", nargs="+", help="Excel/CSV files and/or folders containing them")
    ap.add_argument("-o", "--output", default="report.html", help="HTML file to write (default: report.html)")
    ap.add_argument("--summary-json", help="also write the key figures read from each report to this JSON file")
    ap.add_argument("--strict", action="store_true", help="exit with code 2 if a required report is missing")
    ap.add_argument("-q", "--quiet", action="store_true")
    a = ap.parse_args(argv)
    res = build(a.inputs, a.output, a.quiet)
    if a.summary_json:
        Path(a.summary_json).write_text(json.dumps(res, indent=2, default=str), encoding="utf-8")
    if a.strict and res["missing"]:
        sys.exit(2)


if __name__ == "__main__":
    main()
