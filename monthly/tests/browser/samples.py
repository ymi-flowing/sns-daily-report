"""A complete, made-up set of ResMan exports and setup files for the browser tests.

Richer than make_sample_data.py: every section has its total, the ledger covers accounts on the T12
and the Cash Flow Statement, and there is a leasing workbook with projections. All of it is invented.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import openpyxl

from monthly.tests.make_sample_data import ACCRUAL, CO, add_months

MONTH = "2026-09"
EVIL = "<img src=x onerror=alert(1)>"

# section code, section name, accounts: code, name, usual month, how much it moves, budget as a share of it
INCOME = [
    ("4100-9999", "Rental Income", [("4100-0001", "Rent", 270000, .01, 1.013), ("4100-0010", "Gross Potential Rent", 60000, .02, 1),
                                    ("4100-0020", "Loss/Gain to Lease", -3900, .4, .8)]),
    ("4200-9999", "Vacancy, Losses & Concessions", [("4200-0010", "Vacancy Loss", -31000, .3, .4), ("4200-0020", "Rent Concessions", -2600, .5, 1),
                                                    ("4200-0040", "Bad Debt / Credit Loss", -5200, .5, .9)]),
    ("5600-9999", "Other Income", [("5600-0010", "Application Fees", 1100, .5, 1.1), ("5600-0030", "Late Charge Fees", 5900, .25, 1.08),
                                   ("5600-0140", "Cleaning/Damage Charges", 8700, .4, 1.05), ("5600-0170", "Utility Reimb. - Water/Sewer", 18000, .06, 1.02)]),
]
EXPENSE = [
    ("6100-9999", "Administrative Expenses", [("6100-0030", "Data Processing & Software", 1500, .05, 1), ("6100-0140", "Eviction Expense", 1700, .6, .8)]),
    ("6200-9999", "Marketing Expenses", [("6200-0040", "Online/Internet Marketing", 2600, .1, 1)]),
    ("6250-9999", "Payroll & Related", [("6250-0010", "Payroll - Management", 35000, .05, .98), ("6250-0050", "Payroll Taxes", 4400, .08, 1)]),
    ("6300-9999", "Management Fees", [("6300-0010", "Management Fees", 9400, .03, 1)]),
    ("6500-9999", "Maintenance & Repairs", [("6500-0020", "HVAC Supplies/Repairs", 2100, .7, .75), ("6500-0040", "Plumbing Repairs/Supplies", 1900, .6, .9),
                                            ("6500-0150", "Carpet Cleaning", 620, .4, 1), ("6500-0180", "Interior Paint", 5200, .35, .95)]),
    ("6700-9999", "Utilities", [("6700-0010", "Electricity - Common", 3900, .12, 1), ("6700-0040", "Water / Sewer", 21000, .09, .95)]),
    ("6800-9999", "Taxes & Insurance", [("6800-0010", "Property Insurance", 32000, .01, 1), ("6800-0020", "Real Estate Taxes", 43000, .005, 1)]),
]
NONOP = [
    ("7100-9999", "Debt Services", [("7100-0010", "Debt Service/Interest", 86000, .01, 1)]),
    ("7200-9999", "Other Non-Operating Expenses", [("7200-0020", "Non-Op General & Administrative", 6100, .05, 1)]),
]
INVESTING = [("1750-0010", "Carpet Replacement", 2100, 17800), ("1750-0030", "Appliances", 2980, 24400), ("1750-0150", "Landscaping", 0, 9500),
             ("1750-0175", "Interior Painting", 0, 0), ("1750-0200", "HVAC Replacement", 6200, 51000)]
ADJUSTMENTS = [("1100-0000", "Accounts Receivable", -3150.25, -9410.5), ("1300-0010", "Prepaid Insurance", 8200, -4100),
               ("2150-0010", "Accounts Payable - Regular Account", 5120.75, 7300.2), ("2300-0000", "Prepaid Income", -980.4, 2210.1)]
CAPEX_BUDGET = [("1750-0010", "Carpet Replacement", 24000), ("1750-0030", "Appliances", 22000), ("1750-0100", "General Improvements", 9000),
                ("1750-0150", "Landscaping", 12000), ("1750-0190", "Roof Repairs", 15000), ("1750-0200", "HVAC Replacement", 48000)]
PROJECTS = [("A", 30000), ("B", 12000)]
RESIDENTS = [  # unit, status, net change, previous balance, times late, note
    ("1015", "Current", 1225.4, 0, 1, "Payment plan, due October 5"), ("204", "Current", 610.35, 120, 3, ""),
    ("1122", "Pending Renewal", 980.6, 0, 0, "Partial payment received"), ("318", "Notice to Vacate", 700.7, 680, 2, ""),
    ("712", "Under Eviction", 2245.2, 2000.1, 7, "Hearing on October 12. Resident asked for more time and was told the full balance is due before the hearing."),
    ("905", "Under Eviction", 1310.45, 1000, 5, "3-day notice posted"), ("401", "Former", 0, 4120.15, 4, "Ready for collections"),
    ("1207", "Evicted", 395.3, 2300, 9, ""), ("606", "Cancelled", 140, 0, 0, "Application fee")]
LEDGER = [  # account, lines: vendor, description, amount
    ("4200-0010 Vacancy Loss", [("", "Vacancy", -29400.5), ("", "Vacancy move-in proration", 1210.25)]),
    ("6100-0140 Eviction Expense", [("County Clerk", "Filing fee", 310), ("County Clerk", "Filing fee", 310), ("County Clerk", "Writ", 90)]),
    ("6500-0020 HVAC Supplies/Repairs", [("Cool Air", "Unit #214 - Compressor", 1480), ("Cool Air", "Unit #1015 - Capacitor", 65), ("Cool Air", "Unit #318 - Capacitor", 65)]),
    ("6500-0040 Plumbing Repairs/Supplies", [("Pipe Works", "Main line jetting", 950), ("Pipe Works", "Voided Main line jetting", -950)]),
    ("6500-0150 Carpet Cleaning", [("Clean Co", f"Unit #{n} - Carpet Cleaning", 120) for n in (101, 102, 103)] + [("Clean Co", "Carpet Clean", 130), ("Clean Co", "Hallway", 45),
                                  ("Clean Co", "Stairs", 40), ("Clean Co", "Office", 35)]),
    ("1750-0010 Carpet Replacement", [("Floor Shop", "Unit #101 - Carpet", 1050), ("Floor Shop", "Unit #102 - Carpet", 1050)]),
    ("1750-0200 HVAC Replacement", [("Cool Air", "Condenser", 6200)]),
    ("2150-0010 Accounts Payable - Regular Account", [("", "Open invoices", -5120.75)]),
]


def _amount(base, spread, code, i):
    """A repeatable wobble around the usual month, different in every month of an account."""
    seed = int(code.replace("-", "")) // 10
    step = (i * (5, 7, 11)[seed % 3] + seed) % 12
    return round(base * (1 + spread * (step / 5.5 - 1)), 2)


def _add(*rows):
    return [round(sum(v), 2) for v in zip(*rows)]


def _less(a, b):
    return [round(x - y, 2) for x, y in zip(a, b)]


def lines():
    """Every T12 line in order: (label, twelve amounts, the month's budget)."""
    out = []

    def sections(groups):
        totals = []
        for code, name, accounts in groups:
            rows = [(f"{c} {n}", [_amount(b, s, c, i) for i in range(12)], round(b * share, 2)) for c, n, b, s, share in accounts]
            total = (f"{code} Total {name}", _add(*(r[1] for r in rows)), round(sum(r[2] for r in rows), 2))
            out.extend([*rows, total])
            totals.append(total)
            if code == "4200-9999":
                out.append(("4300-9999 Total Net Rental Income", _add(*(t[1] for t in totals)), round(sum(t[2] for t in totals), 2)))
        return _add(*(t[1] for t in totals)), round(sum(t[2] for t in totals), 2)

    income = sections(INCOME)
    out.append(("TOTAL INCOME", *income))
    expense = sections(EXPENSE)
    out.append(("TOTAL EXPENSE", *expense))
    noi = _less(income[0], expense[0]), round(income[1] - expense[1], 2)
    out.append(("NET OPERATING INCOME", *noi))
    nonop = sections(NONOP)
    out.append(("TOTAL NON-OPERATING EXPENSE", *nonop))
    out.append(("NET INCOME", _less(noi[0], nonop[0]), round(noi[1] - nonop[1], 2)))
    return out


def _save(path, rows, title="Report", more=()):
    wb = openpyxl.Workbook()
    ws = wb.active
    for name, sheet_rows in [(title, rows), *more]:
        if ws is None:
            ws = wb.create_sheet()
        ws.title = name
        for row in sheet_rows:
            ws.append(list(row))
        ws = None
    wb.save(path)
    return path


def _header(prop, title, period, printed="Printed 10/25/2026 7:00:00 AM"):
    return [[prop], [CO], [title], [period], [printed]]


def _long(month):
    return f"{add_months(month, 0):%B %Y}"


def _name(label, evil):
    return f"{label} {EVIL}" if evil and label.startswith("6500-0020") else label


def t12(path, prop, evil=False):
    rows = _header(prop, "Trailing Profit And Loss Detail", f"{_long(MONTH)} - {ACCRUAL}")
    rows.append(["Account", *[None] * 4, *[f"{add_months(MONTH, i - 11):%b %Y} Actual" for i in range(12)], "Adjusted Total"])
    for label, amounts, _ in lines():
        rows.append([None, None, None, None, _name(label, evil), *amounts, round(sum(amounts), 2)])
    return _save(path, rows)


def budget(path, prop, rent_budget_on_gpr=False):
    """rent_budget_on_gpr moves the budget of Rent to Gross Potential Rent, as some properties keep it."""
    moved = next(plan for label, _, plan in lines() if label.startswith("4100-0001")) if rent_budget_on_gpr else 0
    shift = {"4100-0001": -moved, "4100-0010": moved}

    def block(actual, plan):
        return [actual, plan, round(actual - plan, 2), (actual - plan) / abs(plan) if plan else 0]
    rows = _header(prop, "Budget Variance", f"{_long(MONTH)} - {ACCRUAL}")
    rows += [[*[None] * 8, _long(MONTH), *[None] * 4, "Year To Date"],
             ["Account", *[None] * 7, "Actual", "Budget", "Variance", "Var %", None, "Actual", "Budget", "Variance", "Var %"]]
    for label, amounts, plan in lines():
        plan += shift.get(label[:9], 0)
        rows.append([None, None, None, None, label, None, None, None, *block(amounts[-1], plan), None, *block(round(sum(amounts[3:]), 2), plan * 9)])
    return _save(path, rows)


def cash_flow(path, prop, month=MONTH, share=1.0):
    """share scales the investing lines, so that an earlier month differs from the report month."""
    net = next(amounts for label, amounts, _ in lines() if label == "NET INCOME")
    income = (net[-1], round(sum(net[3:]), 2))
    invest = [(f"{c} {n}", -round(m * share, 2), -round(y * share, 2)) for c, n, m, y in INVESTING]
    adjust = [(f"{c} {n}", m, y) for c, n, m, y in ADJUSTMENTS]
    paid = ("3400-0000 Distributions", -40000, -360000)

    def total(label, *rows):
        return (label, round(sum(r[1] for r in rows), 2), round(sum(r[2] for r in rows), 2))
    adjusted = total("Total Operating Adjustments", *adjust)
    operating = total("TOTAL OPERATING ACTIVITIES", ("", *income), adjusted)
    investing = total("TOTAL INVESTING ACTIVITIES", *invest)
    change = total("NET CASH INCREASE", operating, investing, paid)
    end = 410000 + change[1]
    rows = _header(prop, "Cash Flow Statement", f"{_long(month)} - {ACCRUAL} - Tree: Default")
    rows += [["Account", _long(month), "Year To Date"], ["OPERATING ACTIVITIES"], ["Net Income", *income], ["Operating Adjustments"], *adjust, adjusted, operating,
             ["INVESTING ACTIVITIES"], *invest, investing, ["FINANCING ACTIVITIES"], paid, ("TOTAL FINANCING ACTIVITIES", *paid[1:]), change,
             ("Beginning Cash Balance", 410000, round(end - change[2], 2)), ("Ending Cash Balance", end, end), ["© ResMan, LLC"]]
    return _save(path, rows)


def delinquency(path, prop, heading=False, evil=False, month="2026-10", printed="Printed 10/25/2026 7:00:00 AM"):
    """A snapshot of a later day than the report month, as ResMan gives it.
    heading adds ResMan's one-cell "Lease" row, which the first version of the page counted as a resident."""
    rows = _header(prop, "Delinquency", _long(month), printed)
    rows.append(["Unit", "Residents", "Phone", "Status", "Lease Start Date", "Lease End Date", "Move Out Date", "Net Change", "Previous Balance", "Total", "Times Late", "Notes"])
    if heading:
        rows.append(["Lease"])
    for i, (unit, status, change, before, late, note) in enumerate(RESIDENTS, start=1):
        name = EVIL if evil and i == 1 else f"Example Resident {i}"
        gone = dt.datetime(2026, 9, 14) if status in ("Former", "Evicted") else None
        rows.append([unit, name, "(000) 000-0000", status, dt.datetime(2026, 1, 1), dt.datetime(2026, 12, 31), gone, change, before, round(change + before, 2), late,
                     EVIL if evil and i == 1 else note])
    sums = [round(sum(r[k] for r in RESIDENTS), 2) for k in (2, 3)]
    rows.append([len(RESIDENTS), *[None] * 6, *sums, round(sum(sums), 2)])
    return _save(path, rows)


def ledger(path, prop, evil=False):
    rows = _header(prop, "General Ledger By Property", f"{_long(MONTH)} - {ACCRUAL}")
    rows.append(["Date", "Reference", "Property", "Name", "Description", None, "Debit", None, "Credit", None, "Balance"])
    for label, entries in LEDGER:
        rows += [[_name(label, evil)], [prop]]
        for i, (vendor, text, amount) in enumerate(entries):
            if evil and label.startswith("6500-0020"):
                vendor, text = EVIL, f"{text} {EVIL}"
            # ResMan puts the credit one cell to the right of its heading
            rows.append([dt.datetime(2026, 9, 3 + 4 * i), "REF1", "SG", vendor, text, None, max(amount, 0), None, None, max(-amount, 0)])
        rows += [["Net Change ="], [f"Total {label}", None, None, None, round(sum(e[2] for e in entries), 2)]]
    return _save(path, rows, "Sheet")


def equity(path, name, equity_amount=9600000, units=260):
    return _save(path, [[], [], [None, "Name", "Equity", "Units", "Pref rate", "Pref amount", "Principal paid monthly"],
                        [None, name, equity_amount, units, 0.05, 180000, 750], [None, "Somewhere Else", 5000000, 90, None, None, None]], "Sheet1")


def capex(path, column):
    accounts = [[None, f"{c} {n}", v, 1000] for c, n, v in CAPEX_BUDGET]
    total, projects = sum(r[2] for r in CAPEX_BUDGET), sum(v for _, v in PROJECTS)
    return _save(path, [[], [None, "INVESTING ACTIVITIES"], [None, None, column, "Elsewhere"], *accounts, [None, "Total", total, 6000], [None, "Project"],
                        *[[None, k, v, None] for k, v in PROJECTS], [None, "Total Projects", projects, 0], [None, "Total Capex", total + projects, 6000]], "Summary")


def leasing_months():
    """month -> prospects, leases signed, budget occupancy, renewals, notices to vacate"""
    out = {}
    for i in range(12):
        d = add_months(MONTH, i - 11)
        out[f"{d:%Y-%m}"] = (110 + i * 13 % 47, 5 + i % 4, 0.93 if i < 8 else 0.945, 12 + i * 5 % 8, 3 + i * 3 % 6)
    return out


def projections():
    """The COC tab's numbers: {"ops"|"inv": {month: (net income, after CapEx, after CapEx and principal)}}"""
    out = {"ops": {}, "inv": {}}
    for i in range(12):
        net = 60000 + i * 700
        out["ops"][f"2026-{i + 1:02d}"] = (net, net - 9000, net - 9500)
        out["inv"][f"2026-{i + 1:02d}"] = (net - 6000, net - 15000, net - 15500)
    return out


def leasing(path):
    """The monthly workbook: leasing, conversion and renewal tabs, and the projections."""
    months = leasing_months()
    dates = [dt.datetime(int(m[:4]), int(m[5:]), 1) for m in months]
    general = [["Date", *dates]] + [[label, *[v[k] for v in months.values()]] for k, label in
                                    enumerate(["Prosp", "Lease Signed", "Occu - Budget", "Renewal", "NTV"])]
    last = months[MONTH]
    conversion = [["September -Conversion Rate"], ["Prospects", "Prospect to Applicant", "Applicant to signed Lease"], [last[0], 16, last[1]]]
    renew = [["2025", 0.59], ["Budget 2026", 0.65]]
    coc = []
    for which in ("inv", "ops"):
        rows = list(projections()[which].values())
        coc += [[None, which.upper()], [None, "Column1", *[f"{add_months('2026-01', i):%b-%y}" for i in range(12)]], [None, "NET INCOME", *[r[0] for r in rows]], [None, "%"],
                [None, "NI - Capex", *[r[1] for r in rows]], [None, "%"], [None, "NI - Capex - Principle", *[r[2] for r in rows]], []]
    return _save(path, general, "General", [("Vac+Inc+COC", conversion), ("Renew.NTV", renew), ("COC", coc)])


REPORTS = {"t12": "t12.xlsx", "bv": "bv.xlsx", "cfs": "cfs.xlsx", "dq": "dq.xlsx", "gl": "gl.xlsx"}


def make_reports(folder: Path, prop: str, heading=False, evil=False) -> dict[str, Path]:
    """The five ResMan reports of one property and month, by kind."""
    folder.mkdir(parents=True, exist_ok=True)
    files = {kind: folder / name for kind, name in REPORTS.items()}
    t12(files["t12"], prop, evil)
    budget(files["bv"], prop)
    cash_flow(files["cfs"], prop)
    delinquency(files["dq"], prop, heading, evil)
    ledger(files["gl"], prop, evil)
    return files
