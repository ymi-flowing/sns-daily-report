import contextlib
import http.client
import io
import os
import socket
import struct
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

import dev_server
from monthly import web
from monthly.github_store import StorageError
from monthly.tests.web_base import HEADER, KEY, PASSWORD, ROOT, WebTest, cookie_at, load_function

NOT_SET_UP = {"error": "The Monthly page is not set up yet"}


class Cookie(WebTest):
    def test_is_good_for_seven_days_and_no_longer(self):
        cookie = cookie_at(1000)
        self.assertTrue(web.valid_cookie(cookie, 1000 + web.MAX_AGE - 1))
        self.assertFalse(web.valid_cookie(cookie, 1000 + web.MAX_AGE))

    def test_is_found_among_other_cookies(self):
        cookie = cookie_at(1000)
        self.assertTrue(web.valid_cookie(f'a={{"b": 1}}; monthly_session=old; {cookie}; c', 1001))

    def test_refuses_anything_else(self):
        name, token = cookie_at(1000).split("=")
        expiry, mac = token.split(".")
        other = "0" if mac[0] != "0" else "1"
        for header in (None, "", "monthly_session=", f"other={token}", f"{name}={expiry}.{other}{mac[1:]}",
                       f"{name}={int(expiry) + 1}.{mac}", f"{name}={mac}", f"{name}={expiry}.{mac}x",
                       f"{name}=²².{mac}", f"{name}={expiry}.é"):
            self.assertFalse(web.valid_cookie(header, 1001), header)

    def test_a_new_password_or_key_ends_old_sessions(self):
        cookie = cookie_at(1000)
        for name, value in (("MONTHLY_PASSWORD", PASSWORD + "2"), ("MONTHLY_SIGNING_KEY", KEY + "2")):
            with mock.patch.dict(os.environ, {name: value}):
                self.assertFalse(web.valid_cookie(cookie, 1001), name)
        self.assertTrue(web.valid_cookie(cookie, 1001))

    def test_holds_nothing_of_the_password_or_key(self):
        cookie = web.issue_cookie(1000)
        self.assertNotIn(PASSWORD, cookie)
        self.assertNotIn(KEY, cookie)


class Session(WebTest):
    def setUp(self):
        super().setUp()
        self.port = self.serve(load_function("monthly_session"))

    def sign_in(self, password=PASSWORD, headers=HEADER):
        return self.call(self.port, "POST", body={"password": password}, headers=headers)

    def signed_in(self, cookie=None):
        status, _, body = self.call(self.port, "GET", headers={"Cookie": cookie} if cookie else {})
        self.assertEqual(status, 200)
        return body["signedIn"]

    def test_the_right_password_sets_the_cookie(self):
        status, headers, body = self.sign_in()
        self.assertEqual((status, body), (200, {"signedIn": True}))
        token, *flags = headers["Set-Cookie"].split("; ")
        self.assertTrue(token.startswith("monthly_session="))
        self.assertEqual(flags, ["HttpOnly", "Secure", "SameSite=Lax", "Path=/", "Max-Age=604800"])
        self.assertEqual(self.sleeps, [])
        self.assertTrue(self.signed_in(token))

    def test_get_says_no_without_a_good_cookie_and_never_renews(self):
        self.assertFalse(self.signed_in())
        self.assertFalse(self.signed_in("monthly_session=1.2"))
        self.assertFalse(self.signed_in(cookie_at(time.time() - web.MAX_AGE - 1)))
        _, headers, _ = self.call(self.port, "GET", headers={"Cookie": cookie_at(time.time())})
        self.assertIsNone(headers["Set-Cookie"])

    def test_every_wrong_password_waits_and_gets_the_same_answer(self):
        wrong = ["", "x", PASSWORD[:-1], PASSWORD + "x", "é" * 5000, "\ud800", None, 7, [PASSWORD]]
        for password in wrong:
            status, headers, body = self.sign_in(password)
            self.assertEqual((status, body), (401, {"error": "That password is not right"}), repr(password)[:40])
            self.assertIsNone(headers["Set-Cookie"])
        self.assertEqual(self.sleeps, [1.5] * len(wrong))

    def test_the_wait_is_real(self):
        with mock.patch.object(web, "sleep", time.sleep):
            start = time.monotonic()
            status, _, _ = self.sign_in("wrong")
        self.assertEqual(status, 401)
        self.assertGreaterEqual(time.monotonic() - start, 1.5)

    def test_delete_signs_out(self):
        status, headers, body = self.call(self.port, "DELETE", headers=HEADER)
        self.assertEqual((status, body), (200, {"signedIn": False}))
        self.assertEqual(headers["Set-Cookie"],
                         "monthly_session=; HttpOnly; Secure; SameSite=Lax; Path=/; Max-Age=0")

    def test_post_and_delete_need_the_header(self):
        for method in ("POST", "DELETE"):
            for headers in ({}, {"X-Monthly": "2"}):
                status, answer, body = self.call(self.port, method, body={"password": PASSWORD}, headers=headers)
                self.assertEqual(status, 403, method)
                self.assertIsNone(answer["Set-Cookie"])
                self.assertIn("error", body)

    def test_a_missing_or_short_password_or_key_never_signs_in(self):
        cases = [("MONTHLY_PASSWORD", None), ("MONTHLY_PASSWORD", "x" * 11),
                 ("MONTHLY_SIGNING_KEY", None), ("MONTHLY_SIGNING_KEY", "k" * 31)]
        cookie = cookie_at(time.time())
        for name, value in cases:
            with mock.patch.dict(os.environ):
                if value is None:
                    del os.environ[name]
                else:
                    os.environ[name] = value
                log = io.StringIO()
                with contextlib.redirect_stderr(log):
                    for method in ("GET", "POST", "DELETE"):
                        status, headers, body = self.call(
                            self.port, method, body={"password": value or ""}, headers={**HEADER, "Cookie": cookie})
                        self.assertEqual((status, body), (500, NOT_SET_UP), (name, value, method))
                        self.assertIsNone(headers["Set-Cookie"])
                    self.assertFalse(web.valid_cookie(cookie, time.time()))
            self.assertIn(name, log.getvalue())
            if value:
                self.assertNotIn(value, log.getvalue())

    def test_the_shortest_allowed_password_and_key_work(self):
        with mock.patch.dict(os.environ, {"MONTHLY_PASSWORD": "p" * 12, "MONTHLY_SIGNING_KEY": "k" * 32}):
            self.assertEqual(self.sign_in("p" * 12)[0], 200)

    def test_works_behind_the_local_server(self):
        self.patch(mock.patch.object(dev_server.DevHandler, "rewrites", {}))
        port = self.serve(dev_server.DevHandler)
        path = "/api/monthly_session"
        status, headers, _ = self.call(port, "POST", path, {"password": PASSWORD}, HEADER)
        self.assertEqual(status, 200)
        cookie = {"Cookie": headers["Set-Cookie"].split(";")[0]}
        self.assertEqual(self.call(port, "GET", path, headers=cookie)[2], {"signedIn": True})
        self.assertEqual(self.call(port, "DELETE", path)[0], 403)
        self.assertEqual(self.call(port, "DELETE", path, headers=HEADER)[2], {"signedIn": False})
        self.assertEqual(self.call(port, "OPTIONS", path)[0], 204)


class Sample(web.MonthlyHandler):
    """A function as later tasks write them."""

    def get(self, query):
        what = query.get("what")
        if what == "storage":
            raise StorageError()
        if what == "crash":
            raise KeyError("secret-from-the-request")
        if what == "taken":
            raise web.HttpError(409, "Someone <changed> it", text="what is stored")
        if what == "bad header":
            return 200, {}, {"X-Name": "\u2603"}
        if what == "split header":
            return 200, {}, {"X-Name": query["value"]}
        if what == "status as text":
            return "200", {}, {"X-Name": "a"}
        if what == "error status as text":
            raise web.HttpError("409", "Someone changed it")
        if what == "split name":
            return 200, {}, {"X-A\r\nX-Name": "a"}
        if what == "text":
            return 200, "not bytes", {"X-Name": "a"}
        if what == "unsendable error":
            raise web.HttpError(409, "Someone changed it", text={"secret-from-the-request"})
        if what == "own headers":
            own = {"cache-control": "public", "REFERRER-POLICY": "unsafe-url", "x-content-type-options": "off",
                   "content-length": "1", "content-type": "text/plain"}
            return 200, {"ok": True}, own
        if what == "file":
            return 200, b"<p>a file", {"Content-Type": "text/html", "Content-Disposition": "attachment"}
        return 200, {"query": query}, {}

    def post(self, body):
        return 200, {"got": body}, {}

    def other(self, body):  # a helper: no method of a request may reach it
        return 200, {"helper": "ran"}, {}


class Shared(WebTest):
    def setUp(self):
        super().setUp()
        self.port = self.serve(Sample)
        self.cookie = {"Cookie": cookie_at(time.time())}
        self.both = {**self.cookie, **HEADER}

    def get(self, path, headers=None):
        return self.call(self.port, "GET", path, headers={**self.cookie, **(headers or {})})

    def assertSafeHeaders(self, headers):
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(headers["Referrer-Policy"], "same-origin")
        self.assertEqual([name for name in headers if name.lower().startswith("access-control")], [])

    def test_query_and_body_reach_the_function(self):
        status, headers, body = self.get("/?a=1&a=2&b=&c=x%20y")
        self.assertEqual((status, body), (200, {"query": {"a": "2", "b": "", "c": "x y"}}))
        self.assertSafeHeaders(headers)
        status, _, body = self.call(self.port, "POST", body={"n": "é"}, headers=self.both)
        self.assertEqual((status, body), (200, {"got": {"n": "é"}}))

    def test_bytes_go_out_as_they_are(self):
        status, headers, body = self.get("/?what=file")
        self.assertEqual((status, body), (200, b"<p>a file"))
        self.assertEqual((headers["Content-Type"], headers["Content-Disposition"]), ("text/html", "attachment"))
        self.assertSafeHeaders(headers)

    def test_checks_the_cookie_then_the_header_then_the_body(self):
        junk = b"not json"
        status, headers, body = self.call(self.port, "POST", body=junk)
        self.assertEqual((status, body), (401, {"error": "Please sign in"}))
        self.assertSafeHeaders(headers)
        self.assertEqual(self.call(self.port, "POST", body=junk, headers=self.cookie)[0], 403)
        self.assertEqual(self.call(self.port, "POST", body=junk, headers=self.both)[0], 400)

    def test_refuses_a_body_that_is_not_a_json_object_or_is_too_large(self):
        too_large = b'{"a": "' + b"x" * web.MAX_BODY + b'"}'
        for body in (None, b"", b"not json", b"[1]", b'"a"', b"null", b"\xff\xfe", b"[" * 100_000, too_large):
            status, _, answer = self.call(self.port, "POST", body=body, headers=self.both)
            self.assertEqual(status, 400, (body or b"")[:20])
            self.assertIn("error", answer)

    def test_a_method_the_function_does_not_have(self):
        self.assertEqual(self.call(self.port, "DELETE", headers=self.both)[0], 405)
        self.assertEqual(self.call(self.port, "DELETE")[0], 401)

    def test_options_allows_no_other_site(self):
        status, headers, _ = self.call(self.port, "OPTIONS")
        self.assertEqual(status, 204)
        self.assertSafeHeaders(headers)

    def test_storage_trouble_is_503(self):
        status, _, body = self.get("/?what=storage")
        self.assertEqual((status, body), (503, {"error": "Could not reach storage"}))

    def test_a_crash_logs_where_it_happened_and_nothing_from_the_request(self):
        log = io.StringIO()
        with contextlib.redirect_stderr(log):
            status, headers, body = self.get("/?what=crash&name=private-name")
        self.assertEqual((status, body), (500, {"error": "Something went wrong. Try again."}))
        self.assertSafeHeaders(headers)
        self.assertRegex(log.getvalue(), r"^monthly: KeyError at monthly/tests/test_session\.py:\d+ in get\n$")

    def test_an_answer_that_cannot_be_sent_is_a_clean_500(self):
        with contextlib.redirect_stderr(io.StringIO()):
            status, headers, body = self.get("/?what=bad+header")
        self.assertEqual((status, body), (500, {"error": "Something went wrong. Try again."}))
        self.assertIsNone(headers["X-Name"])

    def assertCleanFailure(self, path):
        log = io.StringIO()
        with contextlib.redirect_stderr(log):
            status, headers, body = self.get(path)
        self.assertEqual((status, body), (500, {"error": "Something went wrong. Try again."}), path)
        self.assertIsNone(headers["X-Name"])
        self.assertSafeHeaders(headers)
        self.assertRegex(log.getvalue(), r"\A(monthly: \w+ at [^\n]+\n)+\Z")
        self.assertNotIn("secret", log.getvalue())

    def test_what_cannot_be_sent_is_refused_before_anything_goes_out(self):
        for what in ("text", "unsendable+error", "status+as+text", "error+status+as+text", "split+name", "split+header&value=a%0d%0aX-B:+1",
                     "split+header&value=a%0a", "split+header&value=a%0d"):
            self.assertCleanFailure(f"/?what={what}")

    def test_the_fixed_headers_win_however_a_function_spells_them(self):
        status, headers, body = self.get("/?what=own+headers")
        self.assertEqual((status, body), (200, {"ok": True}))
        self.assertSafeHeaders(headers)
        for name in ("Cache-Control", "Referrer-Policy", "X-Content-Type-Options", "Content-Length", "Content-Type"):
            self.assertEqual(len(headers.get_all(name)), 1, name)

    def test_reads_every_cookie_header(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(conn.close)
        conn.putrequest("GET", "/")
        conn.putheader("Cookie", "other=1")
        conn.putheader("Cookie", self.cookie["Cookie"])
        conn.endheaders()
        self.assertEqual(conn.getresponse().status, 200)

    def test_gives_no_data_without_the_cookie(self):
        status, _, body = self.call(self.port, "GET", "/?a=1")
        self.assertEqual((status, body), (401, {"error": "Please sign in"}))

    def test_any_other_method_is_refused_in_our_own_shape(self):
        for method in ("HEAD", "PUT", "PATCH", "TRACE", "BREW"):
            for headers, expected in ((self.both, 405), (HEADER, 401)):
                status, answer, body = self.call(self.port, method, body=b"{}", headers=headers)
                self.assertEqual(status, expected, method)
                self.assertSafeHeaders(answer)
                self.assertEqual(answer["Content-Type"], "application/json")
                if method == "HEAD":
                    self.assertEqual(body, b"")
                else:
                    self.assertIn("error", body)

    def test_an_error_can_carry_more_fields(self):
        status, _, body = self.get("/?what=taken")
        self.assertEqual((status, body), (409, {"error": "Someone <changed> it", "text": "what is stored"}))

    def test_a_browser_gets_a_page(self):
        status, headers, body = self.get("/?what=taken", {"Accept": "text/html,application/xhtml+xml"})
        self.assertEqual(status, 409)
        self.assertEqual(headers["Content-Type"], "text/html; charset=utf-8")
        self.assertSafeHeaders(headers)
        page = body.decode()
        self.assertIn("Someone &lt;changed&gt; it", page)
        self.assertIn('href="/monthly.html"', page)
        self.assertNotIn("<changed>", page)
        self.assertNotIn("what is stored", page)


class Disconnect(WebTest):
    """A client that goes away must not get its request, or our error's words, into the log."""

    def log_of(self, what) -> str:
        running, gone, done = threading.Event(), threading.Event(), threading.Event()

        class Waiting(web.MonthlyHandler):
            def log_message(self, *args):
                pass

            def open_to_all(self):
                return True

            def get(self, query):
                running.set()
                gone.wait(10)
                if what == "crash":
                    raise KeyError("secret-from-the-request")
                if what == "expected":
                    raise web.HttpError(409, "secret-sentence", text="secret-text")
                return 200, b"x" * 5_000_000, {}

        class Server(ThreadingHTTPServer):
            def shutdown_request(self, request):
                super().shutdown_request(request)
                done.set()

        server = Server(("127.0.0.1", 0), Waiting)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        log = io.StringIO()
        with contextlib.redirect_stderr(log):
            client = socket.create_connection(("127.0.0.1", server.server_port), timeout=10)
            client.sendall(b"GET /?secret=1 HTTP/1.0\r\n\r\n")
            self.assertTrue(running.wait(10))  # a reset before this would lose the request
            client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("HH" if os.name == "nt" else "ii", 1, 0))
            client.close()  # resets the connection
            time.sleep(0.05)
            gone.set()
            self.assertTrue(done.wait(10))
        return log.getvalue()

    def test_logs_only_types_and_places(self):
        for what in ("crash", "expected", "large"):
            log = self.log_of(what)
            self.assertRegex(log, r"\A(monthly: \w+ at [^\n]+\n)+\Z", what)
            self.assertNotIn("secret", log, what)


def define(source: str, file) -> dict:
    """Run class statements as if they stood in that file."""
    names = {"web": web, "__name__": "made_up"}
    exec(compile(source, str(file), "exec"), names)
    return names


class Guard(WebTest):
    """A function file cannot get around the shared checks."""

    API = ROOT / "api" / "monthly_made_up.py"

    def test_a_function_may_define_its_three_methods_and_helpers(self):
        define('class handler(web.MonthlyHandler):\n'
               '    "Words."\n'
               '    LIMIT: int = 1\n'
               '    def get(self, query): pass\n'
               '    def post(self, body): pass\n'
               '    def delete(self, body): pass\n'
               '    def helper(self): pass\n', self.API)

    def test_anything_else_is_refused_when_the_file_loads(self):
        names = ["do_GET", "do_HEAD", "do_PUT", "do_BREW", "_answer", "_serve", "_send", "_read_body",
                 "open_to_all", "send_error", "handle_one_request", "handle", "parse_request", "__init__",
                 "__getattr__", "__getattribute__"]
        for name in names:
            with self.subTest(name), self.assertRaisesRegex(TypeError, name):
                define(f"class handler(web.MonthlyHandler):\n    def {name}(self, *a): pass\n", self.API)

    def test_a_base_class_or_mixin_does_not_hide_it(self):
        for bases in ("Mixin, web.MonthlyHandler", "web.MonthlyHandler, Mixin"):
            with self.subTest(bases), self.assertRaisesRegex(TypeError, "do_PUT"):
                define(f"class Mixin:\n    def do_PUT(self): pass\nclass handler({bases}): pass\n", self.API)
        shared = define("class Base(web.MonthlyHandler):\n    def _answer(self, *a): pass\n",
                        ROOT / "monthly" / "made_up.py")
        with self.assertRaisesRegex(TypeError, "_answer"):
            exec(compile("class handler(Base): pass\n", str(self.API), "exec"), shared)

    def test_only_the_session_function_may_be_open_to_all(self):
        define("class handler(web.MonthlyHandler):\n    def open_to_all(self): return True\n",
               ROOT / "api" / "monthly_session.py")

    def test_the_host_may_subclass_a_function_at_run_time(self):
        handler = define("class handler(web.MonthlyHandler):\n    def get(self, query): return 200, {}, {}\n",
                         self.API)["handler"]
        host = {"handler": handler, "__name__": "vc_init"}
        exec(compile("class Wrapped(handler):\n"
                     "    def log_message(self, *a): pass\n"
                     "    def handle_one_request(self): super().handle_one_request()\n"
                     "    def do_HOST(self): pass\n", "/var/runtime/vc_init.py", "exec"), host)
        port = self.serve(host["Wrapped"])
        self.assertEqual(self.call(port, "GET")[0], 401)
        self.assertEqual(self.call(port, "GET", headers={"Cookie": cookie_at(time.time())})[0], 200)


if __name__ == "__main__":
    unittest.main()
