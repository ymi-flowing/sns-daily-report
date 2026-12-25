"""The app's own Excel files for Setup: one for equity and pref, one for a year's CapEx budget.

People download them, blank or with the numbers in use, fill them in and import them again;
setup_import.py reads them. Only the cells to fill in are unlocked. Formulas are written without
results: Excel works them out, and the app never reads them.
"""
from __future__ import annotations

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Protection, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from . import runs
from .web import HttpError

PROPERTY, PREF_MONTH = "Property", "Pref per month"
# the headings of the EQ file after Property, in order
EQ_HEADS = {"equity": "Equity", "units": "Units", "rate1": "Pref rate 1", "rate2": "Pref rate 2",
            "amount": "Pref amount", "basis": "Pref calculated"}
BASES = {"Monthly": "30/360", "By days": "actual/360"}  # as people read it -> as engine.js names it
ACCOUNT, YEAR = "Account", "Year"
YEARS = range(2020, 2101)  # of a budget
TOTAL_ACCOUNTS, PROJECTS, TOTAL_PROJECTS, TOTAL_CAPEX = "Total accounts", "Projects", "Total projects", "Total CapEx"
PROJECT_NAMES = ("A", "B", "C", "D")  # until people type their own
ACCOUNTS = {
    "1750-0010": "Carpet Replacement", "1750-0020": "Tile/Vinyl Replacement", "1750-0030": "Appliances",
    "1750-0040": "Fixtures", "1750-0050": "General Interior Improvements", "1750-0060": "Hardware",
    "1750-0070": "Resurface", "1750-0080": "Carpentry & Cabinets", "1750-0090": "Miscellaneous Improvements",
    "1750-0100": "General Property Improvements", "1750-0110": "Equipment", "1750-0150": "Landscaping",
    "1750-0160": "Parking/Paving/Sidewalks", "1750-0170": "Exterior Finishes/Painting",
    "1750-0175": "Interior Painting", "1750-0180": "Amenities", "1750-0190": "Roof & Gutters",
    "1750-0200": "HVAC Replacement", "1750-0210": "Electrical Upgrade/Repairs",
    "1750-0220": "Fencing & Gate Repairs", "1750-0230": "General Building Repairs", "1750-0240": "Site signage",
    "1750-0250": "Site Lighting", "1750-0260": "Construction Management Fee"}

MONEY, COUNT, RATE = '"$"#,##0.00', "#,##0", "0.00##%"
FREE = Protection(locked=False)
MIDDLE, INDENTED = Alignment(vertical="center"), Alignment(horizontal="left", vertical="center", indent=1)
CENTER = Alignment(horizontal="center", vertical="center")
HEADING = Alignment(horizontal="center", vertical="center", wrap_text=True)
LINE = Side(style="thin", color="CBD5E1")
BOX = Border(left=LINE, right=LINE, top=LINE, bottom=LINE)


def _fill(color: str) -> PatternFill:
    return PatternFill("solid", start_color=color)


INPUT, CALCULATED, DARK, LABEL = _fill("FFF9DB"), _fill("E8ECF1"), _fill("1E40AF"), _fill("F8FAFC")
INK, SOFT, STRONG, WHITE = (Font(name="Calibri", size=11, color=color, bold=bold)
                            for color, bold in (("0F172A", False), ("64748B", False), ("0F172A", True), ("FFFFFF", True)))
SMALL, TITLE = Font(name="Calibri", size=9, color="64748B"), Font(name="Calibri", size=18, color="0F172A", bold=True)


# ----------------------------------------------------------------------------------------- shared by both
def _put(ws, row: int, column: int, value, fill, font=INK, number=None, align=MIDDLE):
    cell = ws.cell(row, column, value)
    cell.fill, cell.font, cell.border, cell.alignment = fill, font, BOX, align
    if number:
        cell.number_format = number
    if fill is INPUT:
        cell.protection = FREE
    return cell


def _start(tab: str, current: bool, widths: list[int]):
    """(the workbook, its first tab with the title, where the file comes from and what to fill in)."""
    wb = Workbook()
    wb.properties.creator, wb.properties.title = "Monthly Reports", tab
    ws = wb.active
    ws.title = tab
    day = f"{runs.today():%B} {runs.today().day}, {runs.today().year}"
    ws["A1"], ws["A1"].font = tab, TITLE
    ws["A2"] = f"From the Monthly Reports app: {'the numbers in use on' if current else 'a blank file, made on'} {day}"
    ws["A2"].font = SOFT
    ws["A3"], ws["A3"].font = "Fill in the light yellow cells. The grey cells are calculated.", INK
    ws.row_dimensions[1].height = 28
    for column, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(column)].width = width
    return wb, ws


def _check(ws, cells: str, message: str, **rule) -> None:
    """Let Excel refuse anything else typed in these cells, with this message."""
    check = DataValidation(allow_blank=True, showErrorMessage=True, errorTitle="Please check this cell", error=message, **rule)
    ws.add_data_validation(check)
    for block in cells.split():
        check.add(block)


def _not_negative(ws, cells: str, kind: str, message: str) -> None:
    _check(ws, cells, message, type=kind, operator="greaterThanOrEqual", formula1="0")


def _finish(wb, ws, corner: str, headings: str, help_lines: list[str]) -> bytes:
    """Lock the first tab, set how it is shown and printed, add the help tab and give the file."""
    ws.freeze_panes = corner
    for part in ws.sheet_view.selection:
        if part.pane == "bottomRight":
            part.activeCell = part.sqref = corner
    ws.print_title_rows = headings
    guide = wb.create_sheet("How to fill this in")
    guide["A1"], guide["A1"].font = guide.title, TITLE
    guide.row_dimensions[1].height = 28
    guide.column_dimensions["A"].width, guide.column_dimensions["B"].width = 4, 130
    for row, line in enumerate(help_lines, start=3):
        number, text = guide.cell(row, 1, row - 2), guide.cell(row, 2, line)
        number.font, text.font = SOFT, INK
        number.alignment = Alignment(horizontal="left", vertical="top")
        text.alignment = Alignment(vertical="top", wrap_text=True)
        guide.row_dimensions[row].height = 24
    for sheet in wb.worksheets:
        sheet.sheet_view.showGridLines = False
        sheet.protection.sheet = True  # without a password
        sheet.protection.formatColumns = sheet.protection.formatRows = False  # False = people may
        sheet.page_setup.orientation, sheet.page_setup.paperSize = "landscape", sheet.PAPERSIZE_LETTER
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight = 1, 0
        sheet.page_margins.left = sheet.page_margins.right = 0.4
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


SAVE = ("When you are done, save the file, go back to Setup in the app and import it. "
        "You will see what changes before anything is saved.")


# ------------------------------------------------------------------------------------------- the EQ file
def eq_file(rows: dict | None = None) -> bytes:
    """The Excel file for equity, units and pref; blank without rows.

    rows: {property code: {equity, units, prefRates, prefAmount, prefBasis}}, each if there is one.
    """
    wb, ws = _start("Equity and pref", rows is not None, [38, 18, 10, 12, 12, 18, 16, 20])
    head, first = 5, 6
    for column, text in enumerate((PROPERTY, *EQ_HEADS.values(), f"{PREF_MONTH}\n(By days: for 30 days)"), start=1):
        _put(ws, head, column, text, DARK, WHITE, align=HEADING)
    ws.row_dimensions[head].height = 36
    formats = (MONEY, COUNT, RATE, RATE, MONEY, None)
    for r, (code, prop) in enumerate(runs.PROPERTIES.items(), start=first):
        _put(ws, r, 1, prop.name, LABEL, STRONG, align=INDENTED)
        for column, (value, number) in enumerate(zip(_eq_cells(prop.name, (rows or {}).get(code, {})), formats), start=2):
            _put(ws, r, column, value, INPUT, number=number)
        ws.cell(r, 7).alignment = CENTER
        _put(ws, r, 8, f'=IF(OR(G{r}="",COUNT(F{r})=0),"",F{r}*SUM(D{r}:E{r})*IF(G{r}="By days",30/360,1/12))',
             CALCULATED, number=MONEY)
        ws.row_dimensions[r].height = 21
    last = first + len(runs.PROPERTIES) - 1

    _not_negative(ws, f"B{first}:B{last}", "decimal", "Equity is a number, 0 or more.")
    _not_negative(ws, f"C{first}:C{last}", "whole", "Units is a whole number, 0 or more.")
    _check(ws, f"D{first}:E{last}", "A pref rate is between 0% and 100%, such as 6%.",
           type="decimal", operator="between", formula1="0", formula2="1")
    _not_negative(ws, f"F{first}:F{last}", "decimal", "The pref amount is a number, 0 or more.")
    _check(ws, f"G{first}:G{last}", "Choose Monthly or By days from the list.", type="list",
           formula1=f'"{",".join(BASES)}"', showInputMessage=True, promptTitle=EQ_HEADS["basis"],
           prompt="Monthly: the yearly pref divided by 12. By days: the days of the month divided by 360.")
    return _finish(wb, ws, f"B{first}", f"{head}:{head}", [
        "Fill in the light yellow cells of the first tab. The grey cells are calculated, and everything else is locked.",
        "Every property needs its equity and its units. If you leave a whole row empty, the app has no numbers for that property.",
        "Pref rate: type it as a percentage, such as 6%. Use Pref rate 2 only when the property pays two rates on the same amount.",
        "Pref amount: the amount the rates are paid on. A property without a pref has no rate and no amount.",
        "Pref calculated: choose Monthly (the yearly pref divided by 12) or By days (the days of the month divided by 360).",
        "Pref per month is there to check your numbers. The app does not read it.",
        SAVE])


def _eq_cells(name: str, row: dict) -> tuple:
    """The cells of a property, from Equity to Pref calculated."""
    rates = row.get("prefRates") or []
    if len(rates) > 1:  # a rate of 0 next to another one adds nothing
        rates = [rate for rate in rates if rate] or [0]
    if len(rates) > 2:
        raise HttpError(400, f"{name} has {len(rates)} pref rates and the file has room for two. "
                             "Combine them in its settings first.")
    amount = row.get("prefAmount")
    if not rates and not amount:
        amount = None
    pref = any(rates) or amount
    basis = next(label for label, basis in BASES.items() if basis == (row.get("prefBasis") or "30/360"))
    return (row.get("equity"), row.get("units"), *[*rates, None, None][:2], amount,
            basis if pref or basis == "By days" else None)


# --------------------------------------------------------------------------------------- the CapEx budget
def capex_file(year: int, data: dict | None = None) -> bytes:
    """The Excel file for the CapEx budget of a year; blank without data.

    data: {accounts: {account: {property code: amount}}, names: {account: its name in the file in use},
    projects: {name: {property code: amount}}}. An account that is not one of ACCOUNTS gets its own row.
    """
    current = data is not None
    data = data or {"accounts": {}, "names": {}, "projects": {}}
    names = {**data["names"], **ACCOUNTS}
    accounts = {f"{code} {names.get(code) or 'Other'}": data["accounts"].get(code, {})
                for code in sorted({*ACCOUNTS, *data["accounts"]})}
    projects = dict(data["projects"])
    while len(projects) < len(PROJECT_NAMES):  # the third row is C, unless another row has that name
        projects[next(n for n in PROJECT_NAMES[len(projects):] + PROJECT_NAMES if n not in projects)] = {}

    wb, ws = _start("CapEx budget", current, [40, *[17] * len(runs.PROPERTIES)])
    columns = range(2, 2 + len(runs.PROPERTIES))
    letters = [get_column_letter(column) for column in columns]
    ws["A4"], ws["A4"].font, ws["A4"].alignment = YEAR, STRONG, Alignment(horizontal="right", vertical="center")
    _put(ws, 4, 2, year, INPUT, STRONG, "0", CENTER)
    ws.row_dimensions[4].height = 21
    codes, head, first = 5, 6, 7
    _put(ws, head, 1, ACCOUNT, DARK, WHITE, align=INDENTED)
    for column, prop in zip(columns, runs.PROPERTIES.values()):
        code = ws.cell(codes, column, prop.capex_column)
        code.font, code.alignment = SMALL, Alignment(horizontal="center", vertical="bottom")
        _put(ws, head, column, prop.name, DARK, WHITE, align=HEADING)
    ws.row_dimensions[head].height = 50

    def amounts(start: int, rows: dict, label_fill) -> int:
        """A row for each label with the amounts of the properties; the number of the last one."""
        for r, (label, values) in enumerate(rows.items(), start=start):
            _put(ws, r, 1, label, label_fill, align=INDENTED).data_type = "s"  # never a formula, even with a "="
            for column, code in zip(columns, runs.PROPERTIES):
                _put(ws, r, column, values.get(code), INPUT, number=MONEY)
        return start + len(rows) - 1

    def total(r: int, label: str, formula: str) -> int:
        _put(ws, r, 1, label, CALCULATED, STRONG, align=INDENTED)
        for column, letter in zip(columns, letters):
            _put(ws, r, column, formula.format(c=letter), CALCULATED, STRONG, MONEY)
        return r

    last = amounts(first, accounts, LABEL)
    sum_accounts = total(last + 1, TOTAL_ACCOUNTS, f"=SUM({{c}}{first}:{{c}}{last})")
    _put(ws, sum_accounts + 1, 1, PROJECTS, DARK, WHITE, align=INDENTED)
    for column in columns:
        _put(ws, sum_accounts + 1, column, None, DARK)
    first_project = sum_accounts + 2
    last_project = amounts(first_project, projects, INPUT)
    sum_projects = total(last_project + 1, TOTAL_PROJECTS, f"=SUM({{c}}{first_project}:{{c}}{last_project})")
    total(sum_projects + 1, TOTAL_CAPEX, f"={{c}}{sum_accounts}+{{c}}{sum_projects}")
    for r in range(first, sum_projects + 2):
        ws.row_dimensions[r].height = 18

    _check(ws, "B4", "The year is a whole number, such as 2026.",
           type="whole", operator="between", formula1=str(YEARS[0]), formula2=str(YEARS[-1]))
    _not_negative(ws, f"{letters[0]}{first}:{letters[-1]}{last} {letters[0]}{first_project}:{letters[-1]}{last_project}",
                  "decimal", "A budget is a number, 0 or more.")
    cell = f"A{first_project}"
    _check(ws, f"{cell}:A{last_project}", 'Type a name that does not start with "Project" or "Total", such as Roof.',
           type="custom", formula1=f'AND(LEFT({cell},7)<>"project",LEFT({cell},5)<>"total")')
    return _finish(wb, ws, f"B{first}", f"{codes}:{head}", [
        "Fill in the light yellow cells of the first tab. The grey cells are totals, and everything else is locked.",
        "Type the budget for the whole year, in dollars. Leave a cell empty when there is no budget for that account.",
        "If you leave a whole column empty, the app has no budget for that property. Otherwise it needs an amount for at least one account.",
        "Projects: type a name in place of A, B, C or D, then the amounts. Names are shared by all properties.",
        "To start a new year from these numbers, change the year in cell B4 and choose the same year when you import the file.",
        SAVE])
