"""
Vercel Serverless Function - Accept a push from the external audit app and
trigger the Update Audit Links GitHub Actions workflow.

Endpoint: POST /api/update_audit_links

Body shape:
    {
      "urls": {
        "full": "https://...",
        "uzi":  "https://...",
        "lior": "https://...",
        "shay": "https://..."
      }
    }

All four slugs are required. Validation errors return 400 without dispatching.
On success, fires workflow_dispatch on .github/workflows/update-audit-links.yml
with the payload stringified as the `payload` input. The workflow writes
audit_links.json at repo root and commits. Audit.html picks it up on reload.

Env:
  GITHUB_TOKEN  -- fine-grained PAT with Actions:write + Contents:write on this repo
"""
from http.server import BaseHTTPRequestHandler
import json
import os
import urllib.request
import urllib.error
from datetime import datetime


REPO = "ymi-flowing/sns-daily-report"
WORKFLOW_FILE = "update-audit-links.yml"
REQUIRED_SLUGS = ("full", "uzi", "lior", "shay")


class handler(BaseHTTPRequestHandler):
    def _send(self, status, body):
        payload = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
        except Exception:
            return self._send(400, {"success": False, "error": "invalid JSON body"})

        urls = body.get("urls")
        if not isinstance(urls, dict):
            return self._send(400, {"success": False, "error": "body must contain an 'urls' object"})

        clean = {}
        for slug in REQUIRED_SLUGS:
            val = urls.get(slug)
            if not isinstance(val, str) or not val.strip():
                return self._send(400, {"success": False, "error": f"missing or empty url for '{slug}'"})
            val = val.strip()
            if not (val.lower().startswith("http://") or val.lower().startswith("https://")):
                return self._send(400, {"success": False, "error": f"url for '{slug}' must start with http:// or https://"})
            clean[slug] = val

        token = os.environ.get("GITHUB_TOKEN", "")
        if not token:
            return self._send(500, {"success": False, "error": "GITHUB_TOKEN not configured"})

        dispatch_url = f"https://api.github.com/repos/{REPO}/actions/workflows/{WORKFLOW_FILE}/dispatches"
        dispatch_body = json.dumps({
            "ref": "main",
            "inputs": {"payload": json.dumps({"urls": clean})},
        }).encode("utf-8")
        req = urllib.request.Request(dispatch_url, data=dispatch_body, method="POST")
        req.add_header("Authorization", f"Bearer {token}")
        req.add_header("Accept", "application/vnd.github.v3+json")
        req.add_header("User-Agent", "SNS-Audit-Links-Update")
        req.add_header("Content-Type", "application/json")
        try:
            resp = urllib.request.urlopen(req, timeout=15)
            if resp.status == 204:
                return self._send(200, {
                    "success": True,
                    "message": "Update Audit Links workflow dispatched",
                    "dispatchedAt": datetime.utcnow().isoformat() + "Z",
                })
            return self._send(resp.status, {"success": False, "error": f"Unexpected status {resp.status}"})
        except urllib.error.HTTPError as e:
            return self._send(e.code, {"success": False, "error": f"GitHub API {e.code}: {e.read().decode(errors='replace')}"})
        except Exception as e:
            return self._send(500, {"success": False, "error": str(e)})
