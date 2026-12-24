"""Get one property's monthly reports from ResMan: sign in, run the saved batch, download its ZIP.

The steps in words, with the control ids, are in RESMAN_STEPS.md. Uses Playwright's sync API.
Only short step sentences are printed: the run's log is public.
"""
from __future__ import annotations

import calendar
import io
import re
import tempfile
import time
import zipfile
import zlib
from datetime import date, datetime
from email.parser import BytesParser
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
_PERIODS_PATH = "/Reports/GetDisplayablePropertyAccountingPeriods"
_DOWNLOAD_PATH = "/Documents/DownloadFolder"
_KINDS = ("t12", "bv", "cfs", "dq", "gl")
_ROW_NAMES = ("Budget Variance", "Cash Flow Statement", "Trailing Profit and Loss", "Delinquency",
              "General Ledger By Property")
_USE_FOR_ALL = ("AccountingPeriodUseForAll", "DateRangeUseForAll")
_UNTICKED = ("ExportOnSeparateExcelTabs", "AddTimeStampToReportFileName", "ExcelExportWithTransactionDetail")

# Two turns of the page's own clock, so that what a choice or an answer sets off has begun.
_SETTLE = "() => new Promise(done => requestAnimationFrame(() => setTimeout(done, 0)))"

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
            with _PeriodRequests(page) as periods:
                batch = _open_form(page)
                rows = _fill_form(page, periods, prop, f"{first:%B %Y}", dq_label)
            expected = _expected(page, batch, prop, first, dq_label, rows)
            _check_form(page, batch, prop, first, dq_label, rows)
        except PlaywrightError:
            raise DownloadError("batch", "Could not fill in the ResMan report form") from None
        _say("Waiting for ResMan to make the reports")
        address = _press_ok(page, expected)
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


class _PeriodRequests:
    """Watches for ResMan asking for a property's accounting periods, which it does after a property is chosen.

    The answer refills the period list and can reset the month, so the period is set only after it.
    """

    def __init__(self, page):
        self.page, self.open = page, set()
        self._listeners = (("request", self._started), ("requestfinished", self._ended),
                           ("requestfailed", self._ended))

    def _started(self, request):
        if _same_host(request.url, APP_URL) and urlsplit(request.url).path == _PERIODS_PATH:
            self.open.add(request)

    def _ended(self, request):
        self.open.discard(request)

    def __enter__(self):
        for event, listener in self._listeners:
            self.page.on(event, listener)
        return self

    def __exit__(self, *exc):
        for event, listener in self._listeners:
            self.page.remove_listener(event, listener)

    def wait(self) -> None:
        """Until every such request is answered. Returns at once if the page sent none."""
        deadline = time.monotonic() + FIELD_TIMEOUT
        self.page.evaluate(_SETTLE)
        while self.open:
            if time.monotonic() > deadline:
                raise DownloadError("batch", "ResMan did not send the list of accounting periods")
            self.page.wait_for_timeout(50)  # also lets the events above arrive
        self.page.evaluate(_SETTLE)  # the page now uses the answer
        self.page.wait_for_function("document.getElementById('AccountingPeriodID')?.options.length > 0",
                                    timeout=_ms(FIELD_TIMEOUT))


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


def _fill_form(page, periods: _PeriodRequests, prop: Property, period: str, dq_label: str) -> list[dict]:
    """Set every field, whatever the page remembers. The order matters: see RESMAN_STEPS.md."""
    _choose(page, "PropertyOrGroupID", prop.picker_label,
            "ResMan's property list does not have the property that was asked for")
    periods.wait()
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


def _period_fields(page, row: dict) -> list[str]:
    """The period fields of a report row that must hold its month."""
    # the second period counts where the form shows it (reports over a range of months)
    if row["two"] and _field(page, f"{row['two']}Input").is_visible():
        return [row["one"], row["two"]]
    return [row["one"]]


def _wrong(field: str) -> DownloadError:
    return DownloadError("batch", f"The ResMan form does not show the right {field}, so the reports were not run")


def _date_in(page, field_id: str) -> date | None:
    return _us_date(_field(page, field_id).input_value(timeout=_ms(FIELD_TIMEOUT)))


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
        if any(_chosen(page, field) != wanted for field in _period_fields(page, row)):
            raise _wrong(f"{row['name']} period")
    for box in _USE_FOR_ALL:
        if not _field(page, box).is_checked(timeout=_ms(FIELD_TIMEOUT)):
            raise _wrong('"Use for all" box')
    for box in _UNTICKED:
        if _field(page, box).is_checked(timeout=_ms(FIELD_TIMEOUT)):
            raise _wrong("export options")


# ------------------------------------------------------------------- the last guard: the request itself
def _expected(page, batch: str, prop: Property, first: date, dq_label: str, rows: list[dict]) -> dict:
    """What the request of this run must hold: the form's own field names and the values of the wanted items."""
    def name_of(field_id):
        return _field(page, field_id).get_attribute("name", timeout=_ms(FIELD_TIMEOUT))

    def value_of(field_id, text, what):
        values = _field(page, field_id).evaluate(
            "(s, text) => [...s.options].filter(o => o.text.trim() === text).map(o => o.value)", text,
            timeout=_ms(FIELD_TIMEOUT))
        if len(values) != 1:
            raise _wrong(what)
        return what, name_of(field_id), values[0]

    period = f"{first:%B %Y}"
    values = [value_of("PropertyOrGroupID", prop.picker_label, "property"),
              value_of("AccountingPeriodID", period, "accounting period")]
    for row in rows:
        wanted = dq_label if row["name"] == "Delinquency" else period
        values += [value_of(field, wanted, f"{row['name']} period") for field in _period_fields(page, row)]
    last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
    return {
        "batch": batch,
        # the form's fields that carry the batch; if it has none, the address of the request must
        "batch_names": page.evaluate(
            """batch => [...document.querySelector('#ReportBatchForm').elements]
                 .filter(e => e.name && e.value.toLowerCase() === batch.toLowerCase()).map(e => e.name)""", batch),
        "values": values,
        "dates": [("start date", name_of("DefaultDateRange_StartDate"), first),
                  ("end date", name_of("DefaultDateRange_EndDate"), last)],
        "boxes": [name_of(box) for box in _UNTICKED],
    }


def _form_fields(content_type: str, body: bytes) -> dict[str, list[str]]:
    """The fields of a posted form, of either kind a browser sends."""
    if content_type.lower().startswith("multipart/form-data"):
        message = BytesParser().parsebytes(b"Content-Type: " + content_type.encode() + b"\r\n\r\n" + body)
        fields: dict[str, list[str]] = {}
        for part in message.get_payload():
            name = part.get_param("name", header="content-disposition")
            fields.setdefault(name, []).append(part.get_payload(decode=True).decode("utf-8"))
        return fields
    return parse_qs(body.decode("utf-8"), keep_blank_values=True)


def _us_date(text: str) -> date | None:
    try:
        return datetime.strptime(text.strip(), "%m/%d/%Y").date()
    except ValueError:
        return None


def _difference(address: str, fields: dict[str, list[str]], expected: dict) -> str | None:
    """The first field of the request that is not as asked, or None if all of them are."""
    batch = expected["batch"].lower()
    carried = [fields.get(name, []) for name in expected["batch_names"]]
    if not carried:
        carried = [parse_qs(urlsplit(address).query).get("id", [])]
    if any(not got or {value.lower() for value in got} != {batch} for got in carried):
        return "report batch"
    for what, name, value in expected["values"]:
        if set(fields.get(name, [])) != {value}:
            return what
    for what, name, day in expected["dates"]:
        got = fields.get(name, [])
        if not got or any(_us_date(text) != day for text in got):
            return what
    # an unticked box sends nothing or "false"; a ticked one sends "true" as well
    if any(set(fields.get(name, [])) - {"false"} for name in expected["boxes"]):
        return "export options"
    return None


# ------------------------------------------------------------------------------------------ the answer
class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.found += [value for name, value in attrs if name == "href" and value]


def _is_download_address(address: str) -> bool:
    return _same_host(address, APP_URL) and urlsplit(address).path == _DOWNLOAD_PATH


def _is_run_address(address: str) -> bool:
    return _same_host(address, APP_URL) and urlsplit(address).path == _RUN_PATH


def _press_ok(page, expected: dict) -> str | None:
    """Press OK and wait for the answer to this run. None if it brings no usable download address.

    The request is compared with what was asked before it leaves the browser: if anything differs
    it is stopped there and DownloadError is raised. The address is taken from this run's answer
    only: the page may still show the link of an older run.
    """
    refused, answered, failed = [], [], []

    def guard(route):
        request = route.request
        if request.method != "POST":
            return route.continue_()
        try:
            fields = _form_fields(request.headers.get("content-type", ""), request.post_data_buffer or b"")
            field = _difference(request.url, fields, expected)
        except Exception:  # noqa: BLE001  (what cannot be read is not let through)
            field = "request"
        if field:
            refused.append(field)
            return route.abort()
        return route.continue_()

    def on_response(response):
        if response.request.method == "POST" and _is_run_address(response.url):
            answered.append(response)

    def on_failure(request):
        if request.method == "POST" and _is_run_address(request.url):
            failed.append(request)

    page.route(_is_run_address, guard)
    page.on("response", on_response)
    page.on("requestfailed", on_failure)
    try:
        deadline = time.monotonic() + RUN_TIMEOUT
        _field(page, "Save").click(timeout=_ms(FIELD_TIMEOUT))
        while not (answered or failed or refused) and time.monotonic() < deadline:
            page.wait_for_timeout(100)  # also lets the guard and the listeners run
        if refused:
            raise _wrong(refused[0])
        if not answered or not answered[0].ok:
            return None
        links = _Links()
        links.feed(answered[0].json()["message"])
    except (PlaywrightError, ValueError, KeyError, TypeError):
        if refused:
            raise _wrong(refused[0]) from None
        return None
    finally:
        page.remove_listener("response", on_response)
        page.remove_listener("requestfailed", on_failure)
        page.unroute(_is_run_address, guard)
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
