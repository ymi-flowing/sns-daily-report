"""
Vercel Serverless Function - the Setup page: the EQ file, the CapEx budgets and the typed settings.

Endpoint: /api/monthly_setup
  GET                                  -> {files, settings, workbooks}
  GET ?file=eq, ?file=capex&year=YYYY  -> the .xlsx in use, as it was uploaded
  GET ?download=eq&numbers=current|blank, ?download=capex&year=YYYY&numbers=current|blank
                                       -> the app's own Excel file, with the numbers in use or empty
  POST {kind, year, file, data}        -> {workbook, found, lost, replaces, seen}; nothing is saved
  POST the same, {confirm: true, seen} -> the same and saved: true; 409 with a new preview if something
                                          changed since
  POST {code, settings, was}           -> {settings, files}; 409 {error, settings} if someone else
                                          changed them

Env:
  GITHUB_TOKEN  -- reads and writes the data branch
  and those of /api/monthly_session
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from monthly import runs, setup_data, web
from monthly.github_store import DataStore


class handler(web.MonthlyHandler):
    def get(self, query):
        return setup_data.answer_get(DataStore(runs.github()), query, self.headers.get("Accept-Encoding", ""))

    def post(self, body):
        return 200, setup_data.save(DataStore(runs.github()), body), {}
