# Monthly Reports: notes for the next person

Read this before changing anything here.

## Goal

Roi-Cap (asset manager; SNS Multi Family Management runs the properties in ResMan) needs a monthly report
per property: the ResMan reports plus the calculations the team used to do by hand in Excel. The app makes
the report on request, lets the team edit its notes, and keeps the final versions.

A report has these tabs: Summary, T12 (12-month P&L with ratios, returns on equity and notes), Budget vs.
Actual (with cash-on-cash: actual, OPS and investor), Cash Flow (every 1750 CapEx account against the
yearly budget), Delinquency and Charts. It exports to Excel and PDF.

## Files

| File | What it does |
|---|---|
| `../monthly.html` | The Monthly page: making reports, the finals, the setup files |
| `../api/monthly_*.py` | The Vercel functions: session, runs, report, notes, final, setup |
| `web.py` | Team password, cookie and answers, shared by the functions |
| `runs.py` | Starts and follows the GitHub run, reads drafts |
| `reports.py` | Opens a draft or a final, downloads, saves notes |
| `finals.py`, `final_index.py` | Mark final and the list of finals |
| `setup_data.py` | EQ file, CapEx budgets and typed settings |
| `state.py` | What a report carries inside its HTML, read from the data branch |
| `github_store.py` | Reading and writing the data branch through GitHub's API |
| `run.py` | One step of a run: `signin`, `batch`, `download`, `check`, `build` |
| `stopped.py` | Says why a run stopped when no step could |
| `download_reports.py`, `RESMAN_STEPS.md` | ResMan in a browser (Playwright), in code and in words |
| `checks.py` | Are the downloads the right reports, property and month |
| `properties.json`, `properties.py` | The nine properties: codes and names in ResMan, EQ file and CapEx file |
| `engine.js` | All parsing and business calculations |
| `report*.js`, `report.css`, `templates/` | The report page |
| `build_report.py` | Excel files in, one HTML report out (used by the run, and by hand) |
| `tests/` | Python and engine tests; `tests/browser/` needs Chromium |
| `../.github/workflows/monthly-report.yml` | The run. The app follows it by its step names |

## How a report is made

1. The page asks for a property and a month. `runs.py` starts the workflow.
2. The run signs in to ResMan, runs the saved report batch, downloads it, checks the files and builds the
   HTML. It keeps the result as a run artifact (the draft, 30 days). A failed run keeps `error.json` and
   sometimes a screenshot (7 days).
3. Opening a draft puts today's notes, settings and setup files into it.
4. Mark final stores it on the data branch.

Rules for the run:

- **One report at a time**, for all properties together. The login is shared.
- **Delinquency is always the current month** (New York time): it is a picture of today, not of the report
  month. The other reports are for the month asked.
- **Never edit, rename, reschedule or delete the ResMan batch named "Monthly Reports".** The run only picks
  it and runs it. The program depends on its name and its five reports.
- Sign in is tried once. A second try could lock the shared login.
- The workflow log and artifacts are public: only fixed sentences are printed, never an exception's message.

## Three modes of the report page

| Mode | When | Notes |
|---|---|---|
| draft | A run's report opened through the app | Can be edited, can be marked final |
| view | A final, or a downloaded copy of a report | Read only |
| stand-alone | Built by hand or files dropped on the page | Saved in the browser only; has a Files tab |

`report-state` inside the HTML holds the mode and everything stored; stand-alone pages have none.

## Data branch: `monthly-data`

Written by the app only (do not edit by hand). Vercel does not deploy it.

```
notes/<code>/<month>.json             notes of a report
settings/<code>.json                  typed settings and CapEx by month
setup/eq-unit.xlsx|json               the EQ file in use
setup/capex-budget-<year>.xlsx|json   the CapEx budget in use, per year
finals/index.json                     every final; one per property and month is current
finals/<month>/<code>/v<N>/           report.html, source/<kind>.xlsx, meta.json (never rewritten)
```

The repo is public, so what is on this branch is public too (decided by the user). Real data goes only on
this branch: never into code, tests, the main branch or a log.

## Input files

A file's type is found from its contents, not its name (`detect()`, in `engine.js` and in
`build_report.py`; change both). ResMan exports start with the property in A1, the report title in A3 and
the period in A4.

| Report | Kind | Needed | Notes |
|---|---|---|---|
| Trailing Profit And Loss Detail | `t12` | yes | 12 month columns, oldest first, then `Adjusted Total` |
| Budget Variance | `bv` | yes | month block and Year To Date block |
| Cash Flow Statement | `cfs` | yes | investing values (1750) are negative: cash spent |
| Delinquency | `dq` | yes | holds names and phones; footer row has count and totals |
| General Ledger By Property | `gl` | no | fills the notes; credit can sit one cell to the right |
| EQ Unit file | setup | once | name, equity, units, pref rates and amount |
| CapEx budget, `Summary` tab | setup | per year | 1750 rows per property code, plus projects |

The stand-alone page also reads a monthly leasing workbook and a "T12 workbook" with several reports as tabs.

## Rules from the user (keep all of them)

The numbers are the ones used since the first version.

- R1. Never change the source files. Open them read-only.
- R2. 4100-0001 Rent is shown inside 4100-0010 Gross Potential Rent (a setting, on by default).
- R3. The old workbook has mistakes; the app calculates correctly: returns use the report's own month (not
  the one before), trailing-12 ROE is shown plain with the workbook's way beside it, year-to-date and quarter
  are calculated live, bad debt % is positive.
- R4. T12 notes come from the ledger's Description column, per account. A line for each
  kind of entry: "24 x Late Fee Charges = $6,000". Ledger lines carry the sign of the figure in the report
  (`ledgerSign`), so income is plus. Every note can be edited by hand,
  per property and month, and is marked "edited". Clicking a note or a figure opens a popup: the ledger
  lines, sortable by column, and the note, locked until its pen is clicked.
- R5. No 5-month average column in the T12 table. The 5-month averages tile stays.
- R6. Every chart has value labels and a Full screen button. NOI is a bar, not a line.
- R7. Cash Flow comes from the ResMan Cash Flow Statement, has notes, and lists every 1750 account, also
  those with no activity (greyed, "no budget" or 0% used).
- R8. CapEx budget comes from the budget file's Summary tab. Projects are part of the budget. A workbook's
  own CashFlow tab never overrides it.
- R9. Equity, units and pref come from the EQ file and do not change by month. No pref in the file means the
  property has no pref. The file's "Principal paid" columns are the pref payment: do not subtract it twice.
  Equity from another workbook never overrides this file.
- R10. Excel and PDF export of the whole report, also when the HTML is opened as a file.
- R11. Stand-alone page: property and month switcher; "Remove this month" asks for a second click.
- R12. Sticky slim header, filter box per table, the note on hover over a figure, zebra rows and row hover, compact
  mode, good contrast in dark mode. The delinquency table has filters and lines of one height.
  Headings stay below the navigation while the page scrolls. Marked cells show their sum, average and count
  (`report-marks.js`). The first column can be made wider or narrower (`report-widths.js`).
- R13. Say which required reports are missing, and in each empty tab what it needs.
- R14. Excel dates can arrive just before midnight: move each date to midday before reading it (`fixD`).
- R15. One report of each kind per file. A visible tab beats a hidden one.
- R16. Delinquency belongs to the report month's set, although it is dated the current month.
- R17. The operating cash flow tile reads `TOTAL OPERATING ACTIVITIES` (exact case).
- R18. Money in tables as accounting style with a dollar sign, also in Excel (minus values as "- $100", a short dash for zero); percentages
  with 1 to 2 decimals.
- R19. The stand-alone page keeps data in the browser. The app stores it only on the data branch.
- R20. A "Settings updated from your workbook" message clears on the next upload or switch.
- R21. A ledger uploaded alone still opens its property.
- R22. The leasing workbook does not name its property: it goes to the T12's property in the same batch.

## Running and testing

See `README.md` here and the Monthly section of `../README.md`. Python reads only a few figures straight
from the files; business calculations live in `engine.js` and nowhere else. Use made-up data in tests.

`requirements-run.txt` pins what the run installs beside the ResMan password, by version and hash.
