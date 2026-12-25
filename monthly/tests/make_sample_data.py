"""Create small, made-up ResMan-style exports with the exact layout the report expects.

    python monthly/tests/make_sample_data.py sample_input/

The property ("Sample Gardens"), people and numbers are fictional. The files exist so the
builder can be tested without real data; they also document each file's structure by example.
Returns the expected key figures (used by monthly/tests/test_build.py).

ResMan writes these exports in two styles. "single" (the default) is a report exported on its
own; "bundle" is a set exported together: month ranges in the period labels, no "Var %" columns
in the Budget Variance, a "Variance" column in the T12, and Delinquency dated the same month.
"""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import openpyxl

PROP = "Sample Gardens"
CO = "SNS Multi Family Management LLC"
MONTH = "2026-09"
ACCRUAL = "Accrual - Accounting Book: Default"

# (code, name, monthly base, section total code)
INCOME = [
    ("4100-0001", "Rent", 250000, "4100-9999"), ("4100-0010", "Gross Potential Rent", 50000, "4100-9999"),
    ("4100-0020", "Loss/Gain to Lease", -3000, "4100-9999"),
    ("4200-0010", "Vacancy Loss", -24000, "4200-9999"), ("4200-0040", "Bad Debt / Credit Loss", -4500, "4200-9999"),
    ("5600-0030", "Late Charge Fees", 8000, "5600-9999"), ("5600-0170", "Utility Reimb. - Water/Sewer", 18000, "5600-9999"),
]
EXPENSE = [
    ("6100-0030", "Data Processing & Software", 1500, "6100-9999"), ("6250-0010", "Payroll - Management", 32000, "6250-9999"),
    ("6500-0020", "HVAC Supplies/Repairs", 1200, "6500-9999"), ("6500-0180", "Interior Paint", 4500, "6500-9999"),
    ("6800-0020", "Real Estate Taxes", 36000, "6800-9999"),
]
NONOP = [("7100-0010", "Debt Service/Interest", 118000, "7100-9999")]
SECTION_NAMES = {"4100-9999": "Rental Income", "4200-9999": "Vacancy, Losses & Concessions", "5600-9999": "Other Income",
                 "6100-9999": "Administrative Expenses", "6250-9999": "Payroll & Related", "6500-9999": "Maintenance & Repairs",
                 "6800-9999": "Taxes & Insurance", "7100-9999": "Debt Services"}


def val(base, i):
    return round(base * (0.95 + 0.01 * ((i * 7) % 10)), 2)


def add_months(month, n):
    """The first day of the month n months after "YYYY-MM"."""
    y, m = divmod(int(month[:4]) * 12 + int(month[5:]) - 1 + n, 12)
    return dt.date(y, m + 1, 1)


def header(ws, title, period, prop):
    for r, v in enumerate([prop, CO, title, period, "Printed 10/25/2026 7:00:00 AM"], start=1):
        ws.cell(r, 1, v)


def t12(path, prop, month, style):
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Report"
    header(ws, "Trailing Profit And Loss Detail", f"{add_months(month, 0):%B %Y} - {ACCRUAL}", prop)
    ws.cell(6, 1, "Account")
    for i in range(12):
        ws.cell(6, 6 + i, f"{add_months(month, i - 11):%b %Y} Actual")
    ws.cell(6, 18, "Adjusted Total")
    if style == "bundle":
        ws.cell(6, 19, "Variance")
    r = 7; tot = {}

    def line(label, vals, col):
        nonlocal r
        ws.cell(r, col, label)
        for i, v in enumerate(vals):
            ws.cell(r, 6 + i, v)
        ws.cell(r, 18, round(sum(vals), 2))
        if style == "bundle":
            ws.cell(r, 19, 0)
        r += 1

    def block(items):
        nonlocal r
        sec = None
        for code, name, base, s in items + [(None, None, None, None)]:
            if s != sec and sec:
                line(f"{sec} Total {SECTION_NAMES[sec]}", [round(x, 2) for x in tot[sec]], 1)
            if code is None:
                break
            if s != sec:
                ws.cell(r, 4, f"{s} {SECTION_NAMES[s]}"); r += 1; sec = s; tot[s] = [0.0] * 12
            vals = [val(base, i) for i in range(12)]
            tot[s] = [a + b for a, b in zip(tot[s], vals)]
            line(f"{code} {name}", vals, 5)

    ws.cell(r, 2, "INCOME"); r += 1
    block(INCOME)
    ti = [sum(tot[s][i] for s in ("4100-9999", "4200-9999", "5600-9999")) for i in range(12)]
    line("TOTAL INCOME", [round(x, 2) for x in ti], 1)
    ws.cell(r, 2, "EXPENSE"); r += 1
    block(EXPENSE)
    te = [sum(tot[s][i] for s in ("6100-9999", "6250-9999", "6500-9999", "6800-9999")) for i in range(12)]
    line("TOTAL EXPENSE", [round(x, 2) for x in te], 1)
    noi = [a - b for a, b in zip(ti, te)]
    line("NET OPERATING INCOME", [round(x, 2) for x in noi], 1)
    ws.cell(r, 2, "NON-OPERATING EXPENSE"); r += 1
    block(NONOP)
    line("TOTAL NON-OPERATING EXPENSE", [round(x, 2) for x in tot["7100-9999"]], 1)
    ni = [a - b for a, b in zip(noi, tot["7100-9999"])]
    line("NET INCOME", [round(x, 2) for x in ni], 1)
    wb.save(path)
    return {"total_income": round(ti[-1], 2), "net_operating_income": round(noi[-1], 2), "net_income": round(ni[-1], 2),
            "net_income_12mo": round(sum(round(x, 2) for x in ni), 2)}


def budget(path, actual_ni, prop, month, style):
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Report"
    long = f"{add_months(month, 0):%B %Y}"
    header(ws, "Budget Variance", f"{long} - {ACCRUAL}", prop)
    width, ytd = (3, 13) if style == "bundle" else (4, 14)
    ws.cell(6, 9, long); ws.cell(6, ytd, "Year To Date")
    for i, h in enumerate(["Actual", "Budget", "Variance", "Var %"][:width]):
        ws.cell(7, 9 + i, h); ws.cell(7, ytd + i, h)
    ws.cell(7, 1, "Account")
    r = 8
    for code, name, base, _ in INCOME + EXPENSE + NONOP:
        a, b = val(base, 11), base
        ws.cell(r, 5, f"{code} {name}")
        for i, v in enumerate([a, b, a - b, (a - b) / abs(b) if b else 0][:width]):
            ws.cell(r, 9 + i, v)
        for i, v in enumerate([a * 9, b * 9, (a - b) * 9, (a - b) / abs(b) if b else 0][:width]):
            ws.cell(r, ytd + i, v)
        r += 1
    bni = sum(x[2] for x in INCOME) - sum(x[2] for x in EXPENSE + NONOP)
    for lab, a, b in [("TOTAL INCOME", 0, 0), ("TOTAL EXPENSE", 0, 0), ("NET INCOME", actual_ni, bni)]:
        ws.cell(r, 1, lab)
        for i, v in enumerate([a, b, a - b, (a - b) / abs(b) if b else 0][:width]):
            ws.cell(r, 9 + i, v)
        r += 1
    wb.save(path)
    return {"net_income_actual": actual_ni, "net_income_budget": bni}


def cashflow(path, prop, month, style):
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Accounting Tree Report"
    d = add_months(month, 0)
    label = f"{d:%b %Y} - {d:%b %Y}" if style == "bundle" else f"{d:%B %Y}"
    header(ws, "Cash Flow Statement", f"{label} - {ACCRUAL} - Tree: Default", prop)
    ws.cell(6, 1, "Account"); ws.cell(6, 2, label); ws.cell(6, 3, "Year To Date")
    rows = [("OPERATING ACTIVITIES",), ("Net Income", 50000, 420000), ("Operating Adjustments",),
            ("2150-0010 Accounts Payable - Regular Account", 12000, 30000), ("Total Operating Adjustments", 12000, 30000),
            ("TOTAL OPERATING ACTIVITIES", 62000, 450000), ("INVESTING ACTIVITIES",),
            ("1750-0030 Appliances", -1500, -14000), ("1750-0200 HVAC Replacement", -4000, -30000),
            ("TOTAL INVESTING ACTIVITIES", -5500, -44000), ("FINANCING ACTIVITIES",),
            ("3400-0000 Distributions", -40000, -360000), ("TOTAL FINANCING ACTIVITIES", -40000, -360000),
            ("NET CASH INCREASE", 16500, 46000), ("Beginning Cash Balance", 100000, 70500), ("Ending Cash Balance", 116500, 116500),
            ("© ResMan, LLC",)]
    for i, row in enumerate(rows, start=7):
        for j, v in enumerate(row, start=1):
            ws.cell(i, j, v)
    wb.save(path)
    return {"total_operating_activities_month": 62000, "total_investing_activities_ytd": -44000, "ending_cash_balance_month": 116500}


def delinquency(path, prop, month, style):
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Report"
    header(ws, "Delinquency", f"{add_months(month, 0 if style == 'bundle' else 1):%B %Y}", prop)
    heads = ["Unit", "Residents", "Phone", "Status", "Lease Start Date", "Lease End Date", "Move Out Date",
             "Net Change", "Previous Balance", "Total", "Times Late", "Notes"]
    for c, h in enumerate(heads, start=1):
        ws.cell(6, c, h)
    people = [("A101", "Example Resident 1", "Current", 450.0, 0.0), ("A102", "Example Resident 2", "Under Eviction", 2100.0, 900.0),
              ("A103", "Example Resident 3", "Former", 3000.0, 0.0)]
    ws.cell(7, 1, "Lease")  # ResMan's heading row inside the table
    r = 8
    for u, n, st, nc, pb in people:
        for c, v in enumerate([u, n, "(000) 000-0000", st, dt.datetime(2026, 1, 1), dt.datetime(2026, 12, 31), None,
                               nc, pb, nc + pb, 2, "Example note"], start=1):
            ws.cell(r, c, v)
        r += 1
    tot = sum(nc + pb for *_, nc, pb in people)
    ws.cell(r, 1, len(people)); ws.cell(r, 8, sum(p[3] for p in people)); ws.cell(r, 9, sum(p[4] for p in people)); ws.cell(r, 10, tot)
    wb.save(path)
    return {"accounts": len(people), "total": tot}


def general_ledger(path, prop, month, style):
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Sheet"
    d = add_months(month, 0)
    label = f"{d:%B %Y} - {d:%B %Y}" if style == "bundle" else f"{d:%B %Y}"
    header(ws, "General Ledger By Property", f"{label} - {ACCRUAL}", prop)
    for c, h in zip([1, 2, 3, 4, 5, 7, 9, 11], ["Date", "Reference", "Property", "Name", "Description", "Debit", "Credit", "Balance"]):
        ws.cell(6, c, h)
    r = 7
    for code, name, txns in [("6500-0180", "Interior Paint", [("Paint Co", "Unit #101 - Resurface", 300), ("Paint Co", "Unit #102 - Resurface", 300)]),
                             ("6100-0030", "Data Processing & Software", [("Software Inc", "Monthly service", 1500)])]:
        ws.cell(r, 1, f"{code} {name}"); r += 1
        ws.cell(r, 1, prop); r += 1
        for vendor, desc, amt in txns:
            for c, v in zip([1, 2, 3, 4, 5, 7, 10], [dt.datetime(d.year, d.month, 15), "REF1", "SG", vendor, desc, amt, 0]):
                ws.cell(r, c, v)
            r += 1
        ws.cell(r, 1, "Net Change ="); r += 1
        ws.cell(r, 1, f"Total {code} {name}"); ws.cell(r, 5, sum(t[2] for t in txns)); r += 1
    wb.save(path)


def equity_file(path, prop):
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Sheet1"
    heads = ["Name", "Equity", "Units", "Pref rate", "Pref amount", "Principal paid monthly", "Principal paid (30 days)", "Principal paid (31 days)"]
    for c, h in enumerate(heads, start=2):
        ws.cell(3, c, h)
    for c, v in enumerate([prop, 12000000, 240, 0.05, 100000, 100000 * 0.05 / 12], start=2):
        ws.cell(4, c, v)
    wb.save(path)


def capex_budget(path):
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Summary"
    ws.cell(2, 7, "INVESTING ACTIVITIES"); ws.cell(3, 8, "Sample"); ws.cell(3, 9, "Other")
    rows = [("1750-0030 Appliances", 18000, 9000), ("1750-0200 HVAC Replacement", 36000, 12000)]
    r = 4
    for lab, a, b in rows:
        ws.cell(r, 7, lab); ws.cell(r, 8, a); ws.cell(r, 9, b); r += 1
    ws.cell(r, 7, "Total"); ws.cell(r, 8, 54000); ws.cell(r, 9, 21000); r += 1
    ws.cell(r, 7, "Project"); r += 1
    ws.cell(r, 7, "A"); ws.cell(r, 8, 10000); r += 1
    ws.cell(r, 7, "Total Projects"); ws.cell(r, 8, 10000); ws.cell(r, 9, 0); r += 1
    ws.cell(r, 7, "Total Capex"); ws.cell(r, 8, 64000); ws.cell(r, 9, 21000)
    wb.save(path)


def make(out: Path, property_name: str = PROP, month: str = MONTH, style: str = "single") -> dict:
    out.mkdir(parents=True, exist_ok=True)
    args = (property_name, month, style)
    exp = {"t12": t12(out / "Trailing P&L.xlsx", *args)}
    exp["bv"] = budget(out / "Budget Variance.xlsx", exp["t12"]["net_income"], *args)
    exp["cfs"] = cashflow(out / "Cash Flow Statement.xlsx", *args)
    exp["dq"] = delinquency(out / "Delinquency.xlsx", *args)
    general_ledger(out / "General Ledger By Property.xlsx", *args)
    equity_file(out / "EQ Unit.xlsx", property_name)
    capex_budget(out / "Capex Budget - Data.xlsx")
    return exp


if __name__ == "__main__":
    print(make(Path(sys.argv[1] if len(sys.argv) > 1 else "sample_input")))
