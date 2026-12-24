"""A small local imitation of the ResMan pages the downloader uses. Everything here is made up.

The app answers on 127.0.0.1 and the sign-in page on localhost (one server, two host names), so the
downloader meets two hosts as it does with ResMan.
"""
from __future__ import annotations

import json
import threading
import time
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

function combo(holder, id, items, chosen, onPick) {
  const select = document.createElement('select');
  select.id = select.name = id;
  select.style.display = 'none';
  for (const [value, text] of items) select.add(new Option(text, value, false, text === chosen));
  const input = document.createElement('input');
  input.id = id + 'Input';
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
      select.value = value;
      input.value = text;
      if (onPick) onPick(text);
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

function reportsPage() {
  main.innerHTML = '<p>Report Batch <span id="batch"></span></p><button type="button" id="RunButton">Run</button>';
  combo(document.getElementById('batch'), 'ReportBatchID', C.batches, C.batches[0][1]);
  document.getElementById('RunButton').onclick = () => {
    location.hash = '#/Reports/RunReportBatch?id=' + (C.opensOtherBatch || document.getElementById('ReportBatchID').value);
  };
}

const paramId = (i, field) => 'ReportBatchParameters_ReportBatchCustomParameters_' + i + '__' + field;

function formPage() {
  const tick = (id, label, on) => '<label><input type="checkbox" id="' + id + '" name="' + id + '"' + (on ? ' checked' : '') + '> ' + label + '</label>';
  main.innerHTML = '<form id="ReportBatchForm" onsubmit="return false">'
    + '<div>Property <span id="property"></span></div><div>Accounting period <span id="period"></span></div>'
    + tick('AccountingPeriodUseForAll', 'Use for all', C.useForAll) + tick('DateRangeUseForAll', 'Use for all', C.useForAll)
    + '<input id="DefaultDateRange_StartDate" name="StartDate" value="' + C.remembered.start + '">'
    + '<input id="DefaultDateRange_EndDate" name="EndDate" value="' + C.remembered.end + '">'
    + '<table><tbody id="rows"></tbody></table>'
    + tick('ExportOnSeparateExcelTabs', 'Output to excel spreadsheet(s)', C.boxesTicked)
    + tick('AddTimeStampToReportFileName', 'Add time stamp', C.boxesTicked)
    + tick('ExcelExportWithTransactionDetail', 'With transaction detail', C.boxesTicked)
    + '<button type="button" id="Save">OK</button></form>';
  combo(document.getElementById('property'), 'PropertyOrGroupID', C.properties.map((p, i) => ['p' + i, p]), C.remembered.property);
  const items = periods.map((p, i) => ['m' + i, p]);
  combo(document.getElementById('period'), 'AccountingPeriodID', items, C.remembered.month, text => {
    if (document.getElementById('AccountingPeriodUseForAll').checked)
      C.rows.forEach((_, i) => ['AccountingPeriodID', 'AccountingPeriodTwoID'].forEach(f => setCombo(paramId(i, f), text)));
    if (document.getElementById('DateRangeUseForAll').checked) {
      const first = new Date('1 ' + text), y = first.getFullYear(), m = first.getMonth() + 1;
      if (!C.frozen.includes('StartDate')) document.getElementById('DefaultDateRange_StartDate').value = pad(m) + '/01/' + y;
      if (!C.frozen.includes('EndDate')) document.getElementById('DefaultDateRange_EndDate').value = pad(m) + '/' + new Date(y, m, 0).getDate() + '/' + y;
    }
  });
  C.rows.forEach((name, i) => {
    const row = document.createElement('tr');
    row.innerHTML = '<td><input type="hidden" id="' + paramId(i, 'Type') + '" value="t' + i + '">' + esc(name) + '</td><td></td><td></td>';
    document.getElementById('rows').append(row);
    combo(row.cells[1], paramId(i, 'AccountingPeriodID'), items, C.remembered.month);
    combo(row.cells[2], paramId(i, 'AccountingPeriodTwoID'), items, C.remembered.month);
    // only reports over a range show the second period
    if (!['Cash Flow Statement', 'General Ledger By Property'].includes(name)) row.cells[2].style.display = 'none';
  });
  document.getElementById('Save').onclick = async () => {
    const chosen = id => { const s = document.getElementById(id); return s.options[s.selectedIndex].text; };
    const value = id => document.getElementById(id).value;
    const ticked = id => document.getElementById(id).checked;
    const sent = {
      batch: new URLSearchParams(location.hash.split('?')[1]).get('id'),
      property: chosen('PropertyOrGroupID'), period: chosen('AccountingPeriodID'),
      start: value('DefaultDateRange_StartDate'), end: value('DefaultDateRange_EndDate'),
      reports: Object.fromEntries(C.rows.map((name, i) => [name, [chosen(paramId(i, 'AccountingPeriodID')), chosen(paramId(i, 'AccountingPeriodTwoID'))]])),
      boxes: ['ExportOnSeparateExcelTabs', 'AddTimeStampToReportFileName', 'ExcelExportWithTransactionDetail'].map(ticked),
    };
    balloonText('Your reports are being generated! I will let you know when they are finished.');
    const answer = await fetch('/AsyncReports/RunReportBatch', {method: 'POST', body: JSON.stringify(sent)});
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


def link_message(href: str) -> str:
    return f'Your reports are finished! <a class="hide-advisor" target="_blank" href="{href}">Click here to download them.</a>'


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
        }
        self.sign_in = "ok"             # or "code": a code is asked for
        self.sign_in_posts = []
        self.runs = []                  # what each press of OK sent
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
        if url.path == "/Documents/DownloadFolder":
            site.downloads.append(self.path)
            body = site.files.pop(0) if len(site.files) > 1 else site.files[0]
            if body is None or not self._signed_in():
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
            site.runs.append(json.loads(body))
            answer = site.answers.pop(0) if len(site.answers) > 1 else site.answers[0]
            time.sleep(1.0 if answer[0] == "hang" else site.delay)
            if answer[0] == "error":
                return self._send(500)
            message = link_message(answer[1]) if answer[0] == "link" else answer[1] if answer[0] == "text" else "late"
            try:
                return self._send(body=json.dumps({"message": message}).encode(), kind="application/json")
            except OSError:  # the page gave up waiting
                return None
        return self._send(404)
