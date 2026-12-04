"""R-01/R-02/R-03/R-05/R-07/L-17 for WealthStack (M-08)."""
from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from _support import build, default_build, html_files

from microsaas_engine.index_policy import FAMILIES, GscPrefixError, decide, load_gsc


def meta(doc: str) -> tuple[str, str]:
    return (re.search(r'<meta name="robots" content="([^"]+)">', doc).group(1),
            re.search(r'<link rel="canonical" href="([^"]+)">', doc).group(1))


class TestIndexRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg, cls.res = default_build()
        cls.pages = html_files(cls.cfg.dist_dir)
        cls.sitemap = (cls.cfg.dist_dir / "sitemap.xml").read_text(encoding="utf-8")

    def self_url(self, rel: str) -> str:
        return self.cfg.site_url + "/" + ("" if rel == "index.html" else rel.removesuffix("index.html"))

    def test_audit_passes_and_index_cap(self):
        self.assertEqual(self.res["audit"]["status"], "PASS", self.res["audit"]["errors"])
        self.assertLessEqual(self.res["audit"]["index_count"], 30)

    def test_no_noindex_with_foreign_canonical_and_no_csv_means_no_noindex_variants(self):
        for rel, doc in self.pages.items():
            robots, canon = meta(doc)
            self.assertFalse("noindex" in robots and canon != self.self_url(rel), rel)
            if "/" in rel and rel.split("/")[0] in FAMILIES:
                self.assertNotIn("noindex", robots, rel)  # R-02: no GSC CSV -> canonical only

    def test_family_hub_plus_two_variants(self):
        for fam in FAMILIES:
            hub = f"{fam}/index.html"
            self.assertIn(self.self_url(hub), self.sitemap)
            idx = [r for r, d in self.pages.items() if r.startswith(fam + "/") and r != hub and meta(d)[1] == self.self_url(r)]
            self.assertEqual(len(idx), 2, (fam, idx))

    def test_sitemap_has_only_index_pages_and_no_ads_elsewhere(self):
        for rel, doc in self.pages.items():
            robots, canon = meta(doc)
            is_index = "noindex" not in robots and canon == self.self_url(rel)
            self.assertEqual(is_index, f"<loc>{self.self_url(rel)}</loc>" in self.sitemap, rel)
            if not is_index:
                self.assertNotIn("googlesyndication", doc, rel)
                self.assertNotIn("adsbygoogle", doc, rel)

    def test_csv_switches_to_noindex_and_exempts_traffic(self):
        pages = {r: d for r, d in self.pages.items()}
        gsc = {"hysa/hysa-50k-4_0-apy.html": (12, 0)}
        s = decide(pages, gsc)
        self.assertEqual(s.decisions["hysa/hysa-50k-4_0-apy.html"].status, "index")
        self.assertEqual(s.decisions["hysa/hysa-50k-4_0-apy.html"].reason, "representative")
        over = [d for d in s.decisions.values() if d.family == "hysa" and d.status != "index"]
        self.assertTrue(over and all(d.status == "noindex" and not d.canonical_to for d in over))

    def test_gsc_prefix_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as td:
            Path(td, "gsc_pages_microsaas.csv").write_text("page,clicks,impressions\nhttps://other.example/x,1,1\n")
            with self.assertRaises(GscPrefixError):
                load_gsc(Path(td), self.cfg.site_url)
            Path(td, "gsc_pages_microsaas.csv").unlink()
            self.assertIsNone(load_gsc(Path(td), self.cfg.site_url))


if __name__ == "__main__":
    unittest.main()
