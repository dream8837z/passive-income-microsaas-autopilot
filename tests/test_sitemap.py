"""R-05: sitemap.xml = index pages only; noindex,follow variants (and only those) go to sitemap-deprecated.xml for
4 weeks (data/deprecated_until.json); canonical variants are in neither file."""
from __future__ import annotations

import json
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from pathlib import Path

from _policy_fixtures import gsc_build
from _support import default_build

from microsaas_engine.index_policy import DEPRECATED_DAYS, update_deprecated

NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"


def locs(path: Path) -> set[str]:
    return {e.text for e in ET.parse(path).iter(f"{NS}loc")}


class TestSitemap(unittest.TestCase):
    def _check(self, cfg) -> tuple[set[str], set[str]]:
        main, dep = locs(cfg.dist_dir / "sitemap.xml"), locs(cfg.dist_dir / "sitemap-deprecated.xml")
        self.assertTrue(main)
        self.assertFalse(main & dep)
        base = cfg.site_url.rstrip("/") + "/"
        listed = set()
        for loc in main | dep:
            rel = loc[len(base):] or "index.html"
            rel = rel + "index.html" if rel.endswith("/") else rel
            listed.add(rel)
            t = (cfg.dist_dir / rel).read_text(encoding="utf-8")
            robots = re.search(r'name="robots" content="([^"]+)"', t).group(1)
            canon = re.search(r'rel="canonical" href="([^"]+)"', t).group(1)
            self.assertEqual(canon, loc)                     # canonical variants are in neither file
            self.assertEqual("noindex" in robots, loc in dep)
        for f in cfg.dist_dir.rglob("*.html"):            # every index page is in sitemap.xml
            rel = f.relative_to(cfg.dist_dir).as_posix()
            t = f.read_text(encoding="utf-8")
            canon = re.search(r'rel="canonical" href="([^"]+)"', t).group(1)
            if "noindex" not in t.split("</head>")[0] and canon == base + rel.removesuffix("index.html"):
                self.assertIn(rel, listed, rel)
        return main, dep

    def test_default_build_has_empty_deprecated(self) -> None:
        cfg, res = default_build()
        _, dep = self._check(cfg)
        self.assertEqual(dep, set())
        self.assertEqual(len(locs(cfg.dist_dir / "sitemap.xml")), res["audit"]["index_count"])

    def test_gsc_build_lists_noindex_for_four_weeks(self) -> None:
        cfg, res = gsc_build()
        _, dep = self._check(cfg)
        self.assertEqual(len(dep), res["index_policy"]["noindex"])
        state = json.loads((cfg.data_dir / "deprecated_until.json").read_text(encoding="utf-8"))
        self.assertEqual(len(state), len(dep))
        until = {date.fromisoformat(v) for v in state.values()}
        today = date.today()
        self.assertTrue(all(today + timedelta(days=DEPRECATED_DAYS - 1) <= u <= today + timedelta(days=DEPRECATED_DAYS + 1)
                            for u in until))

    def test_deprecated_expires_after_four_weeks(self) -> None:
        self.assertEqual(DEPRECATED_DAYS, 28)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "deprecated_until.json"
            d0 = date(2026, 12, 1)
            self.assertEqual(update_deprecated(p, ["hysa/a.html"], d0), {"hysa/a.html": "2026-12-29"})
            self.assertEqual(update_deprecated(p, ["hysa/a.html"], date(2026, 12, 20)), {"hysa/a.html": "2026-12-29"})
            self.assertEqual(update_deprecated(p, ["hysa/a.html"], date(2026, 12, 30)), {})


if __name__ == "__main__":
    unittest.main()
