# Property Report Builder

Run the commands below from the repo root.

Turns ResMan Excel exports into one self-contained HTML property report: T12, Budget vs. Actual,
Cash Flow, Delinquency, Charts and Files tabs, with Excel and PDF export built in.

## Run

```bash
pip install -r requirements.txt && python monthly/build_report.py input/ -o report.html
```

Put the exports in `input/` (any file names; each file's type is recognised from its contents) and
open `report.html` in a browser. It needs an internet connection only for dropping files on it and for
the Excel and PDF exports (their libraries come from cdnjs).

### What goes in `input/`

| Needed | File | From |
|---|---|---|
| Required | Trailing Profit And Loss Detail (T12) | ResMan |
| Required | Budget Variance | ResMan |
| Required | Cash Flow Statement | ResMan |
| Required | Delinquency | ResMan |
| One-time | EQ Unit file (equity, units, pref per property) | Internal |
| One-time | CapEx budget file (Summary tab) | Internal |
| Optional | General Ledger By Property, same month (fills the Notes column) | ResMan |
| Optional | Monthly leasing workbook (General / Vac+Inc+COC / Renew.NTV tabs) | Internal |

You can drop files for several properties and months at once. The report gets a property/month
switcher. A "T12 workbook" that holds several of these reports as tabs works too.

The command prints what it recognised and which required reports are missing.

### Options

```
python monthly/build_report.py input/ -o report.html        # build
python monthly/build_report.py a.xlsx b.xlsx -o out.html    # specific files
python monthly/build_report.py input/ --summary-json figures.json # also dump key figures read from each report
python monthly/build_report.py input/ --strict              # exit code 2 if a required report is missing
```

## The monthly run on GitHub

To start a run by hand: on GitHub open Actions, pick Monthly Report, press Run workflow, type the property code (for example 49thStr) and the month (for example 2026-09), and leave the last box as it is. Only one report is made at a time: a second one waits for the first.

## Tests

The browser tests need Playwright and its Chromium, and the engine tests need Node:

```bash
pip install playwright
playwright install chromium
python -m unittest discover -s monthly/tests -v
node --test "monthly/tests/*.test.mjs"
```

The tests generate made-up sample exports (`monthly/tests/make_sample_data.py`), so no real data is needed.
To create sample inputs to look at: `python monthly/tests/make_sample_data.py sample_input/`.
