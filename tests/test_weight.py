"""Stage 3 weight pass (plan 2.3, L-15): file caps and page breakdown via check_weight.py, minified bundle,
one render-blocking stylesheet, deferred JS, no webfonts, site icon declared (no /favicon.ico 404)."""
from __future__ import annotations

import re
import subprocess
import sys
import unittest

from _support import ROOT, default_build, html_files

from microsaas_engine.templates import min_css, min_js


class TestWeight(unittest.TestCase):
    def test_check_weight_ok(self) -> None:
        cfg, _ = default_build()
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_weight.py"), str(cfg.dist_dir), "--site", "microsaas"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout[-800:])

    def test_bundle_minified_and_single(self) -> None:
        cfg, _ = default_build()
        assets = sorted(p.name for p in (cfg.dist_dir / "assets").iterdir())
        self.assertEqual(len([a for a in assets if a.endswith(".css")]), 1, assets)
        self.assertEqual(len([a for a in assets if a.endswith(".js")]), 1, assets)
        css = next((cfg.dist_dir / "assets").glob("site.*.css")).read_text(encoding="utf-8")
        self.assertNotIn("/*", css)
        self.assertNotIn("@font-face", css)
        self.assertNotIn("\n  ", css)

    def test_head_policy(self) -> None:
        cfg, _ = default_build()
        for rel, text in html_files(cfg.dist_dir).items():
            head = text.split("</head>", 1)[0]
            blocking = re.findall(r'<link rel="stylesheet"[^>]*>', head)
            sync_js = [s for s in re.findall(r"<script[^>]*\bsrc=[^>]*>", head) if not re.search(r"\b(async|defer)\b", s)]
            self.assertLessEqual(len(blocking) + len(sync_js), 1, rel)
            self.assertNotIn("fonts.googleapis.com", text, rel)
            self.assertIn('rel="icon"', head, rel)
        self.assertTrue((cfg.dist_dir / "favicon.svg").exists())

    def test_cards_name_from_content(self) -> None:
        # axe label-content-name-mismatch: a card's accessible name must include its visible text
        cfg, _ = default_build()
        for rel, text in html_files(cfg.dist_dir).items():
            self.assertNotRegex(text, r'<a class="card[^"]*"[^>]*aria-labelledby', rel)

    def test_minifiers_keep_semantics(self) -> None:
        self.assertEqual(min_css("/* c */\na  :hover , b > c {\n  color : red ;\n}\n"), "a :hover,b>c{color : red}\n")
        self.assertEqual(min_js("// x\n  var a = 1;\n\n  /* y */\n  a++;\n"), "var a = 1;\na++;\n")


if __name__ == "__main__":
    unittest.main()
