"""What the Delinquency page shows, read from its Google Sheet.

An n8n job fills the sheet every night. DELINQUENCY_SHEET_URL is the address of the script inside the sheet
(apps_script/delinquency_sheet.gs), which sends two of its tabs to whoever knows the secret, or the address
of the sheet itself. Neither the address nor anything about a resident may go into a log or an error message.
"""
from __future__ import annotations

import csv
import io
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

from monthly.properties import load_properties, matches_name
from monthly.web import HttpError

TIMEOUT = 25  # seconds
RESIDENTS_TAB_ID = 1145142014  # as in apps_script/delinquency_sheet.gs
# The n8n job writes its times without a zone. They are UTC-3: the totals in data.json change between
# 02:00 and 03:51 UTC, and the sheet says 12:02 AM.
SHEET_ZONE = timezone(timedelta(hours=-3))
LEFT_OUT = {"AN3 Investments", "The River Apartments", "Marbella Park"}
NOT_COUNTED = {"P", "X"}  # prospects and cancelled leases: the Daily KPIs totals do not count them either
COLUMNS = ("property", "unit", "residents", "phone", "status", "statusLabel", "leaseStartDate", "leaseEndDate",
           "moveOutDate", "netChange", "previousBalance", "total", "timesLate", "notes")


def _unreadable(why: str) -> HttpError:
    print(f"delinquency: {why}", file=sys.stderr, flush=True)
    return HttpError(503, "The resident list could not be read. Try again in a minute.")


def _setting(name: str) -> str:
    # Vercel's settings page can paste an invisible mark or a line break along with a value
    value = os.environ.get(name, "").lstrip("\ufeff").strip()
    if not value:
        print(f"delinquency: {name} is missing", file=sys.stderr, flush=True)
        raise HttpError(500, "The Delinquency page is not set up yet")
    return value


def _read_tab(url: str) -> list[list[str]]:
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT) as answer:
            if answer.headers.get_content_type() != "text/csv":  # Google's sign-in page
                raise _unreadable("the sheet did not send its rows: is it still shared by its link?")
            return list(csv.reader(io.StringIO(answer.read().decode("utf-8"), newline="")))
    except (OSError, ValueError, csv.Error) as e:
        raise _unreadable(f"no answer from the sheet ({type(e).__name__})") from None


def read_sheet() -> dict:
    """The two tabs the page needs: {name: rows}, every cell as the text the sheet shows."""
    url = _setting("DELINQUENCY_SHEET_URL")
    if "/spreadsheets/d/" in url:
        book = url.split("/edit")[0].rstrip("/")
        return {"Residents": _read_tab(f"{book}/export?format=csv&gid={RESIDENTS_TAB_ID}"),
                "Del": _read_tab(f"{book}/gviz/tq?tqx=out:csv&sheet=Del")}
    secret = _setting("DELINQUENCY_SHEET_SECRET")
    try:
        request = urllib.request.Request(url, json.dumps({"secret": secret}).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=TIMEOUT) as answer:
            given = json.loads(answer.read().decode("utf-8"))
    except (OSError, ValueError) as e:  # not reached, refused, too slow, or a web page in place of JSON
        raise _unreadable(f"no answer from the sheet's script ({type(e).__name__})") from None
    if not isinstance(given, dict) or given.get("ok") is not True:
        raise _unreadable("the sheet's script refused: is the secret the same on both sides?")
    return given.get("tabs")


def _rows(tabs, name: str, columns) -> list[dict]:
    """The rows of a tab by the names of its columns, without the empty ones."""
    rows = tabs.get(name) if isinstance(tabs, dict) else None
    if not isinstance(rows, list) or not rows or not all(isinstance(row, list) for row in rows):
        raise _unreadable(f"the tab {name} is missing or empty")
    heads = [str(head).strip() for head in rows[0]]
    if missing := [column for column in columns if column not in heads]:
        raise _unreadable(f"the tab {name} has no column {', '.join(missing)}")
    places = {column: heads.index(column) for column in columns}
    found = ({column: str(row[at]).strip() if at < len(row) else "" for column, at in places.items()} for row in rows[1:])
    return [row for row in found if any(row.values())]


def _time(text: str) -> datetime | None:
    try:
        # split() also takes the narrow space that newer programs write before AM and PM
        return datetime.strptime(" ".join(text.split()), "%m/%d/%Y, %I:%M %p").replace(tzinfo=SHEET_ZONE)
    except ValueError:
        return None


def _place(name: str) -> dict:
    """The code and the region of a property. One we do not know keeps its name, in the region Other."""
    known = next((p for p in load_properties().values() if matches_name(p, name)), None)
    return {"code": known.code, "region": known.region} if known else {"code": name, "region": "Other"}


def page_data(tabs) -> dict:
    """{"asOf": when the totals were last written, or None, "residents": the rows the page shows}."""
    residents, seen, places = [], set(), {}
    for row in _rows(tabs, "Residents", COLUMNS):
        who = (row["property"], row["unit"], row["residents"])  # the sheet has held the same row twice
        if row["property"] in LEFT_OUT or row["status"].upper() in NOT_COUNTED or who in seen:
            continue
        seen.add(who)
        place = places.get(row["property"]) or places.setdefault(row["property"], _place(row["property"]))
        residents.append({**place, **row})
    times = [_time(row["Timestamp"]) for row in _rows(tabs, "Del", ("Property", "Timestamp")) if row["Property"] not in LEFT_OUT]
    latest = max((t for t in times if t), default=None)
    return {"asOf": latest.isoformat() if latest else None, "residents": residents}
