"""R-16: lastmod is the content-hash change date, stable across rebuilds."""
from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from _support import build


class TestLastmodStable(unittest.TestCase):
    def test_same_content_keeps_lastmod_changed_content_moves_it(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cfg, _ = build(root)
            hp = root / "data" / "page_hashes.json"
            data = json.loads(hp.read_text())
            rel = "hysa/hysa-10k-4_2-apy.html"
            data[rel]["lastmod"] = "2020-01-01"
            data["about.html"] = {"hash": "stale", "lastmod": "2020-01-01"}
            hp.write_text(json.dumps(data))
            build(root)
            sm = (cfg.dist_dir / "sitemap.xml").read_text()
            self.assertIn(f"{cfg.site_url}/{rel}</loc><lastmod>2020-01-01</lastmod>", sm)
            self.assertNotIn(f"{cfg.site_url}/about.html</loc><lastmod>2020-01-01", sm)
            doc = (cfg.dist_dir / rel).read_text()
            self.assertIn('"dateModified": "2020-01-01"', doc)
            self.assertNotRegex(doc, r"__WS_DATE")

    def test_cache_miss_uses_live_sitemap_lastmod_and_no_indexnow(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            site = "https://dream8837z.github.io/passive-income-microsaas-autopilot"
            rel = "hysa/hysa-10k-4_2-apy.html"
            fixture = root / "live_sitemap.xml"
            fixture.write_text(
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                f"  <url><loc>{site}/{rel}</loc><lastmod>2021-03-04</lastmod></url>\n"
                f"  <url><loc>{site}/hysa/</loc><lastmod>2021-05-06</lastmod></url>\n"
                "</urlset>\n", encoding="utf-8")
            hp = root / "data" / "page_hashes.json"
            self.assertFalse(hp.exists())
            cfg, res = build(root, LIVE_SITEMAP_FILE=str(fixture))
            self.assertTrue(res["hash_cache_miss"])
            self.assertEqual(res["changed_index_urls"], 0)  # R-16: no IndexNow on a cache-miss run
            sm = (cfg.dist_dir / "sitemap.xml").read_text()
            self.assertIn(f"{site}/{rel}</loc><lastmod>2021-03-04</lastmod>", sm)
            self.assertIn(f"{site}/hysa/</loc><lastmod>2021-05-06</lastmod>", sm)
            self.assertIn('"dateModified": "2021-03-04"', (cfg.dist_dir / rel).read_text())
            data = json.loads(hp.read_text())
            self.assertEqual(data[rel]["lastmod"], "2021-03-04")
            # next run hits the cache: same content keeps the live date, nothing counted as changed
            _, res2 = build(root, LIVE_SITEMAP_FILE=str(fixture))
            self.assertFalse(res2["hash_cache_miss"])
            self.assertIn(f"{site}/{rel}</loc><lastmod>2021-03-04</lastmod>", (cfg.dist_dir / "sitemap.xml").read_text())

    def test_cache_miss_dry_run_without_fixture_makes_no_request(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as td, mock.patch("urllib.request.urlopen", side_effect=AssertionError("network")):
            _, res = build(Path(td))
            self.assertTrue(res["hash_cache_miss"])
            self.assertEqual(res["live_sitemap_lastmods"], 0)


if __name__ == "__main__":
    unittest.main()
