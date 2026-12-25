"""An imitation of the parts of GitHub's REST API the app uses, over real HTTP on localhost.

    fake = FakeGitHub()            # fake.close() when done
    gh = GitHub(fake.token, fake.url)

Files and branches: push(files, branch) commits as someone else would (and makes the branch),
head(branch), files(branch), commits[sha]. Only "main" exists at the start.

Workflow runs: a dispatch shows up in the list of runs after run_delay seconds; add_run() makes one
that is there at once. step(run, name), finish(run), fail(run, name) move it along.
attach_draft(run, files), attach_failure(run, error) and attach(run, name, files, days) give it
artifacts; expire(artifact) ends one. A run that has not started is "queued", or "pending" after
hold(run) (kept back by its concurrency group); neither has a job yet, as on GitHub. cancel(run), or a
POST to its cancel address, ends a run; one that had not started never gets a job.

Trouble: fail_next(n, status), delay (seconds before each answer), on_next(method, part, action)
runs action just before the next such call is handled, moved[path] redirects on the same host,
truncate_trees = True makes a tree listing come back empty and marked as cut short.

requests lists every call: method, path (with query), body, auth (was a token sent), port.
Every name is GitHub's documented one. All data in the tests is made up.
"""
from __future__ import annotations

import base64
import datetime
import hashlib
import io
import itertools
import json
import re
import socketserver
import threading
import time
import urllib.parse
import zipfile
from collections import namedtuple
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from monthly.github_store import REPO

WORKFLOW = "monthly-report.yml"
# the named steps of the workflow, in order; GitHub adds its own before and after
STEPS = ("Checkout repository", "Install dependencies", "Sign in", "Run reports in ResMan", "Download",
         "Check files", "Build report", "Remove the session", "Keep the draft", "Note why it stopped",
         "Keep what went wrong")
MB = 1024 * 1024
Request = namedtuple("Request", "method path body auth port")


class Refused(Exception):
    def __init__(self, status: int, message: str):
        self.status, self.message = status, message


def now(days: int = 0) -> str:
    at = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=days)
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")


def object_id(kind: str, data: bytes) -> str:
    """The id git gives an object with this content."""
    return hashlib.sha1(f"{kind} {len(data)}\0".encode() + data).hexdigest()


def _in_range(at: str, wanted: str) -> bool:
    """GitHub's date search: X, >X, >=X, <X, <=X or X..Y, with X a day or a time ending in Z."""
    day = r"\d{4}-\d\d-\d\d(?:T\d\d:\d\d:\d\dZ)?"
    found = re.fullmatch(rf"({day})\.\.({day})", wanted)
    if found:
        return found[1] <= at[:len(found[1])] and at[:len(found[2])] <= found[2]
    found = re.fullmatch(rf"(>=|<=|>|<|)({day})", wanted)
    if not found:
        raise Refused(422, "The fake cannot read this date filter")
    mine, other = at[:len(found[2])], found[2]
    return {">=": mine >= other, "<=": mine <= other, ">": mine > other, "<": mine < other, "": mine == other}[found[1]]


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self):  # HTTPServer looks up the host's name here, which can take seconds
        socketserver.TCPServer.server_bind(self)
        self.server_port = self.server_address[1]


class FakeGitHub:
    token = "made-up-token"

    def __init__(self):
        self.blobs: dict[str, bytes] = {}
        self.trees: dict[str, dict[str, str]] = {}  # id -> {path: blob id}
        self.commits: dict[str, dict] = {}
        self.refs: dict[str, str] = {}  # branch -> commit id
        self.runs: dict[int, dict] = {}
        self.artifacts: dict[int, dict] = {}
        self.requests: list[Request] = []
        self.moved: dict[str, str] = {}
        self.delay = 0.0
        self.run_delay = 0.0
        self.truncate_trees = False
        self._failures: list[int] = []
        self._hooks: list[tuple] = []
        self._ids = itertools.count(17000000001)
        self._lock = threading.RLock()
        self._api = self._serve(self._handle_api)
        self._storage = self._serve(self._handle_storage)
        self.url = f"http://127.0.0.1:{self._api.server_port}"
        self.push({"README.md": b"The code.\n"}, "main")

    def close(self) -> None:
        for server in (self._api, self._storage):
            server.shutdown()
            server.server_close()

    # ---- for tests: files ----

    def head(self, branch: str) -> str | None:
        return self.refs.get(branch)

    def files(self, branch: str) -> dict[str, bytes]:
        tree = self.commits[self.refs[branch]]["tree"]
        return {path: self.blobs[sha] for path, sha in self.trees[tree].items()}

    def push(self, files: dict, branch: str, message: str = "Someone else") -> str:
        """Commit files ({path: bytes, or None to delete}) on top of the branch."""
        with self._lock:
            parent = self.refs.get(branch)
            tree = dict(self.trees[self.commits[parent]["tree"]]) if parent else {}
            for path, data in files.items():
                if data is None:
                    tree.pop(path, None)
                else:
                    tree[path] = self._blob(data)
            author = {"name": "Someone", "email": "someone@example.com", "date": now()}
            self.refs[branch] = self._commit(message, self._tree(tree), [parent] if parent else [], author)
            return self.refs[branch]

    # ---- for tests: runs and artifacts ----

    def add_run(self, code: str, month: str, request_id: str = "by-hand", created_at: str | None = None) -> int:
        with self._lock:
            run_id = next(self._ids)
            at = created_at or now()
            self.runs[run_id] = {
                "visible_from": 0.0,
                "steps": [{"name": n, "status": "queued", "conclusion": None} for n in STEPS],
                "json": {"id": run_id, "name": "Monthly Report", "display_title": f"monthly {code} {month} {request_id}",
                         "event": "workflow_dispatch", "head_branch": "main", "head_repository": {"full_name": REPO}, "path": f".github/workflows/{WORKFLOW}",
                         "status": "queued", "conclusion": None, "created_at": at, "updated_at": at,
                         "run_started_at": at, "run_attempt": 1,
                         "html_url": f"https://github.com/{REPO}/actions/runs/{run_id}"},
            }
            return run_id

    def hold(self, run_id: int) -> None:
        """Keep a run that has not started back, as its concurrency group does."""
        self._end(run_id, "pending", None)

    def step(self, run_id: int, name: str) -> None:
        """The run is now at this step: the ones before it succeeded, the rest wait."""
        at = STEPS.index(name)
        for i, step in enumerate(self.runs[run_id]["steps"]):
            step["status"], step["conclusion"] = (("completed", "success") if i < at else
                                                  ("in_progress", None) if i == at else ("queued", None))
        self._end(run_id, "in_progress", None)

    def finish(self, run_id: int) -> None:
        for step in self.runs[run_id]["steps"]:
            failure_only = step["name"] in ("Note why it stopped", "Keep what went wrong")
            step["status"], step["conclusion"] = "completed", "skipped" if failure_only else "success"
        self._end(run_id, "completed", "success")

    def fail(self, run_id: int, name: str, conclusion: str = "failure") -> None:
        """The run stopped at this step; the steps the workflow runs anyway still succeed."""
        at = STEPS.index(name)
        anyway = ("Remove the session", "Note why it stopped", "Keep what went wrong")
        for i, step in enumerate(self.runs[run_id]["steps"]):
            result = conclusion if i == at else "success" if i < at or step["name"] in anyway else "skipped"
            step["status"], step["conclusion"] = "completed", result
        self._end(run_id, "completed", conclusion)

    def cancel(self, run_id: int) -> None:
        run = self.runs[run_id]
        if run["json"]["status"] in ("queued", "pending"):
            run["no_job"] = True
            self._end(run_id, "completed", "cancelled")
        else:
            at = next((s["name"] for s in run["steps"] if s["status"] == "in_progress"), STEPS[0])
            self.fail(run_id, at, "cancelled")

    def attach(self, run_id: int, name: str, files: dict[str, bytes], days: int = 30) -> int:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for path, data in files.items():
                archive.writestr(path, data)
        with self._lock:
            artifact_id = next(self._ids)
            self.artifacts[artifact_id] = {"run": run_id, "zip": buffer.getvalue(), "name": name,
                                           "created_at": now(), "expires_at": now(days), "expired": False}
            return artifact_id

    def attach_draft(self, run_id: int, files: dict[str, bytes]) -> int:
        _, code, month, _ = self.runs[run_id]["json"]["display_title"].split(" ", 3)
        return self.attach(run_id, f"draft-{code}-{month}-{run_id}", files, days=30)

    def attach_failure(self, run_id: int, error: dict, screenshot: bytes | None = None) -> int:
        files = {"error.json": json.dumps(error).encode("utf-8")}
        if screenshot is not None:
            files["screenshot.png"] = screenshot
        return self.attach(run_id, f"failure-{run_id}", files, days=7)

    def expire(self, artifact_id: int) -> None:
        self.artifacts[artifact_id].update(expired=True, expires_at=now(-1))

    # ---- for tests: trouble ----

    def fail_next(self, n: int = 1, status: int = 500) -> None:
        self._failures += [status] * n

    def on_next(self, method: str, part: str, action) -> None:
        self._hooks.append((method, part, action))

    # ---- git ----

    def _blob(self, data: bytes) -> str:
        sha = object_id("blob", data)
        self.blobs[sha] = data
        return sha

    def _tree(self, entries: dict[str, str]) -> str:
        sha = object_id("tree", json.dumps(entries, sort_keys=True).encode())
        self.trees[sha] = dict(entries)
        return sha

    def _commit(self, message: str, tree: str, parents: list[str], author: dict) -> str:
        commit = {"message": message, "tree": tree, "parents": parents,
                  "author": {k: v for k, v in author.items() if k != "date"}}
        sha = object_id("commit", json.dumps([commit, author.get("date")], sort_keys=True).encode())
        self.commits[sha] = commit
        return sha

    def _descends(self, sha: str, from_sha: str) -> bool:
        todo, seen = [sha], set()
        while todo:
            at = todo.pop()
            if at == from_sha:
                return True
            if at not in seen:
                seen.add(at)
                todo += self.commits[at]["parents"]
        return False

    # ---- runs ----

    def _end(self, run_id: int, status: str, conclusion: str | None) -> None:
        self.runs[run_id]["json"].update(status=status, conclusion=conclusion, updated_at=now())

    def _run(self, run_id: str) -> dict:
        run = self.runs.get(int(run_id))
        if run is None or run["visible_from"] > time.monotonic():
            raise Refused(404, "Not Found")
        return run

    def _artifact(self, artifact_id: int) -> dict:
        a = self.artifacts[artifact_id]
        return {"id": artifact_id, "name": a["name"], "size_in_bytes": len(a["zip"]), "expired": a["expired"],
                "created_at": a["created_at"], "expires_at": a["expires_at"], "workflow_run": {"id": a["run"]},
                "archive_download_url": f"{self.url}/repos/{REPO}/actions/artifacts/{artifact_id}/zip"}

    # ---- the API: each route returns (status, JSON or None) or (status, bytes, headers) ----

    def _ref(self, branch: str) -> dict:
        sha = self.refs[branch]
        return {"ref": f"refs/heads/{branch}",
                "object": {"type": "commit", "sha": sha, "url": f"{self.url}/repos/{REPO}/git/commits/{sha}"}}

    def get_ref(self, query, body, branch):
        if branch not in self.refs:
            raise Refused(404, "Not Found")
        return 200, self._ref(branch)

    def post_ref(self, query, body):
        branch = body["ref"].removeprefix("refs/heads/")
        if branch in self.refs:
            raise Refused(422, "Reference already exists")
        if body["sha"] not in self.commits:
            raise Refused(422, "Object does not exist")
        self.refs[branch] = body["sha"]
        return 201, self._ref(branch)

    def patch_ref(self, query, body, branch):
        if branch not in self.refs:
            raise Refused(422, "Reference does not exist")
        if body["sha"] not in self.commits:
            raise Refused(422, "Object does not exist")
        if not body.get("force") and not self._descends(body["sha"], self.refs[branch]):
            raise Refused(422, "Update is not a fast forward")
        self.refs[branch] = body["sha"]
        return 200, self._ref(branch)

    def get_tree(self, query, body, sha):
        if sha not in self.trees:
            raise Refused(404, "Not Found")
        if self.truncate_trees:
            return 200, {"sha": sha, "tree": [], "truncated": True}
        entries = {}
        for path, blob in self.trees[sha].items():
            parts = path.split("/")
            for i in range(1, len(parts)):
                folder = "/".join(parts[:i])
                entries[folder] = {"path": folder, "mode": "040000", "type": "tree",
                                   "sha": object_id("tree", folder.encode())}
            entries[path] = {"path": path, "mode": "100644", "type": "blob", "sha": blob,
                             "size": len(self.blobs[blob])}
        if not query.get("recursive"):
            entries = {p: e for p, e in entries.items() if "/" not in p}
        return 200, {"sha": sha, "tree": [entries[p] for p in sorted(entries)], "truncated": False}

    def get_commit(self, query, body, sha):
        if sha not in self.commits:
            raise Refused(404, "Not Found")
        c = self.commits[sha]
        return 200, {"sha": sha, "message": c["message"], "author": c["author"], "tree": {"sha": c["tree"]},
                     "parents": [{"sha": p} for p in c["parents"]]}

    def post_commit(self, query, body):
        if body["tree"] not in self.trees or any(p not in self.commits for p in body["parents"]):
            raise Refused(422, "Object does not exist")
        author = dict(body.get("author") or {"name": "Token owner", "email": "owner@example.com"}, date=now())
        sha = self._commit(body["message"], body["tree"], body["parents"], author)
        return 201, {"sha": sha, "tree": {"sha": body["tree"]}}

    def post_blob(self, query, body):
        content = body["content"]
        data = base64.b64decode(content) if body.get("encoding") == "base64" else content.encode("utf-8")
        return 201, {"sha": self._blob(data)}

    def post_tree(self, query, body):
        base = body.get("base_tree")
        if base is not None and base not in self.trees:
            raise Refused(404, "Not Found")
        tree = dict(self.trees[base]) if base else {}
        for entry in body["tree"]:
            path = entry["path"]
            if any(part in ("", ".", "..") for part in path.split("/")):
                raise Refused(422, "tree.path contains a malformed path component")
            if "content" in entry:
                tree[path] = self._blob(entry["content"].encode("utf-8"))
            elif entry["sha"] is None:
                if path not in tree:
                    raise Refused(422, "GitRPC::BadObjectState")
                del tree[path]
            elif entry["sha"] in self.blobs:
                tree[path] = entry["sha"]
            else:
                raise Refused(422, "tree.sha is not a valid object")
        for path in tree:
            parts = path.split("/")
            if any("/".join(parts[:i]) in tree for i in range(1, len(parts))):
                raise Refused(422, "A path cannot be both a file and a folder")
        return 201, {"sha": self._tree(tree)}

    def get_contents(self, query, body, path, raw):
        ref = query.get("ref", "main")
        sha = self.refs.get(ref, ref)
        if sha not in self.commits:
            raise Refused(404, "No commit found for the ref")
        tree = self.trees[self.commits[sha]["tree"]]
        path = urllib.parse.unquote(path)
        if path not in tree:  # a directory lists what is directly in it
            inside = {p[len(path) + 1:].split("/")[0] for p in tree if p.startswith(path + "/")}
            if not inside:
                raise Refused(404, "Not Found")
            return 200, [{"name": n, "path": f"{path}/{n}", "type": "file" if f"{path}/{n}" in tree else "dir",
                          "sha": tree.get(f"{path}/{n}")} for n in sorted(inside)]
        data = self.blobs[tree[path]]
        if raw:
            return 200, data, {"Content-Type": "application/vnd.github.raw+json"}
        small = len(data) <= MB
        return 200, {"type": "file", "name": path.rsplit("/", 1)[-1], "path": path, "sha": tree[path],
                     "size": len(data), "encoding": "base64" if small else "none",
                     "content": base64.encodebytes(data).decode("ascii") if small else ""}

    def post_dispatch(self, query, body, workflow):
        if workflow != WORKFLOW:
            raise Refused(404, "Not Found")
        if body.get("ref") not in self.refs:
            raise Refused(422, "No ref found")
        inputs = body.get("inputs") or {}
        if not inputs.get("code") or not inputs.get("month") or set(inputs) - {"code", "month", "request_id"}:
            raise Refused(422, "Unexpected or missing inputs")
        run_id = self.add_run(inputs["code"], inputs["month"], inputs.get("request_id", "by-hand"))
        self.runs[run_id]["visible_from"] = time.monotonic() + self.run_delay
        return 204, None

    def get_runs(self, query, body):
        """Newest first. Filters: event, status (or conclusion), branch, created; per_page (30, at most 100), page."""
        unknown = set(query) - {"event", "status", "branch", "created", "per_page", "page"}
        if unknown:
            raise Refused(422, f"The fake does not filter by {', '.join(sorted(unknown))}")
        shown = [r["json"] for r in self.runs.values() if r["visible_from"] <= time.monotonic()]
        if "event" in query:
            shown = [r for r in shown if r["event"] == query["event"]]
        if "branch" in query:
            shown = [r for r in shown if r["head_branch"] == query["branch"]]
        if "status" in query:
            shown = [r for r in shown if query["status"] in (r["status"], r["conclusion"])]
        if "created" in query:
            shown = [r for r in shown if _in_range(r["created_at"], query["created"])]
        shown.sort(key=lambda r: (r["created_at"], r["id"]), reverse=True)
        size, page = min(int(query.get("per_page", 30)), 100), int(query.get("page", 1))
        return 200, {"total_count": len(shown), "workflow_runs": shown[(page - 1) * size:page * size]}

    def get_run(self, query, body, run_id):
        return 200, self._run(run_id)["json"]

    def get_jobs(self, query, body, run_id):
        run = self._run(run_id)
        status, conclusion = run["json"]["status"], run["json"]["conclusion"]
        if status in ("queued", "pending") or run.get("no_job"):  # GitHub has not made the job
            return 200, {"total_count": 0, "jobs": []}
        started, updated = run["json"]["run_started_at"], run["json"]["updated_at"]
        own = [{"name": n, "status": "completed", "conclusion": "success"}
               for n in ("Set up job", "Initialize containers")]
        last = {"name": "Complete job", "status": "completed" if conclusion else "queued",
                "conclusion": "success" if conclusion else None}
        steps = [dict(s, number=i, started_at=None if s["status"] == "queued" else started,
                      completed_at=updated if s["status"] == "completed" else None)
                 for i, s in enumerate(own + run["steps"] + [last], 1)]
        job = {"id": int(run_id) + 1, "run_id": int(run_id), "name": "report", "status": status,
               "conclusion": conclusion, "started_at": started, "completed_at": updated if conclusion else None,
               "steps": steps}
        return 200, {"total_count": 1, "jobs": [job]}

    def post_cancel(self, query, body, run_id):
        if self._run(run_id)["json"]["status"] == "completed":
            raise Refused(409, "Cannot cancel a workflow run that is completed")
        self.cancel(int(run_id))
        return 202, {}

    def get_run_artifacts(self, query, body, run_id):
        self._run(run_id)
        found = [self._artifact(i) for i, a in self.artifacts.items() if a["run"] == int(run_id)]
        return 200, {"total_count": len(found), "artifacts": found}

    def get_artifact(self, query, body, artifact_id):
        if int(artifact_id) not in self.artifacts:
            raise Refused(404, "Not Found")
        return 200, self._artifact(int(artifact_id))

    def get_zip(self, query, body, artifact_id):
        if self.get_artifact(query, body, artifact_id)[1]["expired"]:
            raise Refused(410, "Artifact has expired")
        port = self._storage.server_port
        return 302, b"", {"Location": f"http://127.0.0.1:{port}/zip/{artifact_id}?sig=made-up"}

    ROUTES = (
        ("GET", r"/git/ref/heads/(.+)", get_ref),
        ("POST", r"/git/refs", post_ref),
        ("PATCH", r"/git/refs/heads/(.+)", patch_ref),
        ("GET", r"/git/commits/(\w+)", get_commit),
        ("GET", r"/git/trees/(\w+)", get_tree),
        ("POST", r"/git/commits", post_commit),
        ("POST", r"/git/blobs", post_blob),
        ("POST", r"/git/trees", post_tree),
        ("POST", r"/actions/workflows/([^/]+)/dispatches", post_dispatch),
        ("GET", rf"/actions/workflows/{re.escape(WORKFLOW)}/runs", get_runs),
        ("GET", r"/actions/runs", get_runs),
        ("GET", r"/actions/runs/(\d+)", get_run),
        ("GET", r"/actions/runs/(\d+)/jobs", get_jobs),
        ("POST", r"/actions/runs/(\d+)/cancel", post_cancel),
        ("POST", r"/actions/runs/(\d+)/force-cancel", post_cancel),
        ("GET", r"/actions/runs/(\d+)/artifacts", get_run_artifacts),
        ("GET", r"/actions/artifacts/(\d+)", get_artifact),
        ("GET", r"/actions/artifacts/(\d+)/zip", get_zip),
    )

    # ---- HTTP ----

    def _handle_api(self, method, path, query, body, headers):
        if headers.get("Authorization") != f"Bearer {self.token}":
            raise Refused(401, "Bad credentials")
        if path in self.moved:
            return 302, b"", {"Location": self.moved[path]}
        prefix = f"/repos/{REPO}"
        if path.startswith(prefix + "/contents/") and method == "GET":
            raw = "raw" in headers.get("Accept", "")
            return self.get_contents(query, body, path[len(prefix + "/contents/"):], raw)
        for verb, pattern, route in self.ROUTES:
            found = re.fullmatch(prefix + pattern, path)
            if verb == method and found:
                return route(self, query, body, *found.groups())
        raise Refused(404, "Not Found")

    def _handle_storage(self, method, path, query, body, headers):
        if "Authorization" in headers:
            raise Refused(400, "Only one auth mechanism allowed")
        found = re.fullmatch(r"/zip/(\d+)", path)
        if not found or query.get("sig") != "made-up":
            raise Refused(404, "Not Found")
        return 200, self.artifacts[int(found[1])]["zip"], {"Content-Type": "application/zip"}

    def _serve(self, handle) -> _Server:
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def answer(self):
                data = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                body = json.loads(data) if data else None
                url = urllib.parse.urlsplit(self.path)
                query = dict(urllib.parse.parse_qsl(url.query))
                time.sleep(fake.delay)
                with fake._lock:
                    fake.requests.append(Request(self.command, self.path, body,
                                                 "Authorization" in self.headers, self.server.server_port))
                    for hook in list(fake._hooks):
                        if hook[0] == self.command and hook[1] in url.path:
                            fake._hooks.remove(hook)
                            hook[2]()
                    try:
                        if fake._failures:
                            raise Refused(fake._failures.pop(0), "Made-up failure")
                        status, content, *extra = handle(self.command, url.path, query, body, self.headers)
                    except Refused as e:
                        error = {"message": e.message, "documentation_url": "https://docs.github.com/rest",
                                 "status": str(e.status)}
                        status, content, extra = e.status, error, []
                sent = extra[0] if extra else {}
                if not isinstance(content, bytes):
                    content = b"" if content is None else json.dumps(content).encode("utf-8")
                    sent = {"Content-Type": "application/json", **sent}
                try:
                    self.send_response(status)
                    for name, value in sent.items():
                        self.send_header(name, value)
                    self.send_header("Content-Length", str(len(content)))
                    self.end_headers()
                    self.wfile.write(content)
                except OSError:  # the caller gave up waiting
                    pass

            do_GET = do_POST = do_PATCH = do_DELETE = answer

            def log_message(self, *args):
                pass

        server = _Server(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        return server
