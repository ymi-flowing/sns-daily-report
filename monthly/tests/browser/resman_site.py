"""A small local imitation of the ResMan pages the downloader uses. Everything here is made up.

The app answers on 127.0.0.1 and the sign-in page on localhost (one server, two host names), so the
downloader meets two hosts as it does with ResMan.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from monthly.properties import load_properties

USER, PASSWORD = "made-up-user", "made-up-password"
SESSION = "session=made-up"
BATCH_ID = "batch-2"
OLD_LINK = "/Documents/DownloadFolder?objectID=old&path=%2Fold%20batch"
NEW_LINK = "/Documents/DownloadFolder?objectID=p1&path=%2FMade%20Up%20Reports%20%283%29"
PROPERTIES = [p.picker_label for p in load_properties().values()]
REPORT_ROWS = ["Budget Variance", "Cash Flow Statement", "Trailing Profit and Loss", "Delinquency", "General Ledger By Property"]
TWO_PERIODS = ["Cash Flow Statement", "Trailing Profit and Loss", "General Ledger By Property"]
RANGES = ["Cash Flow Statement", "General Ledger By Property"]  # their type is "Period Range", the others' "Period"
# as recorded on the real form: what each report calls itself, the items of its type list (value, text)
REPORT_CODES = {"Budget Variance": "AT_BudgetVariance", "Cash Flow Statement": "AT_CashFlowStatement",
                "Trailing Profit and Loss": "TrailingProfitAndLoss", "Delinquency": "Delinquency",
                "General Ledger By Property": "GeneralLedgerByProperty"}
_EMPTY, _DATE, _PERIOD = ["", ""], ["PDRDateRange", "Date"], ["PDRPeriod", "Period"]
_RANGE = [_EMPTY, _DATE, _PERIOD, ["PeriodRange", "Period Range"]]
TYPE_ITEMS = {"Budget Variance": [_EMPTY, _DATE, ["Period", "Period"], _EMPTY], "Cash Flow Statement": _RANGE,
              "Trailing Profit and Loss": [_EMPTY, ["MultiIndividualPeriods", "Period"], _EMPTY],
              "Delinquency": [_EMPTY, _DATE, _PERIOD, _EMPTY], "General Ledger By Property": _RANGE}
TYPE_TWINS = ["Budget Variance", "Trailing Profit and Loss"]  # a hidden input repeats the type's id and name
_RANGE_DATES = ["StartDate", "EndDate", "StartDate2", "EndDate2"]
ROW_DATES = {"Cash Flow Statement": _RANGE_DATES, "General Ledger By Property": _RANGE_DATES,
             "Delinquency": ["StartDateInput", "StartDate", "EndDateInput", "EndDate"]}
SIGN_IN = ('<form method="post" action="/Account/Login">{note}<input name="Username"><input name="Password" type="password">'
           '<button type="submit">Sign in</button></form>')

APP = r"""<!doctype html><title>ResMan imitation</title>
<style>ul.ui-autocomplete{position:absolute;max-height:200px;overflow:auto;background:#fff;border:1px solid #999;margin:0;padding:0}</style>
<div id="main"></div><div class="qtip advisor-tooltip" id="balloon"></div>
<script>
const C = __CONFIG__;
const main = document.getElementById('main'), balloon = document.getElementById('balloon');
const esc = s => s.replace(/&/g, '&amp;').replace(/</g, '&lt;');
const periods = [];
for (let i = 0; i < 150; i++) {
  const d = new Date(2030, 11 - i, 1);
  periods.push(d.toLocaleString('en-US', {month: 'long'}) + ' ' + d.getFullYear());
}
const pad = n => String(n).padStart(2, '0');
function balloonText(html) { balloon.innerHTML = html; }
balloonText('Your reports are finished! <a class="hide-advisor" href="' + C.oldLink + '">Click here</a> to download them.');

function combo(holder, id, items, chosen, onPick, name) {
  const select = document.createElement('select');
  select.id = id;
  select.name = name || id;
  select.style.display = 'none';
  for (const [value, text] of items) select.add(new Option(text, value, false, text === chosen));
  const input = document.createElement('input');
  input.id = input.name = id + 'Input';
  input.value = chosen;
  const button = document.createElement('button');
  button.type = 'button';
  button.id = id + 'InputButton';
  button.textContent = 'v';
  const list = document.createElement('ul');
  list.className = 'ui-autocomplete';
  list.style.display = 'none';
  for (const [value, text] of items) {
    const li = document.createElement('li'), a = document.createElement('a');
    a.href = 'javascript:void 0';
    a.textContent = text;
    a.onclick = () => {
      list.style.display = 'none';
      if (C.frozen.includes(id)) return;
      const changed = input.value !== text;
      select.selectedIndex = [...select.options].findIndex(o => o.text === text);
      input.value = text;
      if (onPick) onPick(text, changed);
    };
    li.append(a);
    list.append(li);
  }
  button.onclick = () => {
    const open = list.style.display === 'none';
    document.querySelectorAll('ul.ui-autocomplete').forEach(u => u.style.display = 'none');
    if (!open) return;
    const box = input.getBoundingClientRect();
    list.style.display = 'block';
    list.style.left = box.left + 'px';
    list.style.top = (box.bottom + scrollY) + 'px';
  };
  holder.append(select, input, button);
  document.body.append(list);
}
function setCombo(id, text) {
  const select = document.getElementById(id);
  if (!select || C.frozen.includes(id)) return;
  select.selectedIndex = [...select.options].findIndex(o => o.text === text);
  document.getElementById(id + 'Input').value = text;
}

const later = (ms, run) => ms ? setTimeout(run, ms) : run();
const ticked = id => document.getElementById(id).checked;

// What choosing the main period does: copy it to every report and set both dates.
function copyPeriod(text, changed) {
  if (C.copyOnlyOnChange && changed === false) return;
  if (ticked('AccountingPeriodUseForAll'))
    later(C.copyDelay, () => C.rows.forEach((_, i) => ['AccountingPeriodID', 'AccountingPeriodTwoID'].forEach(f => setCombo(paramId(i, f), text))));
  if (ticked('DateRangeUseForAll'))
    later(C.dateDelay, () => {
      const first = new Date('1 ' + text), y = first.getFullYear(), m = first.getMonth() + 1;
      const start = pad(m) + '/01/' + y, end = pad(m) + '/' + new Date(y, m, 0).getDate() + '/' + y;
      if (!C.frozen.includes('StartDate')) document.getElementById('DefaultDateRange_StartDate').value = start;
      if (!C.frozen.includes('EndDate')) document.getElementById('DefaultDateRange_EndDate').value = end;
      for (const box of document.querySelectorAll('input.row-date'))
        if (!C.frozen.includes(box.id)) box.value = box.id.includes('__Start') ? start : end;
    });
}

// Choosing another property fetches its periods; the answer refills the lists and resets to the current month.
function applyPeriods(items) {
  for (const select of document.querySelectorAll('select[id$="AccountingPeriodID"], select[id$="AccountingPeriodTwoID"]')) {
    const was = select.selectedIndex < 0 ? '' : select.options[select.selectedIndex].text;
    select.length = 0;
    for (const [value, text] of items) select.add(new Option(text, value));
    select.selectedIndex = [...select.options].findIndex(o => o.text === was);
  }
  setCombo('AccountingPeriodID', C.currentMonth);
  copyPeriod(C.currentMonth);
}
async function loadPeriods(property) {
  const answer = await fetch('/Reports/GetDisplayablePropertyAccountingPeriods?pogID=' + property);
  if (!answer.ok) return;
  const items = await answer.json();
  if (C.holdPeriods) window.applyHeldPeriods = () => applyPeriods(items);
  else applyPeriods(items);
}

function reportsPage() {
  main.innerHTML = '<p>Report Batch <span id="batch"></span></p><button type="button" id="RunButton">Run</button>';
  combo(document.getElementById('batch'), 'ReportBatchID', C.batches, C.batches[0][1]);
  document.getElementById('RunButton').onclick = () => {
    location.hash = '#/Reports/RunReportBatch?id=' + (C.opensOtherBatch || document.getElementById('ReportBatchID').value);
  };
}

const paramId = (i, field) => 'ReportBatchParameters_ReportBatchCustomParameters_' + i + '__' + field;

function formPage() {
  // ASP.NET: a hidden "false" without an id follows these checkboxes, so a ticked one sends "true" and "false"
  const box = (id, label, on) => '<label><input type="checkbox" id="' + id + '" name="' + id + '" value="true"' + (on ? ' checked' : '') + '> ' + label + '</label>';
  const tick = (id, label, on) => box(id, label, on) + '<input type="hidden" name="' + id + '" value="false">';
  const hidden = (name, value) => '<input type="hidden" name="' + name + '" value="' + value + '">';
  const property = C.properties.indexOf(C.remembered.property);
  main.innerHTML = '<form id="ReportBatchForm" method="post" action="/AsyncReports/RunReportBatch" onsubmit="return false">'
    + '<div>Report Batch <span id="batch" class="combobox-nowrap"></span></div>' + hidden('ReportBatchName', 'Monthly Reports')
    + '<div>Property <span id="property" class="combobox-nowrap"></span></div>' + hidden('PropertyID', 'p' + property)  // stays behind
    + '<div>Accounting period <span id="period" class="combobox-nowrap"></span></div>'
    + box('AccountingPeriodUseForAll', 'Use for all', C.useForAll) + box('DateRangeUseForAll', 'Use for all', C.useForAll)
    + '<div>From <input id="FromObjectInput" name="FromObjectInput" value="Someone"> Send to <input id="SendToAddresses_0"></div>'
    + hidden('FromEmailAddress', 'someone') + hidden('FromEmailName', 'Someone')
    + '<input id="DefaultDateRange_StartDate" name="DefaultDateRange.StartDate" value="' + C.remembered.start + '">'
    + '<input id="DefaultDateRange_EndDate" name="DefaultDateRange.EndDate" value="' + C.remembered.end + '">'
    + '<table><tbody id="rows"></tbody></table>'
    + tick('ExportOnSeparateExcelTabs', 'Output to excel spreadsheet(s)', C.boxesTicked)
    + tick('AddTimeStampToReportFileName', 'Add time stamp', C.boxesTicked)
    + tick('ExcelExportWithTransactionDetail', 'With transaction detail', C.boxesTicked)
    + tick('OnlySuccess', 'Send On Success', false)
    + '<span style="display:none"><input type="radio" name="IsEachPropertyOnSeparateTab" value="true">'
    + '<input type="radio" name="IsEachPropertyOnSeparateTab" value="false" checked></span>'
    + '<button type="button" id="Save">OK</button></form>';
  const opened = new URLSearchParams(location.hash.split('?')[1]).get('id');
  combo(document.getElementById('batch'), 'ReportBatchID', C.batches, C.batches.find(b => b[0] === opened)[1]);
  combo(document.getElementById('property'), 'PropertyOrGroupID', C.properties.map((p, i) => ['p' + i, p]), C.remembered.property,
    (text, changed) => {
      if (changed) later(C.periodRequestDelay, () => loadPeriods(document.getElementById('PropertyOrGroupID').value));
    });
  const items = periods.map((p, i) => ['p' + property + 'm' + i, p]);
  combo(document.getElementById('period'), 'AccountingPeriodID', items, C.remembered.month, copyPeriod);
  const untick = () => {
    if (C.ownPeriodUnticks) ['AccountingPeriodUseForAll', 'DateRangeUseForAll'].forEach(id => document.getElementById(id).checked = false);
  };
  C.rows.forEach((name, i) => {
    const row = document.createElement('tr');
    row.className = 'rb-report';
    const name_ = f => 'ReportBatchParameters.ReportBatchCustomParameters[' + i + '].' + f;
    row.innerHTML = '<td class="rbr-name-col">' + esc(name)
      + '<input type="hidden" id="' + paramId(i, 'ReportName') + '" name="' + name_('ReportName') + '" value="' + C.codes[name] + '">'
      + '<input type="hidden" id="' + paramId(i, 'ReportBatchReportID') + '" name="' + name_('ReportBatchReportID') + '" value="made-up-' + i + '">'
      + '</td><td class="rbr-type-col"><span class="combobox-nowrap"></span></td><td class="rbr-period-col"></td>';
    document.getElementById('rows').append(row);
    const [, typeCell, periodCell] = row.cells;
    const type = C.types[name] || (C.ranges.includes(name) ? 'Period Range' : 'Period');
    combo(typeCell.firstChild, paramId(i, 'Type'), C.typeItems[name], type, null, name_('Type'));
    if (C.typeTwins.includes(name)) {
      const twin = document.createElement('input');
      twin.type = 'hidden';
      twin.className = 'type-twin';
      twin.id = paramId(i, 'Type');
      twin.name = name_('Type');
      twin.value = typeCell.querySelector('select').value;
      typeCell.append(twin);
    }
    const shown = C.twoPeriods.includes(name), unseen = C.unseenTwo.includes(name);
    const period = (field, column, label, hide) => {
      const holder = document.createElement('div');
      holder.className = column;
      holder.append(label);
      periodCell.append(holder);
      combo(holder, paramId(i, field), items, C.remembered.month, untick, name_(field));
      if (hide) holder.style.display = 'none';
    };
    const labelled = name === 'Trailing Profit and Loss';
    period('AccountingPeriodID', 'rbr-ap1-col', labelled ? 'Period one' : '', false);
    if (shown || unseen) period('AccountingPeriodTwoID', 'rbr-ap2-col', labelled ? 'Period two' : '', !shown || unseen);
    const dates = document.createElement('div');
    dates.style.display = C.shownRowDates.includes(name) ? '' : 'none';
    for (const field of C.rowDates[name] || []) {
      const input = document.createElement('input');
      input.className = 'row-date';
      input.id = paramId(i, field);
      input.name = field.endsWith('Input') ? input.id : name_(field);
      input.value = field.startsWith('Start') ? C.remembered.start : C.remembered.end;
      dates.append(input);
    }
    periodCell.append(dates);
  });
  // what the real page sends: $(form).serialize(), every named field, seen or not
  document.getElementById('Save').onclick = async () => {
    balloonText('Your reports are being generated! I will let you know when they are finished.');
    const fields = new URLSearchParams(new FormData(document.getElementById('ReportBatchForm')));
    const answer = await fetch('/AsyncReports/RunReportBatch', {method: 'POST', body: fields}).catch(() => ({ok: false}));  // stopped in the browser
    if (answer.ok) balloonText((await answer.json()).message);
  };
}

function draw() {
  document.querySelectorAll('ul.ui-autocomplete').forEach(u => u.remove());
  if (location.hash.startsWith('#/Reports/RunReportBatch')) formPage(); else reportsPage();
}
onhashchange = draw;
draw();
</script>"""


def _periods(property_id="p0"):
    """The 150 months of the period lists, newest first. Their ids are the property's own."""
    return [[f"{property_id}m{i}", f"{date(2030 - i // 12, 12 - i % 12, 1):%B %Y}"] for i in range(150)]


def link_message(href: str) -> str:
    return f'Your reports are finished! <a class="hide-advisor" target="_blank" href="{href}">Click here to download them.</a>'


def _sent(config, fields) -> dict:
    """The posted form in words, so that tests can say what was asked."""
    one = lambda name: fields[name][0]
    property_id = one("PropertyOrGroupID")
    text = dict(_periods(property_id))
    param = "ReportBatchParameters.ReportBatchCustomParameters[{}].{}".format
    month = lambda value: text.get(value, f"not a period of this property: {value}")
    return {"batch": one("ReportBatchID"), "property": config["properties"][int(property_id[1:])],
            "period": month(one("AccountingPeriodID")),
            "start": one("DefaultDateRange.StartDate"), "end": one("DefaultDateRange.EndDate"),
            "reports": {name: [month(one(param(i, field))) for field in ("AccountingPeriodID", "AccountingPeriodTwoID")
                               if param(i, field) in fields]
                        for i, name in enumerate(config["rows"])},
            "boxes": ["true" in fields[box] for box in
                      ("ExportOnSeparateExcelTabs", "AddTimeStampToReportFileName", "ExcelExportWithTransactionDetail")]}


class Site:
    """The server and what it was told. Change `config` and `answers` before the downloader opens a page."""

    def __init__(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.server.daemon_threads = True
        self.server.site = self
        self.app = f"http://127.0.0.1:{self.server.server_port}"
        self.auth = f"http://localhost:{self.server.server_port}"
        self.reset()
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def reset(self):
        self.config = {
            "batches": [["batch-1", "Weekly Reports"], [BATCH_ID, "Monthly Reports"], ["batch-3", "Monthly Reports Old"]],
            # a group with a name close to a property's comes first
            "properties": ["Jacksonville", "49th St Apartments Group", *PROPERTIES],
            "rows": list(REPORT_ROWS),
            "remembered": {"property": "The Village at Eastpointe Apartments", "month": "June 2025",
                           "start": "06/01/2025", "end": "06/30/2025"},
            "useForAll": False, "boxesTicked": True, "frozen": [], "opensOtherBatch": None, "oldLink": OLD_LINK,
            "currentMonth": "December 2029", "holdPeriods": False,
            "twoPeriods": list(TWO_PERIODS), "unseenTwo": [], "ranges": RANGES, "types": {}, "shownRowDates": [],
            "codes": REPORT_CODES, "typeItems": TYPE_ITEMS, "typeTwins": TYPE_TWINS, "rowDates": ROW_DATES,
            # how late the page does things (milliseconds), and two of its habits
            "periodRequestDelay": 0, "copyDelay": 0, "dateDelay": 0, "copyOnlyOnChange": False, "ownPeriodUnticks": False,
        }
        self.sign_in = "ok"             # or "code": a code is asked for
        self.sign_in_posts = []
        self.runs = []                  # what each press of OK sent
        self.posted = []                # the same, field by field as it arrived
        self.period_requests = []
        self.periods_answered = 0
        self.answered_at_run = []       # how many period answers had gone out when each run arrived
        self.periods_delay = 0.1
        self.periods_status = 200
        self.answers = [("link", NEW_LINK)]   # ("link", href) | ("text", message) | ("error",) | ("hang",); the last repeats
        self.downloads = []             # the address of each download request
        self.files = [b""]              # what a download gets, in order; the last repeats; None is a server error
        self.delay = 0.2

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status=200, body=b"", kind="text/html; charset=utf-8", headers=()):
        self.send_response(status)
        for name, value in (("Content-Type", kind), ("Content-Length", str(len(body))), *headers):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, to, headers=()):
        self._send(302, headers=(("Location", to), *headers))

    def _signed_in(self):
        return SESSION in self.headers.get("Cookie", "")

    def do_GET(self):
        site, url = self.server.site, urlsplit(self.path)
        if url.path == "/Account/Login":
            return self._send(body=SIGN_IN.format(note="").encode())
        if url.path == "/signed-in":
            return self._redirect("/#/Dashboard", headers=(("Set-Cookie", f"{SESSION}; Path=/"),))
        if url.path == "/Reports/GetDisplayablePropertyAccountingPeriods" and self._signed_in():
            site.period_requests.append(url.query)
            time.sleep(site.periods_delay)
            site.periods_answered += 1
            try:
                items = _periods(parse_qs(url.query)["pogID"][0])
                return self._send(site.periods_status, body=json.dumps(items).encode(), kind="application/json")
            except OSError:  # the page was left meanwhile
                return None
        if url.path == "/Documents/DownloadFolder":
            site.downloads.append(self.path)
            if not self._signed_in():
                return self._redirect(f"{site.auth}/Account/Login")
            body = site.files.pop(0) if len(site.files) > 1 else site.files[0]
            if body is None:
                return self._send(500)
            return self._send(body=body, kind="application/zip")
        if url.path == "/":
            if not self._signed_in():
                return self._redirect(f"{site.auth}/Account/Login")
            return self._send(body=APP.replace("__CONFIG__", json.dumps(site.config)).encode())
        return self._send(404)

    def do_POST(self):
        site, url = self.server.site, urlsplit(self.path)
        body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
        if url.path == "/Account/Login":
            fields = {k: v[0] for k, v in parse_qs(body).items()}
            site.sign_in_posts.append(fields)
            if fields != {"Username": USER, "Password": PASSWORD}:
                return self._send(body=SIGN_IN.format(note="<p>Wrong user name or password.</p>").encode())
            if site.sign_in == "code":
                return self._send(body=b'<p>Enter the code we sent you.</p><form><input name="Code"></form>')
            return self._redirect(f"{site.app}/signed-in")
        if url.path == "/AsyncReports/RunReportBatch" and self._signed_in():
            site.answered_at_run.append(site.periods_answered)
            site.posted.append(parse_qs(body, keep_blank_values=True))
            site.runs.append(_sent(site.config, site.posted[-1]))
            answer = site.answers.pop(0) if len(site.answers) > 1 else site.answers[0]
            time.sleep(0.6 if answer[0] == "hang" else site.delay)
            if answer[0] == "error":
                return self._send(500)
            message = link_message(answer[1]) if answer[0] == "link" else answer[1] if answer[0] == "text" else "late"
            try:
                return self._send(body=json.dumps({"message": message}).encode(), kind="application/json")
            except OSError:  # the page gave up waiting
                return None
        return self._send(404)
