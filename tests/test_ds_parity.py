"""V11 / plan 3.6: computed styles of shared selectors match the WS-1 reference gallery (microsaas accent)."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from _support import BP, default_build, node_playwright_ok, run_node, serve

REF = Path(__file__).resolve().parent / "fixtures" / "reference_styles.json"
PROPS = ("padding", "font-size", "font-weight", "border-radius", "height", "background-color", "color")
CALC = "hysa/hysa-10k-4_2-apy.html"
PAGES = {
    ".ygg-header": CALC, ".ygg-nav a": CALC, ".ygg-subnav a": CALC, ".ygg-breadcrumb": CALC,
    ".chip": CALC, ".field input": CALC, ".field .hint": CALC, ".result__main": CALC, ".ygg-footer": CALC,
    ".ygg-footer a": CALC,
    ".btn-primary": "apps/clutch-driving-instructor.html", ".btn-secondary": "apps/clutch-driving-instructor.html",
    ".card": "", ".card__title": "", ".card__desc": "", ".tag": "",
}
# content-dependent heights; the reference measures a --service card (24/20) and nav colors of a different current link
SKIP = {(".ygg-breadcrumb", "height"), (".ygg-footer", "height"), (".card__title", "height"), (".card__desc", "height"),
        (".field .hint", "height"), (".tag", "height"), (".card", "padding"), (".card", "height"), (".result__main", "height"),
        (".ygg-nav a", "color"), (".ygg-subnav a", "color")}


@unittest.skipUnless(node_playwright_ok() and REF.exists(), "node playwright or reference styles missing")
class TestDsParity(unittest.TestCase):
    def test_parity(self) -> None:
        cfg, _ = default_build()
        base = serve(cfg.dist_dir)
        ref = json.loads(REF.read_text(encoding="utf-8"))["microsaas"]
        pages = sorted(set(PAGES.values()))
        out = run_node(
            """const res = {};
            for (const [p, sels] of cfg.pages) {
              await page.goto(cfg.base + cfg.bp + '/' + p, {waitUntil: 'load'});
              for (const s of sels) res[s] = await page.evaluate(([s, props]) => { const e = document.querySelector(s); if (!e) return null;
                const cs = getComputedStyle(e); const o = {}; for (const k of props) o[k] = cs.getPropertyValue(k); return o; }, [s, cfg.props]);
            }
            return res;""",
            {"base": base, "bp": BP, "props": list(PROPS), "pages": [[p, [s for s, q in PAGES.items() if q == p]] for p in pages]},
        )
        diffs = []
        for sel in PAGES:
            got = out.get(sel)
            self.assertIsNotNone(got, sel)
            for prop in PROPS:
                if (sel, prop) in SKIP or prop not in ref.get(sel, {}):
                    continue
                if got[prop] != ref[sel][prop]:
                    diffs.append(f"{sel} {prop}: {got[prop]} != {ref[sel][prop]}")
        self.assertEqual(diffs, [])


if __name__ == "__main__":
    unittest.main()
