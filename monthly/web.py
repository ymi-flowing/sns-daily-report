"""What every function of the Monthly pages shares: the team password, its cookie and the answers.

A function is api/monthly_<name>.py with `class handler(MonthlyHandler)`, which defines get(query),
post(body) and, if it needs it, delete(body). Each returns (status, body, headers): a dict is sent
as JSON, bytes as they are with the Content-Type in headers. Raise HttpError to answer with an error.

Loading a function fails if it defines any do_* or redefines anything else of MonthlyHandler.
Define helpers as plain methods, and don't use super() or class attributes through self:
dev_server.py copies only the methods onto its own handler.
"""
from __future__ import annotations

import hashlib
import hmac
import html
import json
import os
import re
import sys
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler
from pathlib import Path

from monthly.github_store import StorageError

COOKIE = "monthly_session"
MAX_AGE = 7 * 24 * 3600  # seconds
MAX_BODY = 4_400_000  # bytes; Vercel stops at 4.5 MB
MIN_PASSWORD, MIN_KEY = 1, 32  # characters; any password will do (the user's choice), only not an empty one
WRONG_PASSWORD_WAIT = 1.5  # seconds
FLAGS = "HttpOnly; Secure; SameSite=Lax; Path=/"
ROOT = Path(__file__).resolve().parents[1]

sleep = time.sleep


class HttpError(Exception):
    """Answer with this status and sentence, plus any fields named (such as the text now stored)."""

    def __init__(self, status: int, message: str, /, **fields):
        super().__init__(message)
        self.status = status
        self.body = {**fields, "error": message}


def _secrets() -> tuple[str, str]:
    """(password, signing key), read for each request. HttpError 500 unless both are good."""
    values = []
    for name, shortest in (("MONTHLY_PASSWORD", MIN_PASSWORD), ("MONTHLY_SIGNING_KEY", MIN_KEY)):
        # Vercel's settings page can paste an invisible mark or a line break along with a value
        value = os.environ.get(name, "").lstrip("\ufeff").strip()
        if len(value) < shortest:
            short = f" or shorter than {shortest} characters" if shortest > 1 else ""
            print(f"monthly: {name} is missing{short}", file=sys.stderr, flush=True)
            raise HttpError(500, "The Monthly page is not set up yet")
        values.append(value)
    return values[0], values[1]


def _mac(key: str, text: str) -> bytes:
    return hmac.new(key.encode("utf-8", "surrogatepass"), text.encode("utf-8", "surrogatepass"), hashlib.sha256).digest()


def _token(expires: int, password: str, key: str) -> str:
    return f"{expires}.{_mac(key, f'session {expires} {password}').hex()}"


def issue_cookie(now: float) -> str:
    """The Set-Cookie value of a session that ends MAX_AGE seconds from now."""
    password, key = _secrets()
    return f"{COOKIE}={_token(int(now) + MAX_AGE, password, key)}; {FLAGS}; Max-Age={MAX_AGE}"


def clear_cookie() -> str:
    return f"{COOKIE}=; {FLAGS}; Max-Age=0"


def valid_cookie(header: str | None, now: float) -> bool:
    """Whether the Cookie header holds a session that is ours and has not ended."""
    try:
        password, key = _secrets()
    except HttpError:
        return False
    for part in (header or "").split(";"):
        name, _, token = part.strip().partition("=")
        found = re.fullmatch(r"([0-9]{1,12})\.[0-9a-f]{64}", token) if name == COOKIE else None
        if found:
            expires = int(found[1])
            if hmac.compare_digest(token, _token(expires, password, key)) and now < expires:
                return True
    return False


def sign_in(given, now: float) -> str:
    """The Set-Cookie value for the right password. A wrong one is HttpError 401, after a wait."""
    password, key = _secrets()
    # both sides are hashed first, so the comparison is alike whatever was typed
    right = hmac.compare_digest(_mac(key, given if isinstance(given, str) else ""), _mac(key, password))
    if not right:
        sleep(WRONG_PASSWORD_WAIT)
        raise HttpError(401, "That password is not right")
    return issue_cookie(now)


def takes_gzip(accept: str) -> bool:
    """Whether the Accept-Encoding header allows a gzip answer."""
    for part in accept.split(","):
        name, *params = part.split(";")
        if name.strip().lower() == "gzip":
            return not any(re.fullmatch(r"\s*q\s*=\s*0(\.0*)?\s*", p) for p in params)
    return False


def attachment(name: str) -> str:
    """The Content-Disposition value of a download with this file name, in plain and in UTF-8 form."""
    plain = re.sub(r'[^ -~]|["\\]', "_", name)
    return f"attachment; filename=\"{plain}\"; filename*=UTF-8''{urllib.parse.quote(name, safe='')}"


def _error_page(message: str) -> bytes:
    return f"""<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Monthly Reports</title>
<style>
:root{{color-scheme:light dark;--page:#f1f5f9;--card:#fafbfc;--line:#e2e8f0;--ink:#0f172a;--link:#0e7490}}
@media (prefers-color-scheme:dark){{:root{{--page:#0f172a;--card:#1e293b;--line:#334155;--ink:#f8fafc;--link:#67e8f9}}}}
body{{margin:0;padding:48px 20px;background:var(--page);color:var(--ink);font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}}
main{{max-width:420px;margin:0 auto;padding:28px;background:var(--card);border:1px solid var(--line);border-radius:16px;text-align:center}}
a{{color:var(--link);font-weight:600}}
</style>
<main>
<p>{html.escape(message)}</p>
<p><a href="/monthly.html">Back to Monthly Reports</a></p>
</main>
</html>
""".encode("utf-8", "replace")


def _log_crash(error: Exception) -> None:
    """The type and the last line of our code it passed through. Its message may quote the request."""
    where = "outside our code"
    for frame in traceback.extract_tb(error.__traceback__):
        path = Path(frame.filename)
        if path.is_relative_to(ROOT):
            where = f"{path.relative_to(ROOT).as_posix()}:{frame.lineno} in {frame.name}"
    print(f"monthly: {type(error).__name__} at {where}", file=sys.stderr, flush=True)


# what Python itself puts into a class
_CLASS_NOTES = {"__module__", "__doc__", "__qualname__", "__firstlineno__", "__static_attributes__", "__dict__",
                "__weakref__", "__annotations__", "__annotate_func__"}


def _check_function(cls: type, file: Path):
    """TypeError if a class written in api/ would change how requests are checked or answered."""
    own = {name for base in cls.__mro__ if base not in MonthlyHandler.__mro__ for name in vars(base)}
    allowed = {"get", "post", "delete"} | _CLASS_NOTES
    if file.stem == "monthly_session":
        allowed.add("open_to_all")
    shared = set(dir(MonthlyHandler)) | {"__getattr__"}
    taken = sorted(name for name in own - allowed if name in shared or name.startswith("do_"))
    if taken:
        raise TypeError(f"{file.name} must not define {', '.join(taken)}: MonthlyHandler checks and answers")


class MonthlyHandler(BaseHTTPRequestHandler):
    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        # The file holding the class statement. Only ours are checked: Vercel subclasses them again.
        file = Path(sys._getframe(1).f_code.co_filename).resolve()
        if file.is_relative_to(ROOT / "api"):
            _check_function(cls, file)

    def open_to_all(self) -> bool:
        """Only the sign-in function answers True; it then checks what it must by itself."""
        return False

    def do_GET(self):
        self._serve("get")

    def do_POST(self):
        self._serve("post")

    def do_DELETE(self):
        self._serve("delete")

    def do_OPTIONS(self):
        self._serve("options")

    def send_error(self, code, message=None, explain=None):
        if code == 501:  # a method with no do_ above, such as PUT or HEAD
            self._serve("other")
        else:
            super().send_error(code, message, explain)

    def cookie_header(self) -> str:
        return "; ".join(self.headers.get_all("Cookie", []))

    def _serve(self, method: str):
        self._started = False  # whether any of an answer has gone out
        try:
            self._send(*self._answer(method, self._read_body()))
            return
        except HttpError as e:
            status, body = e.status, e.body
        except StorageError as e:
            status, body = 503, {"error": str(e)}
        except Exception as e:
            _log_crash(e)
            status, body = 500, {"error": "Something went wrong. Try again."}
        # Outside the except blocks: a failure here must not carry the first error, and its words,
        # into a traceback. A client that has gone away is the usual one.
        for status, body in ((status, body), (500, {"error": "Something went wrong. Try again."})):
            if self._started:
                return
            try:
                self._send_error(status, body)
                return
            except Exception as e:
                _log_crash(e)

    def _answer(self, method: str, raw: bytes | None):
        if method == "options":
            # No Access-Control headers here or anywhere: another site must not get to send X-Monthly.
            return 204, b"", {}
        _secrets()
        if not self.open_to_all() and not valid_cookie(self.cookie_header(), time.time()):
            raise HttpError(401, "Please sign in")
        run = getattr(self, method, None) if method in ("get", "post", "delete") else None
        if run is None:
            raise HttpError(405, "That cannot be done here")
        if method == "get":
            query = urllib.parse.urlsplit(self.path).query
            return run(dict(urllib.parse.parse_qsl(query, keep_blank_values=True)))
        if self.headers.get("X-Monthly") != "1":
            raise HttpError(403, "This request did not come from the Monthly page")
        if raw is None:
            raise HttpError(400, "That is too large to send")
        try:
            # signing out has nothing to say, so DELETE may come without a body
            body = json.loads(raw.decode("utf-8") or ("{}" if method == "delete" else ""))
        except (ValueError, RecursionError):
            body = None
        if not isinstance(body, dict):
            raise HttpError(400, "That request could not be read")
        return run(body)

    def _read_body(self) -> bytes | None:
        """The body, or None if it is over MAX_BODY.

        It is read before anything is checked: closing a connection with a body still unread can
        lose the answer.
        """
        try:
            left = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return b""
        kept, size = [], 0
        while left > 0:
            chunk = self.rfile.read(min(left, 65536))
            if not chunk:
                break
            left -= len(chunk)
            size += len(chunk)
            if size <= MAX_BODY:
                kept.append(chunk)
        return b"".join(kept) if size <= MAX_BODY else None

    def _send(self, status: int, body: dict | bytes, headers: dict):
        if not isinstance(status, int):
            raise TypeError("a status is a number")
        fixed = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin"}
        if isinstance(body, dict):
            body = json.dumps(body).encode("utf-8")
            fixed["Content-Type"] = "application/json"
        elif not isinstance(body, bytes):
            raise TypeError("an answer is a dict or bytes")
        if status != 204:
            fixed["Content-Length"] = str(len(body))
        taken = {name.lower() for name in fixed} | {"content-length"}
        headers = {**{name: value for name, value in headers.items() if name.lower() not in taken}, **fixed}
        # everything that can be refused is, before half an answer has gone out
        for text in (*headers, *headers.values()):
            if "\r" in text or "\n" in text:
                raise ValueError("a header holds a line break")
            text.encode("latin-1")
        self._started = True
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_error(self, status: int, body: dict):
        if "text/html" in self.headers.get("Accept", ""):
            self._send(status, _error_page(body["error"]), {"Content-Type": "text/html; charset=utf-8"})
        else:
            self._send(status, body, {})
