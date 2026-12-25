"""Get one property's monthly reports from ResMan: sign in, run the saved batch, download its ZIP.

The steps in words, with the control ids, are in RESMAN_STEPS.md. Uses Playwright's sync API.
Only short step sentences are printed: the run's log is public.
"""
from __future__ import annotations

import calendar
import contextlib
import functools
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

from .build_report import KINDS, detect, read_xlsx
from .properties import Property

APP_URL = "https://sns.myresman.com"
AUTH_URL = "https://sns.auth.myresman.com"
BATCH_NAME = "Monthly Reports"
VIEWPORT = {"width": 1440, "height": 1000}  # ResMan hides its form below about 1100 px
SIGN_IN_TIMEOUT = 45  # all limits are in seconds
FIELD_TIMEOUT = 30
RUN_TIMEOUT = 360
DOWNLOAD_TIMEOUT = 90
SETTLE_TIMEOUT = 5  # how long the page gets to fill its own fields after a choice
QUIET = 1  # how long the form must stay as asked before it is believed

_RUN_PATH = "/AsyncReports/RunReportBatch"
_PERIODS_PATH = "/Reports/GetDisplayablePropertyAccountingPeriods"
_DOWNLOAD_PATH = "/Documents/DownloadFolder"
SIGNED_OUT = "ResMan asked to sign in again"
_FORM_BATCH = '#ReportBatchForm [id="ReportBatchID"]'  # the run page's own batch list
# the batch's reports and the type of each as the form states it (compared without spaces and case)
_TYPES = {"Budget Variance": "period", "Cash Flow Statement": "periodrange", "Trailing Profit and Loss": "period",
          "Delinquency": "period", "General Ledger By Property": "periodrange"}
_TWO_PERIODS = ("Cash Flow Statement", "Trailing Profit and Loss", "General Ledger By Property")
_USE_FOR_ALL = ("AccountingPeriodUseForAll", "DateRangeUseForAll")
_UNTICKED = ("ExportOnSeparateExcelTabs", "AddTimeStampToReportFileName", "ExcelExportWithTransactionDetail")
# The dates a report row sends besides the form's own (StartDate, EndDate2, StartDateInput ...), by
# field name, with dots and brackets or with underscores. "Use for all" copies the main dates into them.
_ROW_DATE = r"ReportBatchCustomParameters(?:\[(\d+)\]\.|_(\d+)__)(Start|End)Date(?:2|Input)?$"
_HERE = Path(__file__).resolve().parent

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
    const id = end => { const found = all.find(e => e.id === field.id.replace(/AccountingPeriodID$/, end)); return found ? found.id : null; };
    return {one: field.id, two: id('AccountingPeriodTwoID'), type: id('Type'), texts};
  });
}"""


class DownloadError(Exception):
    """A step in ResMan failed. kind is "signin", "batch" or "download"; the message can be shown to a person."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def where(error: BaseException) -> str:
    """The error's type and the last line of this package it came through. Never its message."""
    place, step = "", error.__traceback__
    while step:
        code = step.tb_frame.f_code
        if Path(code.co_filename).resolve().parent == _HERE:
            place = f" in {code.co_name}, line {step.tb_lineno} of {Path(code.co_filename).name}"
        step = step.tb_next
    return f"{type(error).__name__}{place}"


def _only_download_errors(kind: str, message: str):
    """Whatever goes wrong inside comes out as a DownloadError, without the original message."""
    def wrap(function):
        @functools.wraps(function)
        def run(*args, **kwargs):
            try:
                return function(*args, **kwargs)
            except DownloadError:
                raise
            except Exception as e:  # noqa: BLE001  (the message of the original can quote what was typed)
                _say(where(e))
                raise DownloadError(kind, message) from None
        return run
    return wrap


@contextlib.contextmanager
def _while_signed_in(page, kind: str):
    """A failure that leaves the page on the sign-in host is a lost session, not what was being done."""
    try:
        yield
    except Exception:
        if _same_host(page.url, AUTH_URL):
            raise DownloadError(kind, SIGNED_OUT) from None
        raise


def _say(text: str) -> None:
    print(text, flush=True)


def _ms(seconds: float) -> float:
    return seconds * 1000


def _same_host(address: str, base: str) -> bool:
    a, b = urlsplit(address), urlsplit(base)
    return (a.scheme, a.netloc.lower()) == (b.scheme, b.netloc.lower())


# ------------------------------------------------------------------------------------------ sign in
@_only_download_errors("signin", "Could not sign in to ResMan")
def sign_in(page, user: str, password: str) -> None:
    """Sign in once. There is never a second attempt: the login is shared and could get locked.

    The error says where it stopped, in one of a few sentences written here. Nothing is copied from
    the page: there is no picture of a failed sign-in, and these sentences are public.
    """
    _say("Signing in to ResMan")
    stopped_at = "ResMan did not open"
    try:
        page.set_viewport_size(VIEWPORT)
        page.goto(f"{APP_URL}/#/Reports", timeout=_ms(SIGN_IN_TIMEOUT))
        stopped_at = "ResMan did not show its sign-in page"
        # The password is typed only on ResMan's sign-in host.
        page.wait_for_url(lambda url: _same_host(url, AUTH_URL), timeout=_ms(SIGN_IN_TIMEOUT))
        stopped_at = "ResMan's sign-in page did not look as expected"
        page.locator("[name=Username]").fill(user, timeout=_ms(FIELD_TIMEOUT))
        page.locator("[name=Password]").fill(password, timeout=_ms(FIELD_TIMEOUT))
        page.get_by_role("button", name="Sign in", exact=True).click(timeout=_ms(FIELD_TIMEOUT))
        stopped_at = None  # it depends on the page that is left
        page.wait_for_url(lambda url: _same_host(url, APP_URL) and "/#/" in url, timeout=_ms(SIGN_IN_TIMEOUT))
    except Exception:  # noqa: BLE001  (the message of the original can quote what was typed)
        raise DownloadError("signin", f"Could not sign in to ResMan. {stopped_at or _after_the_password(page)}.") from None


def _after_the_password(page) -> str:
    """Where the page is when the app did not come up after the password was sent."""
    if not _same_host(page.url, AUTH_URL):
        return "ResMan did not open after the sign-in"
    if page.locator("[name=Password]").count():
        return "ResMan stayed on the sign-in page"
    return "ResMan asked for something else after the password"


# ---------------------------------------------------------------------------------------- the batch
@_only_download_errors("batch", "Could not tell which month it is")
def current_month(now: datetime | None = None) -> str:
    """Today's month in New York as YYYY-MM. Delinquency is run for it: it is a snapshot of today."""
    zone = ZoneInfo("America/New_York")
    return f"{now.astimezone(zone) if now else datetime.now(zone):%Y-%m}"


@_only_download_errors("batch", "Could not fill in the ResMan report form")
def run_batch(page, prop: Property, month: str, dq_month: str) -> str:
    """Run the batch for one property and month and return the download address ResMan answers with.

    Delinquency gets dq_month, every other report month. OK is pressed only when the whole form reads
    back as asked.
    """
    first = date.fromisoformat(f"{month}-01")
    dq_label = f"{date.fromisoformat(f'{dq_month}-01'):%B %Y}"
    with _while_signed_in(page, "batch"):
        for attempt in (1, 2):
            _say("Filling in the report form")
            with _PeriodRequests(page) as periods:
                batch = _open_form(page)
                rows = _fill_form(page, periods, prop, first, dq_label)
                expected = _expected(page, batch, prop, first, dq_label, rows)
                _check_form(page, batch, prop, first, dq_label, rows)
                periods.check()
            _say("Waiting for ResMan to make the reports")
            address = _press_ok(page, expected)
            if address:
                return address
            if attempt == 1:
                _say("ResMan did not finish the reports, trying once more")
        raise DownloadError("batch", "ResMan did not finish the reports")


def _field(page, field_id: str):
    """The field with this id; a selector starting with "#" is taken as it is."""
    return page.locator(field_id if field_id.startswith("#") else f'[id="{field_id}"]').first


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
        self.page, self.open, self.failed = page, set(), False
        self._listeners = (("request", self._started), ("response", self._answered),
                           ("requestfinished", self._ended), ("requestfailed", self._broke))

    def _started(self, request):
        if _same_host(request.url, APP_URL) and urlsplit(request.url).path == _PERIODS_PATH:
            self.open.add(request)

    def _answered(self, response):
        if response.request in self.open and not response.ok:
            self.failed = True

    def _broke(self, request):
        if request in self.open:
            self.failed = True
        self._ended(request)

    def _ended(self, request):
        self.open.discard(request)

    def check(self) -> None:
        """A failed answer stops the run: the period list cannot be trusted."""
        if self.failed:
            raise DownloadError("batch", "ResMan did not send the list of accounting periods")

    def __enter__(self):
        for event, listener in self._listeners:
            self.page.on(event, listener)
        return self

    def __exit__(self, *exc):
        for event, listener in self._listeners:
            with contextlib.suppress(Exception):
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
        self.check()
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
    """The form's report rows as {name, one, two, type}; exactly one of them must be Delinquency."""
    page.wait_for_function("document.querySelector('#ReportBatchForm [id$=__AccountingPeriodID]')",
                           timeout=_ms(FIELD_TIMEOUT))
    rows = page.evaluate(_ROWS_SCRIPT)
    known = {name.casefold(): name for name in _TYPES}
    for number, row in enumerate(rows, start=1):
        # "Delinquency", "Delinquency:" and "Delinquency (Period)" all name the row
        labels = {re.sub(r"\(.*?\)|:", "", text).strip().casefold() for text in row.pop("texts")}
        names = {known[label] for label in labels if label in known}
        row["name"] = names.pop() if len(names) == 1 else f"report {number}"
    if [row["name"] for row in rows].count("Delinquency") != 1:
        raise DownloadError("batch", "The ResMan form has no Delinquency period, so the reports were not run")
    return rows


def _last_day(first: date) -> date:
    return first.replace(day=calendar.monthrange(first.year, first.month)[1])


def _shown(page, select_id: str) -> bool:
    return _field(page, f"{select_id}Input").is_visible()


def _row_dates(page) -> list[tuple[str, str, bool, str]]:
    """Every date the report rows send: (field name, row number, whether it is an end date, its value)."""
    fields = page.evaluate("() => [...document.querySelector('#ReportBatchForm').elements].map(e => [e.name, e.value])")
    found = ((name, re.search(_ROW_DATE, name), value) for name, value in fields)
    return [(name, m[1] or m[2], m[3] == "End", value) for name, m, value in found if m]


def _other_day(value: str, wanted: date) -> bool:
    """Whether a row's date field holds something else than the wanted day. An empty one holds no month."""
    return bool(value.strip()) and _us_date(value) != wanted


def _row_names(rows: list[dict]) -> dict[str, str]:
    """Row number, as it stands in the field names -> the report's name."""
    return {re.search(r"_(\d+)__", row["one"])[1]: row["name"] for row in rows}


def _targets(page, rows: list[dict], period: str, dq_label: str) -> list[tuple]:
    """What must be right after the main period: ("date" or "list", field id, what it must hold), and
    ("row date", field name, day) for the dates of the report rows."""
    first = datetime.strptime(period, "%B %Y").date()
    targets = [("date", "DefaultDateRange_StartDate", first), ("date", "DefaultDateRange_EndDate", _last_day(first))]
    for row in rows:
        wanted = dq_label if row["name"] == "Delinquency" else period
        targets.append(("list", row["one"], wanted))
        if row["two"] and _shown(page, row["two"]):
            targets.append(("list", row["two"], wanted))
    targets += {("row date", name, _last_day(first) if end else first) for name, _, end, _ in _row_dates(page)}
    return targets


def _off(page, targets: list[tuple]) -> list[tuple]:
    """The targets whose field does not hold what it must."""
    read = {"list": _chosen, "date": _date_in}
    dates = _row_dates(page) if any(t[0] == "row date" for t in targets) else []

    def off(kind, field, wanted):
        if kind == "row date":
            return any(_other_day(value, wanted) for name, _, _, value in dates if name == field)
        return read[kind](page, field) != wanted
    return [t for t in targets if off(*t)]


def _set(page, target: tuple) -> None:
    kind, field_id, wanted = target
    if kind == "list":
        _choose(page, field_id, wanted, "ResMan's list of accounting periods does not have the month that was asked for")
    elif kind == "row date":
        for field in page.locator(f'#ReportBatchForm [name="{field_id}"]').all():
            if field.is_visible():
                field.fill(f"{wanted:%m/%d/%Y}", timeout=_ms(FIELD_TIMEOUT))
                field.press("Tab", timeout=_ms(FIELD_TIMEOUT))
            else:  # nothing to type into: the value the form will send is set
                field.evaluate("(e, value) => { e.value = value; }", f"{wanted:%m/%d/%Y}")
    else:
        field = _field(page, field_id)
        field.fill(f"{wanted:%m/%d/%Y}", timeout=_ms(FIELD_TIMEOUT))
        field.press("Tab", timeout=_ms(FIELD_TIMEOUT))  # closes a date picker


def _follow(page, periods: _PeriodRequests, targets: list[tuple]) -> None:
    """Give the page time to get there by itself: it copies and refills a moment after a choice.

    The first target is the main period. The page never puts that one right by itself, so a wrong
    one returns at once.

    Returns once every target has held for QUIET seconds with no period request open, or after
    SETTLE_TIMEOUT. What is still off then is the caller's to set.
    """
    deadline, since = time.monotonic() + SETTLE_TIMEOUT, None
    while True:
        if periods.open:
            periods.wait()
            deadline, since = time.monotonic() + SETTLE_TIMEOUT, None
        periods.check()
        if _off(page, targets[:1]):
            return
        now = time.monotonic()
        since = None if _off(page, targets) else since or now
        if (since and now - since >= QUIET) or now >= deadline:
            return
        page.wait_for_timeout(50)


def _bring(page, periods: _PeriodRequests, main: tuple, others: list[tuple]) -> None:
    """Make the form hold the main period and the others, setting what the page did not."""
    _follow(page, periods, [main, *others])
    if _off(page, [main]):  # a late list of periods resets the month; choosing it copies it again
        _set(page, main)
        _follow(page, periods, [main, *others])
        if _off(page, [main]):
            _set(page, main)
    for target in _off(page, others):
        _set(page, target)


def _fill_form(page, periods: _PeriodRequests, prop: Property, first: date, dq_label: str) -> list[dict]:
    """Set every field, whatever the page remembers. The order matters: see RESMAN_STEPS.md."""
    _choose(page, "PropertyOrGroupID", prop.picker_label,
            "ResMan's property list does not have the property that was asked for")
    periods.wait()
    period = f"{first:%B %Y}"
    main = ("list", "AccountingPeriodID", period)
    # ticked first, so that choosing the period copies it into the dates and every report
    for box in _USE_FOR_ALL:
        _field(page, box).check(timeout=_ms(FIELD_TIMEOUT))
    _set(page, main)
    rows = _report_rows(page)
    delinquency = next(row for row in rows if row["name"] == "Delinquency")
    targets = _targets(page, rows, period, dq_label)
    # Delinquency last: the page's copy of the main period would overwrite it
    _bring(page, periods, main, [t for t in targets if t[1] not in (delinquency["one"], delinquency["two"])])
    _set(page, ("list", delinquency["one"], dq_label))
    for box in _UNTICKED:
        _field(page, box).uncheck(timeout=_ms(FIELD_TIMEOUT))
    _bring(page, periods, main, targets)
    return rows


def _period_checks(page, row: dict, period: str, dq_label: str) -> list[tuple[str, set[str]]]:
    """The period fields a row sends and the months each may hold ("" is nothing chosen).

    Cash Flow, Trailing Profit and Loss and the ledger must show a second period. A second period
    of another report is compared too if it is there, seen or not.
    """
    wanted = dq_label if row["name"] == "Delinquency" else period
    two = row["two"]
    required = row["name"] in _TWO_PERIODS
    if required and not (two and _shown(page, two)):
        raise _wrong(f"{row['name']} period")
    checks = [(row["one"], {wanted})]
    if two:
        # unseen, it may be left empty or hold the main period, which "Use for all" copies into it
        checks.append((two, {wanted} if required or _shown(page, two) else {"", wanted, period}))
    return checks


def _plain(text: str) -> str:
    return "".join(text.split()).casefold()


def _type_list(page, row: dict):
    """The list that holds a row's type. The same id and name can also be on a hidden input."""
    return page.locator(f'select[id="{row["type"]}"]').first


def _type_is(page, row: dict, kind: str) -> bool:
    """Whether the row's type list shows this kind and everything sent under its name says the same."""
    if not row["type"]:
        return False
    return _type_list(page, row).evaluate(
        """(list, kind) => {
             const chosen = list.options[list.selectedIndex];
             return !!chosen && chosen.text.replace(/\\s/g, '').toLowerCase() === kind &&
               [...list.form.elements].every(e => e.name !== list.name || e.value === chosen.value);
           }""", kind, timeout=_ms(FIELD_TIMEOUT))


def _type_values(page, row: dict, kind: str | None) -> set[str]:
    """The values that may be sent for a row's type: those of the items of the wanted kind."""
    listed = _type_list(page, row)
    if not kind:  # a report this module does not know: its type must go out as it is
        return {listed.input_value(timeout=_ms(FIELD_TIMEOUT))}
    options = listed.evaluate("s => [...s.options].map(o => [o.text, o.value])", timeout=_ms(FIELD_TIMEOUT))
    values = {value for text, value in options if _plain(text) == kind}
    if not values:
        raise _wrong(f"{row['name']} type")
    return values


def _wrong(field: str) -> DownloadError:
    return DownloadError("batch", f"The ResMan form does not show the right {field}, so the reports were not run")


def _date_in(page, field_id: str) -> date | None:
    return _us_date(_field(page, field_id).input_value(timeout=_ms(FIELD_TIMEOUT)))


def _check_form(page, batch: str, prop: Property, first: date, dq_label: str, rows: list[dict]) -> None:
    """Read every field back from the page. A run for another property or month must be impossible."""
    query = parse_qs(urlsplit(urlsplit(page.url).fragment).query)
    if ([value.lower() for value in query.get("id", [])] != [batch.lower()]
            or _chosen(page, _FORM_BATCH) != BATCH_NAME
            or _field(page, _FORM_BATCH).input_value(timeout=_ms(FIELD_TIMEOUT)).lower() != batch.lower()):
        raise _wrong("report batch")
    period = f"{first:%B %Y}"
    if _chosen(page, "PropertyOrGroupID") != prop.picker_label:
        raise _wrong("property")
    if _chosen(page, "AccountingPeriodID") != period:
        raise _wrong("accounting period")
    if _date_in(page, "DefaultDateRange_StartDate") != first:
        raise _wrong("start date")
    if _date_in(page, "DefaultDateRange_EndDate") != _last_day(first):
        raise _wrong("end date")
    for row in rows:
        kind = _TYPES.get(row["name"])
        if kind and not _type_is(page, row, kind):
            raise _wrong(f"{row['name']} type")
        for field, months in _period_checks(page, row, period, dq_label):
            if _chosen(page, field) not in months:
                raise _wrong(f"{row['name']} period")
    names = _row_names(rows)
    for _, number, end, value in _row_dates(page):
        if _other_day(value, _last_day(first) if end else first):
            raise _wrong(f"{names.get(number, 'report')} dates")
    for box in _UNTICKED:
        if _field(page, box).is_checked(timeout=_ms(FIELD_TIMEOUT)):
            raise _wrong("export options")


# ------------------------------------------------------------------- the last guard: the request itself
def _expected(page, batch: str, prop: Property, first: date, dq_label: str, rows: list[dict]) -> dict:
    """What the request of this run must hold: the form's own field names and the values of the wanted items."""
    def name_of(field_id, what):
        name = _field(page, field_id).get_attribute("name", timeout=_ms(FIELD_TIMEOUT))
        if not name:
            raise _wrong(what)
        return name

    def values_of(field_id, texts, what):
        """The values the field may send: those of the wanted items. Its own list, as ids can differ."""
        options = _field(page, field_id).evaluate(
            "s => [...s.options].map(o => [o.text.trim(), o.value])", timeout=_ms(FIELD_TIMEOUT))
        values = {""} if "" in texts else set()
        for text in texts - {""}:
            found = [value for label, value in options if label == text]
            if len(found) > 1 or (not found and "" not in texts):
                raise _wrong(what)
            values.update(found)
        return what, name_of(field_id, what), values

    period = f"{first:%B %Y}"
    values = [values_of(_FORM_BATCH, {BATCH_NAME}, "report batch"),
              values_of("PropertyOrGroupID", {prop.picker_label}, "property"),
              values_of("AccountingPeriodID", {period}, "accounting period")]
    if {value.lower() for value in values[0][2]} != {batch.lower()}:
        raise _wrong("report batch")
    for row in rows:
        what = f"{row['name']} period"
        values += [values_of(field, months, what) for field, months in _period_checks(page, row, period, dq_label)]
        if row["type"]:
            what = f"{row['name']} type"
            name = _type_list(page, row).get_attribute("name", timeout=_ms(FIELD_TIMEOUT))
            if not name:
                raise _wrong(what)
            values.append((what, name, _type_values(page, row, _TYPES.get(row["name"]))))
    return {
        "values": values,
        "dates": [("start date", name_of("DefaultDateRange_StartDate", "start date"), first),
                  ("end date", name_of("DefaultDateRange_EndDate", "end date"), _last_day(first))],
        "boxes": [name_of(box, "export options") for box in _UNTICKED],
        "row_dates": (first, _last_day(first), _row_names(rows)),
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


def _difference(fields: dict[str, list[str]], expected: dict) -> str | None:
    """The first field of the request that is not as asked, or None if all of them are."""
    for what, name, values in expected["values"]:
        got = set(fields.get(name, []))
        if not got <= values or (not got and "" not in values):
            return what
    for what, name, day in expected["dates"]:
        got = fields.get(name, [])
        if not got or any(_us_date(text) != day for text in got):
            return what
    # every date a report row sends, wherever it came from
    first, last, names = expected["row_dates"]
    for name, sent in fields.items():
        match = re.search(_ROW_DATE, name)
        if match and any(_other_day(text, last if match[3] == "End" else first) for text in sent):
            return f"{names.get(match[1] or match[2], 'report')} dates"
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
            field = _difference(fields, expected)
        except Exception as e:  # noqa: BLE001  (what cannot be read is not let through)
            _say(where(e))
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

    try:
        page.route(_is_run_address, guard)
        page.on("response", on_response)
        page.on("requestfailed", on_failure)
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
    except (PlaywrightError, ValueError, KeyError, TypeError) as e:
        if refused:
            raise _wrong(refused[0]) from None
        _say(where(e))
        return None
    finally:
        # tidying up a page that is gone must not raise over what happened
        for tidy, *args in ((page.remove_listener, "response", on_response),
                            (page.remove_listener, "requestfailed", on_failure),
                            (page.unroute, _is_run_address, guard)):
            with contextlib.suppress(Exception):
                tidy(*args)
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
    return next((kind for kind in kinds if kind in KINDS), None)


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


@_only_download_errors("download", "Could not download the reports from ResMan")
def download_batch(page, address: str, out_dir: Path) -> dict[str, Path]:
    """Download the batch's ZIP with the signed-in session and keep its reports as <kind>.xlsx.

    Returns kind -> path. A report that is not in the ZIP is left out; checks.py names it.
    """
    failed = DownloadError("download", "Could not download the reports from ResMan")
    if not _is_download_address(address):
        raise failed
    out_dir = Path(out_dir)
    for kind in KINDS:  # what an earlier download left must not be taken for this one
        (out_dir / f"{kind}.xlsx").unlink(missing_ok=True)
    _say("Downloading the reports")
    reports = None
    for attempt in (1, 2):
        try:
            response = page.context.request.get(address, timeout=_ms(DOWNLOAD_TIMEOUT))
            if response.status == 401 or _same_host(response.url, AUTH_URL):
                raise DownloadError("download", SIGNED_OUT)
            if response.ok:
                reports = _reports_in(response.body())
                break
            _say("ResMan answered the download with an error")
        # the last three: a damaged or protected file inside the ZIP
        except (PlaywrightError, zipfile.BadZipFile, zlib.error, RuntimeError, NotImplementedError) as e:
            _say(where(e))
        if attempt == 1:
            _say("The download did not work, trying once more")
    if reports is None:
        raise failed
    out_dir.mkdir(parents=True, exist_ok=True)
    files = {}
    for kind, content in reports.items():
        files[kind] = out_dir / f"{kind}.xlsx"
        files[kind].write_bytes(content)
    return files
