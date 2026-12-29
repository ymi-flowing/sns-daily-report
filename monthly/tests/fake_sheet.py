"""An imitation of the delinquency sheet and of its script.

The script checks the secret, then redirects to the answer as Google does. The sheet itself gives a tab as CSV.
"""
from __future__ import annotations

import csv
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SECRET = "made-up-sheet-secret"
BOOK = "/spreadsheets/d/made-up-sheet"
TABS = {f"{BOOK}/export?format=csv&gid=1145142014": "Residents", f"{BOOK}/gviz/tq?tqx=out:csv&sheet=Del": "Del"}
COLUMNS = ["property", "unit", "residents", "phone", "status", "statusLabel", "leaseStartDate", "leaseEndDate",
           "moveOutDate", "netChange", "previousBalance", "total", "timesLate", "notes"]
STAMP = "12/28/2026, 12:03 AM"


def resident(**changes) -> dict:
    """A made-up row of the Residents tab, as the sheet shows it."""
    return {"property": "Arbor Place Apartments", "unit": "101", "residents": "Ann Sample", "phone": "(555) 010-0000",
            "status": "C", "statusLabel": "Current", "leaseStartDate": "01/01/26", "leaseEndDate": "12/31/26",
            "moveOutDate": "", "netChange": "$0.00", "previousBalance": "$0.00", "total": "$100.00", "timesLate": "2",
            "notes": "", **changes}


def tabs(rows, stamps=(STAMP,)) -> dict:
    """The two tabs the script sends: every cell as text, the headings first."""
    return {"Residents": [list(COLUMNS), *([row.get(c, "") for c in COLUMNS] for row in rows)],
            "Del": [["Property", "Category", "Total", "Count", "Timestamp", "ID"],
                    *(["Arbor Place Apartments", "Current", "$1.00", "1", stamp, "x"] for stamp in stamps)]}


class FakeSheet:
    """Its script answers at url, the sheet itself at book. asked counts the requests; raw, when set, is sent
    instead of the tabs, as a web page."""

    def __init__(self, given: dict):
        self.tabs, self.raw, self.asked, self._open = given, None, 0, True
        sheet = self

        class Script(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                sheet.asked += 1
                sent = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                self.send_response(302)
                self.send_header("Location", "/echo" if sent.get("secret") == SECRET else "/refused")
                self.end_headers()

            def do_GET(self):
                if self.path.startswith(BOOK):
                    sheet.asked += 1
                    return self.send_tab(TABS.get(self.path))
                answer = {"ok": True, "tabs": sheet.tabs} if self.path == "/echo" else {"ok": False, "error": "unauthorized"}
                self.send_response(200)
                self.end_headers()
                self.wfile.write(sheet.raw if sheet.raw is not None else json.dumps(answer).encode())

            def send_tab(self, name):
                rows = io.StringIO()
                csv.writer(rows).writerows(sheet.tabs.get(name, []))
                self.send_response(200 if name else 404)
                self.send_header("Content-Type", "text/csv" if sheet.raw is None else "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(sheet.raw if sheet.raw is not None else rows.getvalue().encode())

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Script)
        threading.Thread(target=self._server.serve_forever, args=(0.01,), daemon=True).start()
        self.url = f"http://127.0.0.1:{self._server.server_port}/exec"
        self.book = f"http://127.0.0.1:{self._server.server_port}{BOOK}"

    def close(self):
        if self._open:
            self._open = False
            self._server.shutdown()
            self._server.server_close()
