"""Files on the data branch and calls to GitHub's REST API. Standard library only.

A GitHub object makes the calls, and can be used from several threads: it keeps nothing between
them. A DataStore reads and writes the files of one branch through it; make one per request. Every failure of GitHub or of a stored file is a StorageError; its status is
GitHub's answer, or None. What a caller's own change() raises is passed on.
"""
from __future__ import annotations

import base64
import functools
import http.client
import json
import os
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

REPO = "ymi-flowing/sns-daily-report"
API = "https://api.github.com"
TIMEOUT, RAW_TIMEOUT = 15, 60  # seconds
TRIES = 5
UPLOADS = 4  # files sent side by side
UNREACHABLE = "Could not reach storage"
NO_BRANCH = "The data branch does not exist yet"
AUTHOR = {"name": "Monthly Reports", "email": "actions@github.com"}
BRANCH_FILES = {
    "README.md": b"# Monthly Reports data\n\nWritten by the Monthly Reports app. Do not edit by hand.\n",
    "vercel.json": b'{"git": {"deploymentEnabled": false}}\n',
}


class StorageError(Exception):
    def __init__(self, message: str = UNREACHABLE, status: int | None = None):
        super().__init__(message)
        self.status = status


def json_file(read, path: str, default):
    """The JSON in the file read(path) gives, or default if it gives None."""
    data = read(path)
    if data is None:
        return default
    try:
        return json.loads(data)
    except ValueError:  # "from None": the cause quotes the file
        raise StorageError() from None


def _field(answer, *keys: str, kind: type):
    """answer[key][...], or StorageError if GitHub's answer is not shaped like that."""
    try:
        for key in keys:
            answer = answer[key]
    except (KeyError, TypeError):
        raise StorageError() from None
    if not isinstance(answer, kind):
        raise StorageError() from None
    return answer


class _Redirects(urllib.request.HTTPRedirectHandler):
    """Follow redirects, and keep the token from any other host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlsplit(newurl)[:2] != urllib.parse.urlsplit(req.full_url)[:2]:
            new.remove_header("Authorization")
        return new


class GitHub:
    def __init__(self, token: str, api: str | None = None):
        self.api = (api or os.environ.get("GITHUB_API_URL") or API).rstrip("/")
        self._token = token
        self._opener = urllib.request.build_opener(_Redirects)

    def request(self, method: str, path: str, body: dict | None = None, raw: bool = False):
        """The parsed answer (None if it is empty), or its bytes with raw=True."""
        headers = {
            "Authorization": f"Bearer {self._token}",
            # only file contents have a raw form; other downloads want the usual type
            "Accept": "application/vnd.github.raw+json" if raw and "/contents/" in path else "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "Monthly-Reports",
        }
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            req = urllib.request.Request(self.api + path, data=data, headers=headers, method=method)
            with self._opener.open(req, timeout=RAW_TIMEOUT if raw else TIMEOUT) as answer:
                content = answer.read()
            if raw:
                return content
            return json.loads(content) if content else None
        # "from None": the causes name the address, and it must not reach a log
        except urllib.error.HTTPError as e:
            e.close()
            raise StorageError(status=e.code) from None
        except (OSError, http.client.HTTPException, ValueError):
            raise StorageError() from None


class DataStore:
    """The files of a branch, all read at the same commit until commit() or refresh()."""

    def __init__(self, gh: GitHub, branch: str = "monthly-data"):
        self.gh = gh
        self.branch = branch
        self._at: str | None = None
        # by the ids of commits and blobs, so none of this can go out of date
        self._trees: dict[str, str] = {}  # commit -> tree
        self._listings: dict[str, tuple] = {}  # commit -> what _listing returns
        self._blobs: dict[str, bytes] = {}  # blob -> content

    def refresh(self) -> None:
        self._at = None

    def read(self, path: str) -> bytes | None:
        """The file, or None if it or the branch is missing."""
        if self._at is None:
            self._at = self._head()
        return None if self._at is None else self._read_at(self._at, path)

    def reader(self):
        """read(path) over the files of one commit. Unlike read(), it is never wrong about a file being missing.

        None only if that commit has no such file. StorageError if there is no branch. The
        function can be called from several threads.
        """
        if self._at is None:
            self._at = self._head()
        if self._at is None:
            raise StorageError(NO_BRANCH)
        self._listing(self._at)  # once, before threads share it
        return functools.partial(self._file, self._at)

    def read_json(self, path: str, default):
        return json_file(self.read, path, default)

    def ensure_branch(self) -> None:
        """Make the branch, with no history shared with the code. Run by hand at go-live."""
        if self._head() is not None:
            return
        commit = self._make_commit("Start the data branch", self._make_tree(BRANCH_FILES)[0], [])
        self._git("POST", "refs", {"ref": f"refs/heads/{self.branch}", "sha": commit})

    def commit(self, message, change) -> str:
        """Write what change(read) returns, {path: bytes, or None to delete}, as one commit.

        read(path) reads at the commit being built on. If the branch moves meanwhile, change is
        called again, so it must work from what it reads. message is text, or a function that gives it
        once change has run. Returns the commit the files are in.
        """
        self.refresh()
        for attempt in range(TRIES):
            if attempt:
                time.sleep(random.uniform(0.05, 0.2) * attempt)
            parent = self._head()
            if parent is None:
                raise StorageError(NO_BRANCH)
            read = self._commit_reader(parent)
            # GitHub refuses a tree that deletes a file it does not have
            files = {path: data for path, data in change(read).items() if data is not None or read(path) is not None}
            if not files:
                self._at = parent
                return parent
            tree, blobs = self._make_tree(files, base=self._tree_of(parent))
            new = self._make_commit(message() if callable(message) else message, tree, [parent])
            try:
                self._git("PATCH", f"refs/heads/{self.branch}", {"sha": new, "force": False})
            except StorageError as e:
                if e.status not in (409, 422):
                    raise
                continue  # the branch moved
            self._remember(parent, new, tree, files, blobs)
            self._at = new
            return new
        raise StorageError()

    def _git(self, method: str, what: str, body: dict | None = None):
        return self.gh.request(method, f"/repos/{REPO}/git/{what}", body)

    def _sha(self, method: str, what: str, body: dict | None, *keys: str) -> str:
        return _field(self._git(method, what, body), *keys, kind=str)

    def _tree_of(self, commit: str) -> str:
        if commit not in self._trees:
            self._trees[commit] = self._sha("GET", f"commits/{commit}", None, "tree", "sha")
        return self._trees[commit]

    def _remember(self, parent: str, new: str, tree: str, files: dict, blobs: dict) -> None:
        """What is known of a commit just made, so that reading it costs no calls."""
        self._trees[new] = tree
        self._blobs.update({blobs[path]: data for path, data in files.items() if data is not None})
        paths, cut_short = self._listings.get(parent, ({}, True))
        if not cut_short:
            after = {**paths, **blobs}
            self._listings[new] = {path: blob for path, blob in after.items() if blob is not None}, False

    def _commit_reader(self, commit: str):
        """read(path) for a commit being built on. Its list of files is asked for only if it is needed:
        when it is already known, or after a 404."""

        def read(path):
            if commit in self._listings:
                return self._file(commit, path)
            data = self._read_at(commit, path)
            if data is None:
                paths, cut_short = self._listing(commit)
                if cut_short or path in paths:
                    raise StorageError()
            return data

        return read

    def _file(self, commit: str, path: str) -> bytes | None:
        """The file as of that commit: None only if the commit has no such file.

        A file taken for missing would be written afresh or left out of a report, so one 404 is
        not enough to believe it: the commit's own list of files decides.
        """
        paths, cut_short = self._listing(commit)
        blob = paths.get(path)
        if blob is None and not cut_short:
            return None
        data = self._blobs.get(blob)
        if data is None:
            data = self._read_at(commit, path)
            if data is None:
                raise StorageError()
            if blob is not None:
                self._blobs[blob] = data
        return data

    def _listing(self, commit: str) -> tuple[dict, bool]:
        """({path: blob id} of the commit's files, whether GitHub cut the list short)."""
        if commit not in self._listings:
            answer = self._git("GET", f"trees/{self._tree_of(commit)}?recursive=1")
            try:
                paths = {entry["path"]: entry["sha"] for entry in answer["tree"] if entry["type"] == "blob"}
            except (KeyError, TypeError):
                raise StorageError() from None
            self._listings[commit] = paths, _field(answer, "truncated", kind=bool)
        return self._listings[commit]

    def _head(self) -> str | None:
        try:
            return self._sha("GET", f"ref/heads/{self.branch}", None, "object", "sha")
        except StorageError as e:
            if e.status == 404:
                return None
            raise

    def _read_at(self, commit: str, path: str) -> bytes | None:
        try:
            return self.gh.request("GET", f"/repos/{REPO}/contents/{urllib.parse.quote(path)}?ref={commit}", raw=True)
        except StorageError as e:
            if e.status == 404:
                return None
            raise

    def _make_tree(self, files: dict, base: str | None = None) -> tuple[str, dict]:
        """(the tree's id, {path: the id of its blob, or None for a file deleted})."""
        def upload(data):
            if data is None:
                return None
            blob = {"content": base64.b64encode(data).decode("ascii"), "encoding": "base64"}
            return self._sha("POST", "blobs", blob, "sha")

        with ThreadPoolExecutor(UPLOADS) as pool:
            shas = list(pool.map(upload, files.values()))
        entries = [{"path": path, "mode": "100644", "type": "blob", "sha": sha} for path, sha in zip(files, shas)]
        body = {"tree": entries} if base is None else {"base_tree": base, "tree": entries}
        return self._sha("POST", "trees", body, "sha"), {entry["path"]: entry["sha"] for entry in entries}

    def _make_commit(self, message: str, tree: str, parents: list[str]) -> str:
        body = {"message": message, "tree": tree, "parents": parents, "author": AUTHOR}
        return self._sha("POST", "commits", body, "sha")
