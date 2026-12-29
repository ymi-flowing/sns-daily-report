"""
Vercel Serverless Function - the resident list of the Delinquency page.

Endpoint: /api/delinquency
  GET  -> {"asOf": ISO time | null, "residents": [...]}, or 401 without the cookie of /api/monthly_session

Env:
  DELINQUENCY_SHEET_URL     -- the /exec address of the script in the sheet (apps_script/delinquency_sheet.gs),
                               or the address of the sheet itself, which needs no secret
  DELINQUENCY_SHEET_SECRET  -- the secret its setup() shows
  and those of /api/monthly_session
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import delinquency_data
from monthly import web


class handler(web.MonthlyHandler):
    def get(self, query):
        return 200, delinquency_data.page_data(delinquency_data.read_sheet()), {}
