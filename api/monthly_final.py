"""
Vercel Serverless Function - marking a report final, and the list of finals.

Endpoint: /api/monthly_final
  POST {run, by, rev, built, capexIncomplete} -> {version, code, month, finalBy, finalAt}; 409 if
          something changed since the report was opened, 410 if the draft has expired
  GET                  -> {finals: [{code, month, version, current, finalAt, finalBy, run, figures}]}

Env:
  GITHUB_TOKEN  -- reads the runs, and reads and writes the data branch
  and those of /api/monthly_session
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from monthly import finals, runs, web


class handler(web.MonthlyHandler):
    def get(self, query):
        return 200, finals.list_finals(runs.github()), {}

    def post(self, body):
        return 200, finals.mark_final(runs.github(), body), {}
