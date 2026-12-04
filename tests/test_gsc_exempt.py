"""R-02 GSC traffic exemption: clicks >= 10 or impressions >= 300 keep a variant indexed, the representative is the
most-clicked URL, no CSV -> noindex 0 (canonical only), a URL outside the site prefix fails the audit."""
from __future__ import annotations

import dataclasses
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from _policy_fixtures import BASE, GSC_FIXTURE, SITE, gsc_build, synthetic_page, variant
from _support import build, default_build, html_files

from microsaas_engine.index_policy import GscPrefixError, decide, load_gsc


def pages() -> dict[str, str]:
    return {
        "hysa/a.html": synthetic_page(BASE, "hysa/a.html"),
        "hysa/b.html": synthetic_page(variant(BASE, 0.85, "b"), "hysa/b.html"),
        "hysa/c.html": synthetic_page(variant(BASE, 0.85, "c"), "hysa/c.html"),
    }


class TestGscExempt(unittest.TestCase):
    def test_clicks_12_variant_kept(self) -> None:
        s = decide(pages(), {"hysa/a.html": (40, 1000), "hysa/b.html": (12, 50), "hysa/c.html": (1, 20)})
        self.assertEqual(s.decisions["hysa/a.html"].reason, "representative")
        self.assertEqual((s.decisions["hysa/b.html"].status, s.decisions["hysa/b.html"].reason), ("index", "gsc_exempt"))
        self.assertEqual(s.decisions["hysa/c.html"].status, "noindex")
        self.assertEqual(s.decisions["hysa/c.html"].canonical_to, "")   # never noindex + foreign canonical

    def test_impressions_300_exempt_and_rep_is_most_clicked(self) -> None:
        s = decide(pages(), {"hysa/a.html": (3, 10), "hysa/b.html": (30, 100), "hysa/c.html": (0, 300)})
        self.assertEqual(s.decisions["hysa/b.html"].reason, "representative")
        self.assertEqual((s.decisions["hysa/c.html"].status, s.decisions["hysa/c.html"].reason), ("index", "gsc_exempt"))

    def test_no_csv_means_no_noindex(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(load_gsc(Path(tmp), SITE))
        self.assertEqual(decide(pages(), None).counts()["noindex"], 0)
        cfg, res = default_build()   # repository data/ has no CSV either
        self.assertFalse((cfg.data_dir / "gsc_pages_microsaas.csv").exists())
        self.assertEqual(res["index_policy"]["noindex"], 0)
        for rel, t in html_files(cfg.dist_dir).items():
            self.assertNotIn("noindex", re.search(r'<meta name="robots" content="([^"]+)">', t).group(1), rel)

    def test_csv_fixture_build_keeps_traffic_pages(self) -> None:
        cfg, res = gsc_build()
        self.assertEqual(res["audit"]["status"], "PASS", res["audit"]["errors"])
        docs = html_files(cfg.dist_dir)
        for rel in ("hysa/hysa-50k-4_0-apy.html", "hysa/hysa-5k-5_0-apy.html", "dividend/invest-for-500-month-at-4_0-yield.html"):
            t = docs[rel]
            self.assertIn('<meta name="robots" content="index, follow">', t, rel)
            self.assertIn(f'<link rel="canonical" href="{SITE}/{rel}">', t, rel)
        low = docs["hysa/hysa-25k-4_2-apy.html"]   # 1 click / 20 impressions -> over the family cap, noindex
        self.assertIn('content="noindex, follow"', low)
        self.assertGreater(res["index_policy"]["noindex"], 0)

    def test_prefix_mismatch_fails_audit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "data"
            data.mkdir()
            (data / "gsc_pages_microsaas.csv").write_text(
                "page,clicks,impressions\nhttps://other.example.org/x.html,5,5\n", encoding="utf-8")
            with self.assertRaises(GscPrefixError):
                load_gsc(data, SITE)
            with self.assertRaises(SystemExit) as cm:          # pipeline: audit FAIL -> exit 1
                build(Path(tmp))
            self.assertEqual(cm.exception.code, 1)
            from microsaas_engine.seo_auditor import audit_dist
            cfg, _ = default_build()
            cfg2 = dataclasses.replace(cfg, data_dir=data)
            audit = audit_dist(cfg2)
            self.assertEqual(audit["status"], "FAIL")
            self.assertTrue(any("R-02" in e for e in audit["errors"]), audit["errors"])

    def test_fixture_is_site_prefixed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(GSC_FIXTURE, Path(tmp) / "gsc_pages_microsaas.csv")
            gsc = load_gsc(Path(tmp), SITE)
        self.assertEqual(gsc["hysa/hysa-5k-5_0-apy.html"], (12, 40))


if __name__ == "__main__":
    unittest.main()
