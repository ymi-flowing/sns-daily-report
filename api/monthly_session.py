"""
Vercel Serverless Function - sign-in of the Monthly pages (the team password).

Endpoint: /api/monthly_session
  GET               -> {"signedIn": true|false}
  POST {password}   -> {"signedIn": true} and the session cookie, or 401
  DELETE            -> {"signedIn": false} and the cookie cleared

Env:
  MONTHLY_PASSWORD     -- the team password, 12 characters or more
  MONTHLY_SIGNING_KEY  -- signs the cookie, 32 characters or more
"""
import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from monthly import web


class handler(web.MonthlyHandler):
    def open_to_all(self):
        return True

    def get(self, query):
        return 200, {"signedIn": web.valid_cookie(self.headers.get("Cookie"), time.time())}, {}

    def post(self, body):
        cookie = web.sign_in(body.get("password"), time.time())
        return 200, {"signedIn": True}, {"Set-Cookie": cookie}

    def delete(self, body):
        return 200, {"signedIn": False}, {"Set-Cookie": web.clear_cookie()}
