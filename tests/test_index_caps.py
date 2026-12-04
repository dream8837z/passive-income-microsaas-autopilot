"""R-03 directory index caps for WealthStack: each page family = section hub 1 + variants 2; the audit
prints index/noindex/canonical counts per directory and fails when a family goes over the cap (L-17 total)."""
from __future__ import annotations

import dataclasses
import re
import unittest

from _policy_fixtures import synthetic_page
from _support import default_build, html_files

from microsaas_engine.index_policy import FAMILIES, FAMILY_VARIANTS, MAX_INDEX, decide
from microsaas_engine.seo_auditor import audit_dist


class TestIndexCaps(unittest.TestCase):
    def test_cap_values(self) -> None:
        self.assertEqual(FAMILY_VARIANTS, 2)
        self.assertEqual(MAX_INDEX, 30)
        self.assertEqual(FAMILIES, ("hysa", "dividend", "property", "saas", "pod"))

    def test_distinct_pages_are_capped_without_csv(self) -> None:
        pages = {f"saas/p{i:02d}.html": synthetic_page([f"p{i}w{k}" for k in range(80)], f"saas/p{i:02d}.html")
                 for i in range(10)}
        pages["saas/index.html"] = synthetic_page(["hub"] * 10, "saas/index.html")
        s = decide(pages, None)
        fam = s.by_family()["saas"]
        self.assertEqual(fam["index"], 1 + 2)            # hub + 2 variants
        self.assertEqual(fam["noindex"], 0)              # no CSV -> canonical only
        self.assertEqual(fam["canonical"], 8)

    def test_distinct_pages_are_capped_with_csv(self) -> None:
        pages = {f"pod/p{i:02d}.html": synthetic_page([f"p{i}w{k}" for k in range(80)], f"pod/p{i:02d}.html")
                 for i in range(6)}
        s = decide(pages, {})
        self.assertEqual(s.by_family()["pod"], {"index": 2, "noindex": 4, "canonical": 0})

    def test_built_site_hub_plus_two(self) -> None:
        cfg, res = default_build()
        audit = res["audit"]
        self.assertEqual(audit["status"], "PASS", audit["errors"])
        for fam in FAMILIES:
            c = audit["index_counts"][fam]
            self.assertEqual(c["index"], 1 + FAMILY_VARIANTS, (fam, c))
            self.assertEqual(c.get("variants"), FAMILY_VARIANTS, fam)
            self.assertIn(f"{cfg.site_url}/{fam}/</loc>", (cfg.dist_dir / "sitemap.xml").read_text(encoding="utf-8"))
        self.assertLessEqual(audit["index_count"], MAX_INDEX)
        self.assertTrue(audit["summary_lines"][-1].startswith("TOTAL"))
        self.assertTrue(any(line.startswith("hysa: index 3 / noindex 0 / canonical ") for line in audit["summary_lines"]))

    def test_audit_fails_over_cap(self) -> None:
        cfg, _ = default_build()
        import shutil
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            dist = Path(tmp) / "dist"
            shutil.copytree(cfg.dist_dir, dist)
            docs = html_files(dist)
            rel = next(r for r, t in docs.items() if r.startswith("hysa/") and r != "hysa/index.html"
                       and f'href="{cfg.site_url}/{r}"' not in t)        # a canonical variant
            t = re.sub(r'<link rel="canonical" href="[^"]+">', f'<link rel="canonical" href="{cfg.site_url}/{rel}">', docs[rel])
            (dist / rel).write_text(t, encoding="utf-8")
            sm = (dist / "sitemap.xml").read_text(encoding="utf-8").replace(
                "</urlset>", f"  <url><loc>{cfg.site_url}/{rel}</loc></url>\n</urlset>")
            (dist / "sitemap.xml").write_text(sm, encoding="utf-8")
            audit = audit_dist(dataclasses.replace(cfg, dist_dir=dist))
            self.assertEqual(audit["status"], "FAIL")
            self.assertTrue(any("(R-03)" in e and e.startswith("hysa") for e in audit["errors"]), audit["errors"])


if __name__ == "__main__":
    unittest.main()
