"""Tests for V2 STANDALONE_DOMAIN gate and English-only header/footer/contact."""

from __future__ import annotations

import os
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

from microsaas_engine.config import load_config, resolve_standalone_domain
from microsaas_engine.pipeline import run_pipeline

AD_MARKERS = (
    "pagead2.googlesyndication.com",
    "adsbygoogle",
    "google-adsense-account",
    'class="ad-slot"',
    'data-anchor-ad="reserve"',
)


class TestStandaloneGate(unittest.TestCase):
    def test_resolve_standalone_domain(self) -> None:
        self.assertFalse(resolve_standalone_domain("https://dream8837z.github.io/passive-income-microsaas-autopilot", {}))
        self.assertTrue(resolve_standalone_domain("https://dream8837z.github.io/passive-income-microsaas-autopilot", {"STANDALONE_DOMAIN": "true"}))
        self.assertFalse(resolve_standalone_domain("https://wealthstack.studio", {"STANDALONE_DOMAIN": "false"}))
        self.assertTrue(resolve_standalone_domain("https://wealthstack.studio", {}))

    def test_default_github_io_build_is_fully_noindexed_with_zero_ads_and_empty_sitemap(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            env = {
                "DRY_RUN": "true",
                "SITE_URL": "https://dream8837z.github.io/passive-income-microsaas-autopilot",
                "ADSENSE_CLIENT_ID": "ca-pub-9014872001634608",
                "ADSENSE_SLOT_CONTENT": "1234567890",
            }
            with mock.patch.dict(os.environ, env, clear=True):
                cfg = load_config(root)
                self.assertFalse(cfg.is_standalone)
                res = run_pipeline(cfg)
            self.assertEqual(res["audit"]["status"], "PASS", res["audit"]["errors"])
            self.assertEqual(res["audit"]["index_count"], 0)
            locs = list(ET.parse(cfg.dist_dir / "sitemap.xml").iter("{http://www.sitemaps.org/schemas/sitemap/0.9}loc"))
            self.assertEqual(locs, [])
            self.assertEqual((cfg.dist_dir / "search-index.json").read_text(encoding="utf-8"), "[]")

            for path in sorted(cfg.dist_dir.rglob("*.html")):
                rel = path.relative_to(cfg.dist_dir).as_posix()
                html = path.read_text(encoding="utf-8")
                self.assertIn('<meta name="robots" content="noindex, follow">', html, rel)
                hdr = html.split("<header", 1)[1].split("</header>", 1)[0]
                ftr = html.split("<footer", 1)[1].split("</footer>", 1)[0]
                self.assertNotRegex(hdr + ftr, r"[가-힣]|핀툴랩|숏폼랩|nav_links_ko", rel)
                self.assertNotIn('href="/contact.html"', html, rel)
                for m in AD_MARKERS:
                    self.assertNotIn(m, html, (rel, m))

            about = (cfg.dist_dir / "about.html").read_text(encoding="utf-8")
            self.assertIn('id="contact"', about)
            self.assertIn('href="mailto:', about)

    def test_standalone_true_and_custom_domain_preserve_indexing(self) -> None:
        for extra_env in (
            {"SITE_URL": "https://dream8837z.github.io/passive-income-microsaas-autopilot", "STANDALONE_DOMAIN": "true"},
            {"SITE_URL": "https://wealthstack.studio"},
        ):
            with tempfile.TemporaryDirectory() as td:
                root = Path(td)
                env = {"DRY_RUN": "true", "ADSENSE_CLIENT_ID": "ca-pub-9014872001634608", **extra_env}
                with mock.patch.dict(os.environ, env, clear=True):
                    cfg = load_config(root)
                    self.assertTrue(cfg.is_standalone)
                    res = run_pipeline(cfg)
                self.assertEqual(res["audit"]["status"], "PASS", res["audit"]["errors"])
                self.assertGreaterEqual(res["audit"]["index_count"], 20)
                self.assertLessEqual(res["audit"]["index_count"], 30)


if __name__ == "__main__":
    unittest.main()
