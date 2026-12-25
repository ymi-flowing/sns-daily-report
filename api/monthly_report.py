"""
Vercel Serverless Function - a report of the Monthly page: the page itself and its files.

Endpoint: /api/monthly_report
  GET ?run=<run id>                    -> the draft that run made, with today's notes and settings
  GET ?final=<code>/<month>/<version>  -> a final report, as it was stored
  &file=report|t12|bv|cfs|dq|gl|zip&download=1  -> a file to save (download=1 alone: the report)

Env:
  GITHUB_TOKEN  -- reads the runs and the data branch, and records CapEx by month on it
  and those of /api/monthly_session
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from monthly import reports, runs, web


class handler(web.MonthlyHandler):
    def get(self, query):
        return reports.open_report(runs.github(), query, self.headers.get("Accept-Encoding", ""))
