"""M-06: Blogger opt-in, >= 600 chars, one post per KST day, fail-closed lookup, Blogger scope only."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from microsaas_engine import autonomous_ops as ops

LONG = "<p>" + ("Exchange rate note for savers. " * 30) + "</p>"


class FakeBlogger:
    def __init__(self, lookup_status=200, fail_lookup=False):
        self.items: list[dict] = []
        self.posts = 0
        self.lookup_status = lookup_status
        self.fail_lookup = fail_lookup

    def __call__(self, method, url, body=None):
        if method == "GET":
            if self.fail_lookup:
                raise OSError("network")
            return self.lookup_status, {"items": list(self.items)}
        self.posts += 1
        self.items.append({"labels": body["labels"], "title": body["title"]})
        return 200, {"url": "https://example.blogspot.com/p"}


class TestBloggerOnce(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, http, body=LONG, ledger=None, day="2026-12-03"):
        return ops.publish_to_google_blogger_if_enabled("tok", "123", "t", body, date_kst=day, ledger_dir=ledger, http=http)

    def test_disabled_by_default(self):
        with mock.patch.dict(os.environ, {"ENABLE_BLOGGER_PUBLISH": ""}):
            http = FakeBlogger()
            self.assertEqual(self.call(http)["reason"], "disabled")
            self.assertEqual(http.posts, 0)

    def test_same_day_twice_publishes_once(self):
        with mock.patch.dict(os.environ, {"ENABLE_BLOGGER_PUBLISH": "true"}):
            http = FakeBlogger()
            self.assertTrue(self.call(http)["published"])
            # second run: fresh runner (no ledger) still skips via live label lookup
            self.assertEqual(self.call(http)["reason"], "already_published_today")
            self.assertEqual(http.posts, 1)
            # local ledger also blocks
            http2 = FakeBlogger()
            self.assertTrue(self.call(http2, ledger=self.ledger)["published"])
            self.assertEqual(self.call(FakeBlogger(), ledger=self.ledger)["reason"], "already_published_today")
            # next day publishes again
            self.assertTrue(self.call(http, day="2026-12-04")["published"])
            self.assertEqual(http.posts, 2)

    def test_short_body_and_failed_lookup_publish_nothing(self):
        with mock.patch.dict(os.environ, {"ENABLE_BLOGGER_PUBLISH": "true"}):
            http = FakeBlogger()
            self.assertEqual(self.call(http, body="<p>short</p>")["reason"], "too_short")
            self.assertTrue(self.call(FakeBlogger(fail_lookup=True))["reason"].startswith("lookup_failed"))
            self.assertEqual(self.call(FakeBlogger(lookup_status=500))["reason"], "lookup_failed")
            self.assertEqual(http.posts, 0)

    def test_scope_is_blogger_only(self):
        self.assertEqual(ops.EXPANDED_GOOGLE_SCOPES, ("https://www.googleapis.com/auth/blogger",))
        url = ops.build_expanded_gmail_oauth_url("cid")
        for s in ("youtube", "gmail", "indexing", "webmasters"):
            self.assertNotIn(s, url)

    def test_brief_is_long_enough(self):
        from microsaas_engine.data_fetcher import DEFAULT_FX_RATES, MARKET_BENCHMARKS
        from microsaas_engine.config import SiteConfig

        def make_cfg(root):
            return SiteConfig("W", "https://dream8837z.github.io/passive-income-microsaas-autopilot", "", "", "", "",
                              True, root / "dist", root / "data")

        market = {"fx_rates": DEFAULT_FX_RATES, "benchmarks": MARKET_BENCHMARKS, "fx_date": "2026-12-02"}
        body = ops.build_blogger_brief_html(make_cfg(self.ledger), market, "apps/autonomous-market-brief.html")
        self.assertGreaterEqual(len(ops._visible_text(body)), ops.BLOGGER_MIN_CHARS)
        self.assertIn("example assumption", body)


if __name__ == "__main__":
    unittest.main()
