"""
Vercel Serverless Function - the report runs of the Monthly page.

Endpoint: /api/monthly_runs
  GET ?month=YYYY-MM  -> the nine properties and where each stands that month (default: last month)
  GET ?id=<run id>    -> how far one run is
  POST {code, month}  -> starts a run, or answers with the one going for the same report;
                         409 while another report is being made (one at a time)

Env:
  GITHUB_TOKEN  -- starts and reads the runs, and reads the data branch
  and those of /api/monthly_session
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from monthly import runs, web


class handler(web.MonthlyHandler):
    def get(self, query):
        gh = runs.github()
        if "id" in query:
            return 200, runs.progress(gh, query["id"]), {}
        return 200, runs.month_page(gh, query.get("month")), {}

    def post(self, body):
        return 200, runs.start_run(runs.github(), body.get("code"), body.get("month")), {}
