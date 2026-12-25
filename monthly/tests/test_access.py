"""No function of the Monthly pages answers without the sign-in cookie. New ones are found by their name."""
import time
import unittest

from monthly import web
from monthly.tests.web_base import HEADER, ROOT, WebTest, cookie_at, load_function

SESSION = "monthly_session"
NAMES = sorted(path.stem for path in (ROOT / "api").glob("monthly_*.py"))


class Access(WebTest):
    def test_functions_are_found(self):
        self.assertIn(SESSION, NAMES)

    def test_every_function_uses_the_shared_checks(self):
        for name in NAMES:
            with self.subTest(name):
                handler = load_function(name)
                self.assertTrue(issubclass(handler, web.MonthlyHandler))
                for method in ("do_GET", "do_POST", "do_DELETE", "do_OPTIONS", "_serve"):
                    self.assertIs(getattr(handler, method), getattr(web.MonthlyHandler, method), method)
                if name != SESSION:
                    self.assertIs(handler.open_to_all, web.MonthlyHandler.open_to_all)

    def test_no_function_answers_without_a_good_cookie(self):
        now = time.time()
        cookies = {"none": {}, "wrong": {"Cookie": "monthly_session=9999999999." + "0" * 64},
                   "expired": {"Cookie": cookie_at(now - web.MAX_AGE - 1)}}
        for name in NAMES:
            if name == SESSION:
                continue
            port = self.serve(load_function(name))
            for method in ("GET", "POST", "DELETE"):
                for which, cookie in cookies.items():
                    with self.subTest(f"{name} {method}, cookie {which}"):
                        status, _, _ = self.call(port, method, body={}, headers={**HEADER, **cookie})
                        self.assertEqual(status, 401)


if __name__ == "__main__":
    unittest.main()
