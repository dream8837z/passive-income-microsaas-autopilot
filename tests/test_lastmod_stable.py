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


if __name__ == "__main__":
    unittest.main()
