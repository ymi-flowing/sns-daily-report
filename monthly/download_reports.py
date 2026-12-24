"""Get one property's monthly reports from ResMan: sign in, run the saved batch, download its ZIP.

The steps in words, with the control ids, are in RESMAN_STEPS.md. Uses Playwright's sync API.
Only short step sentences are printed: the run's log is public.
"""
from __future__ import annotations

import calendar
import io
import re
import tempfile
import zipfile
import zlib
from datetime import date, datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlsplit
from zoneinfo import ZoneInfo

from playwright.sync_api import Error as PlaywrightError

from .build_report import detect, read_xlsx
from .properties import Property

APP_URL = "https://sns.myresman.com"
AUTH_URL = "https://sns.auth.myresman.com"
BATCH_NAME = "Monthly Reports"
VIEWPORT = {"width": 1440, "height": 1000}  # ResMan hides its form below about 1100 px
SIGN_IN_TIMEOUT = 45  # all limits are in seconds
FIELD_TIMEOUT = 30
RUN_TIMEOUT = 360
DOWNLOAD_TIMEOUT = 90

_RUN_PATH = "/AsyncReports/RunReportBatch"
_DOWNLOAD_PATH = "/Documents/DownloadFolder"
_KINDS = ("t12", "bv", "cfs", "dq", "gl")
_ROW_NAMES = ("Budget Variance", "Cash Flow Statement", "Trailing Profit and Loss", "Delinquency",
              "General Ledger By Property")
_USE_FOR_ALL = ("AccountingPeriodUseForAll", "DateRangeUseForAll")
_UNTICKED = ("ExportOnSeparateExcelTabs", "AddTimeStampToReportFileName", "ExcelExportWithTransactionDetail")

# The report rows of the form: for each, its two period fields and the pieces of text that may name it.
# A row is the largest element around the field that holds no other report's fields.
_ROWS_SCRIPT = r"""() => {
  const form = document.querySelector('#ReportBatchForm');
  const custom = /ReportBatchCustomParameters_(\d+)__/;
  const all = [...form.querySelectorAll('[id]')].filter(e => custom.test(e.id));
  return all.filter(e => e.id.endsWith('__AccountingPeriodID')).map(field => {
    const index = field.id.match(custom)[1];
    let row = field;
    while (row.parentElement && row.parentElement !== form &&
           all.every(e => !row.parentElement.contains(e) || e.id.match(custom)[1] === index))
      row = row.parentElement;
    const texts = [];
    const walker = document.createTreeWalker(row, NodeFilter.SHOW_TEXT);
    while (walker.nextNode())
      if (!walker.currentNode.parentElement.closest('select, script, style, ul')) texts.push(walker.currentNode.textContent);
    all.filter(e => e.id.match(custom)[1] === index && e.id.endsWith('__Type')).forEach(e => texts.push(e.value));
    const two = all.find(e => e.id === field.id.replace(/ID$/, 'TwoID'));
    return {one: field.id, two: two ? two.id : null, texts};
  });
}"""


class DownloadError(Exception):
    """A step in ResMan failed. kind is "signin", "batch" or "download"; the message can be shown to a person."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def _say(text: str) -> None:
    print(text, flush=True)


def _ms(seconds: float) -> float:
    return seconds * 1000


def _same_host(address: str, base: str) -> bool:
    a, b = urlsplit(address), urlsplit(base)
    return (a.scheme, a.netloc.lower()) == (b.scheme, b.netloc.lower())


# ------------------------------------------------------------------------------------------ sign in
def sign_in(page, user: str, password: str) -> None:
    """Sign in once. There is never a second attempt: the login is shared and could get locked."""
    _say("Signing in to ResMan")
    try:
        page.set_viewport_size(VIEWPORT)
        page.goto(f"{APP_URL}/#/Reports", timeout=_ms(SIGN_IN_TIMEOUT))
        # The password is typed only on ResMan's sign-in host.
        page.wait_for_url(lambda url: _same_host(url, AUTH_URL), timeout=_ms(SIGN_IN_TIMEOUT))
        page.locator("[name=Username]").fill(user, timeout=_ms(FIELD_TIMEOUT))
        page.locator("[name=Password]").fill(password, timeout=_ms(FIELD_TIMEOUT))
        page.get_by_role("button", name="Sign in", exact=True).click(timeout=_ms(FIELD_TIMEOUT))
        page.wait_for_url(lambda url: _same_host(url, APP_URL) and "/#/" in url, timeout=_ms(SIGN_IN_TIMEOUT))
    except PlaywrightError:
        # Playwright's own message can quote what was typed, so it is not passed on.
        raise DownloadError("signin", "Could not sign in to ResMan") from None


# ---------------------------------------------------------------------------------------- the batch
def current_month(now: datetime | None = None) -> str:
    """Today's month in New York as YYYY-MM. Delinquency is run for it: it is a snapshot of today."""
    zone = ZoneInfo("America/New_York")
    return f"{now.astimezone(zone) if now else datetime.now(zone):%Y-%m}"


def run_batch(page, prop: Property, month: str, dq_month: str) -> str:
    """Run the batch for one property and month and return the download address ResMan answers with.

    Delinquency gets dq_month, every other report month. OK is pressed only when the whole form reads
    back as asked.
    """
    first = date.fromisoformat(f"{month}-01")
    dq_label = f"{date.fromisoformat(f'{dq_month}-01'):%B %Y}"
    for attempt in (1, 2):
        _say("Filling in the report form")
        try:
            batch = _open_form(page)
            rows = _fill_form(page, prop, f"{first:%B %Y}", dq_label)
            _check_form(page, batch, prop, first, dq_label, rows)
        except PlaywrightError:
            raise DownloadError("batch", "Could not fill in the ResMan report form") from None
        _say("Waiting for ResMan to make the reports")
        address = _press_ok(page)
        if address:
            return address
        if attempt == 1:
            _say("ResMan did not finish the reports, trying once more")
    raise DownloadError("batch", "ResMan did not finish the reports")


def _field(page, field_id: str):
    return page.locator(f'[id="{field_id}"]')


def _chosen(page, select_id: str) -> str:
    """The text of the chosen item of one of ResMan's hidden lists."""
    return _field(page, select_id).evaluate(
        "s => s.selectedIndex < 0 ? '' : s.options[s.selectedIndex].text.trim()", timeout=_ms(FIELD_TIMEOUT))


def _choose(page, select_id: str, text: str, missing: str) -> None:
    """Pick the item with exactly this text. These lists do not filter by typing: open and click."""
    # the list is filled after the field appears
    page.wait_for_function("id => document.getElementById(id)?.options.length > 0", arg=select_id,
                           timeout=_ms(FIELD_TIMEOUT))
    _field(page, f"{select_id}InputButton").click(timeout=_ms(FIELD_TIMEOUT))
    open_list = page.locator("ul.ui-autocomplete:visible")
    open_list.wait_for(timeout=_ms(FIELD_TIMEOUT))
    item = open_list.locator("a").get_by_text(text, exact=True)
    if item.count() != 1:
        raise DownloadError("batch", missing)
    item.click(timeout=_ms(FIELD_TIMEOUT))


def _open_form(page) -> str:
    """From a freshly loaded Reports page, open the run page of the batch. Returns the batch's id."""
    page.set_viewport_size(VIEWPORT)
    page.goto("about:blank")  # a change of "#" alone would keep the old form
    page.goto(f"{APP_URL}/#/Reports", timeout=_ms(FIELD_TIMEOUT))
    _choose(page, "ReportBatchID", BATCH_NAME, f"ResMan has no report batch named {BATCH_NAME}")
    if _chosen(page, "ReportBatchID") != BATCH_NAME:
        raise _wrong("report batch")
    batch = _field(page, "ReportBatchID").input_value(timeout=_ms(FIELD_TIMEOUT))
    _field(page, "RunButton").click(timeout=_ms(FIELD_TIMEOUT))
    page.wait_for_url(lambda url: "RunReportBatch" in url, timeout=_ms(FIELD_TIMEOUT))
    _field(page, "ReportBatchForm").wait_for(timeout=_ms(FIELD_TIMEOUT))
    return batch


def _report_rows(page) -> list[dict]:
    """The form's report rows as {name, one, two}; exactly one of them must be Delinquency."""
    page.wait_for_function("document.querySelector('#ReportBatchForm [id$=\"__AccountingPeriodID\"]')",
                           timeout=_ms(FIELD_TIMEOUT))
    rows = page.evaluate(_ROWS_SCRIPT)
    known = {name.casefold(): name for name in _ROW_NAMES}
    for number, row in enumerate(rows, start=1):
        # "Delinquency", "Delinquency:" and "Delinquency (Period)" all name the row
        labels = {re.sub(r"\(.*?\)|:", "", text).strip().casefold() for text in row.pop("texts")}
        names = {known[label] for label in labels if label in known}
        row["name"] = names.pop() if len(names) == 1 else f"report {number}"
    if [row["name"] for row in rows].count("Delinquency") != 1:
        raise DownloadError("batch", "The ResMan form has no Delinquency period, so the reports were not run")
    return rows


def _fill_form(page, prop: Property, period: str, dq_label: str) -> list[dict]:
    """Set every field, whatever the page remembers. The order matters: see RESMAN_STEPS.md."""
    _choose(page, "PropertyOrGroupID", prop.picker_label,
            "ResMan's property list does not have the property that was asked for")
    missing = "ResMan's list of accounting periods does not have the month that was asked for"
    # ticked first, so that choosing the period copies it into the dates and every report
    for box in _USE_FOR_ALL:
        _field(page, box).check(timeout=_ms(FIELD_TIMEOUT))
    _choose(page, "AccountingPeriodID", period, missing)
    rows = _report_rows(page)
    delinquency = next(row for row in rows if row["name"] == "Delinquency")
    _choose(page, delinquency["one"], dq_label, missing)
    for box in _UNTICKED:
        _field(page, box).uncheck(timeout=_ms(FIELD_TIMEOUT))
    return rows


def _wrong(field: str) -> DownloadError:
    return DownloadError("batch", f"The ResMan form does not show the right {field}, so the reports were not run")


def _date_in(page, field_id: str) -> date | None:
    try:
        return datetime.strptime(_field(page, field_id).input_value(timeout=_ms(FIELD_TIMEOUT)).strip(), "%m/%d/%Y").date()
    except ValueError:
        return None


def _check_form(page, batch: str, prop: Property, first: date, dq_label: str, rows: list[dict]) -> None:
    """Read every field back from the page. A run for another property or month must be impossible."""
    query = parse_qs(urlsplit(urlsplit(page.url).fragment).query)
    if [value.lower() for value in query.get("id", [])] != [batch.lower()]:
        raise _wrong("report batch")
    period = f"{first:%B %Y}"
    if _chosen(page, "PropertyOrGroupID") != prop.picker_label:
        raise _wrong("property")
    if _chosen(page, "AccountingPeriodID") != period:
        raise _wrong("accounting period")
    if _date_in(page, "DefaultDateRange_StartDate") != first:
        raise _wrong("start date")
    if _date_in(page, "DefaultDateRange_EndDate") != first.replace(day=calendar.monthrange(first.year, first.month)[1]):
        raise _wrong("end date")
    for row in rows:
        wanted = dq_label if row["name"] == "Delinquency" else period
        fields = [row["one"]]
        # the second period counts where the form shows it (reports over a range of months)
        if row["two"] and _field(page, f"{row['two']}Input").is_visible():
            fields.append(row["two"])
        if any(_chosen(page, field) != wanted for field in fields):
            raise _wrong(f"{row['name']} period")
    for box in _USE_FOR_ALL:
        if not _field(page, box).is_checked(timeout=_ms(FIELD_TIMEOUT)):
            raise _wrong('"Use for all" box')
    for box in _UNTICKED:
        if _field(page, box).is_checked(timeout=_ms(FIELD_TIMEOUT)):
            raise _wrong("export options")


class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.found += [value for name, value in attrs if name == "href" and value]


def _is_download_address(address: str) -> bool:
    return _same_host(address, APP_URL) and urlsplit(address).path == _DOWNLOAD_PATH


def _press_ok(page) -> str | None:
    """Press OK and wait for the answer to this run. None if it brings no usable download address.

    The address is taken from this answer only: the page may still show the link of an older run.
    """
    def is_run(response):
        return (response.request.method == "POST" and _same_host(response.url, APP_URL)
                and urlsplit(response.url).path == _RUN_PATH)
    try:
        with page.expect_response(is_run, timeout=_ms(RUN_TIMEOUT)) as answer:
            _field(page, "Save").click(timeout=_ms(FIELD_TIMEOUT))
        if not answer.value.ok:
            return None
        message = answer.value.json()["message"]
        links = _Links()
        links.feed(message)
    except (PlaywrightError, ValueError, KeyError, TypeError):
        return None
    return next((a for a in (urljoin(APP_URL, link) for link in links.found) if _is_download_address(a)), None)


# ------------------------------------------------------------------------------------- the download
def _kind_of(data: bytes) -> str | None:
    """Which report an Excel file is, by what is in it. None for any other file."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "report.xlsx"
        path.write_bytes(data)
        try:
            sheets = read_xlsx(path)["sheets"]
        except Exception:  # noqa: BLE001  (openpyxl raises many types on a bad file)
            return None
    kinds = (detect(sheet["rows"]) for sheet in sheets if not sheet["hidden"])
    return next((kind for kind in kinds if kind in _KINDS), None)


def _reports_in(data: bytes) -> dict[str, bytes]:
    """The report files in the ZIP by kind. Names in the ZIP are never used as paths."""
    reports: dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for entry in archive.infolist():
            if not entry.filename.lower().endswith(".xlsx"):
                continue
            content = archive.read(entry)
            kind = _kind_of(content)
            if kind in reports:
                raise DownloadError("download", "The ResMan download holds the same report twice")
            if kind:
                reports[kind] = content
    return reports


def download_batch(page, address: str, out_dir: Path) -> dict[str, Path]:
    """Download the batch's ZIP with the signed-in session and keep its reports as <kind>.xlsx.

    Returns kind -> path. A report that is not in the ZIP is left out; checks.py names it.
    """
    failed = DownloadError("download", "Could not download the reports from ResMan")
    if not _is_download_address(address):
        raise failed
    _say("Downloading the reports")
    reports = None
    for attempt in (1, 2):
        try:
            response = page.context.request.get(address, timeout=_ms(DOWNLOAD_TIMEOUT))
            if response.ok:
                reports = _reports_in(response.body())
                break
        # the last three: a damaged or protected file inside the ZIP
        except (PlaywrightError, zipfile.BadZipFile, zlib.error, RuntimeError, NotImplementedError):
            pass
        if attempt == 1:
            _say("The download did not work, trying once more")
    if reports is None:
        raise failed
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    files = {}
    for kind, content in reports.items():
        files[kind] = out_dir / f"{kind}.xlsx"
        files[kind].write_bytes(content)
    return files
