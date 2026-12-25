"""
Vercel Serverless Function - the notes of a report.

Endpoint: /api/monthly_notes
  POST {code, month, key, text, was, rev} -> {rev, changed}; 409 {error, text} if someone else
  changed that note. An empty text removes it.

Env:
  GITHUB_TOKEN  -- reads and writes the data branch
  and those of /api/monthly_session
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from monthly import reports, runs, web
from monthly.github_store import DataStore


class handler(web.MonthlyHandler):
    def post(self, body):
        return 200, reports.save_note(DataStore(runs.github()), body), {}
