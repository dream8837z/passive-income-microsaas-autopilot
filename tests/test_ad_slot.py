"""R-08: ad placement = plan 3.3 `.ad-slot` (one, below the result, source note and `.aff-box`, 'Advertisement'
label, unfilled -> related list), no slot-less <ins>, no dashed placeholder; Auto Ads keeps only the bottom
anchor, and at 390px a 100px anchor stub never covers inputs, chips or any focused control.

The browser checks need node playwright (skipped otherwise); the anchor itself is AdSense-controlled, so per
plan 10 it is replaced by a `[data-ygg-stub="anchor"]` 100px fixed box. Vignette and in-page auto placement are
AdSense console settings (U-4); in code the pages never opt in (no page-level push, no overlay config)."""
from __future__ import annotations

import atexit
import dataclasses
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _support import BP, default_build, html_files, make_cfg, node_playwright_ok, run_node, serve

from microsaas_engine.pipeline import run_pipeline

INS = re.compile(r"<ins\b[^>]*>", re.S)
_CACHE: dict = {}
CALC = "hysa/hysa-10k-4_2-apy.html"


def slot_build() -> Path:
    """Build with a manual unit id and a US savings partner link (so `.aff-box` and `.ad-slot` both render)."""
    if "dist" not in _CACHE:
        tmp = Path(tempfile.mkdtemp(prefix="ws-adslot-"))
        atexit.register(shutil.rmtree, tmp, True)
        cfg = dataclasses.replace(make_cfg(tmp), affiliate_hysa_url="https://partner.example.invalid/hysa")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("AFFILIATE", "GA4", "ADSENSE_SLOT", "PAGE_HASHES"))}
        env.update({"DRY_RUN": "true", "ADSENSE_SLOT_CONTENT": "1234567890"})
        with mock.patch.dict(os.environ, env, clear=True):
            run_pipeline(cfg)
        _CACHE["dist"] = cfg.dist_dir
    return _CACHE["dist"]


def css_text(dist: Path) -> str:
    return "".join(p.read_text(encoding="utf-8") for p in (dist / "assets").glob("*.css"))


class TestAdSlotStatic(unittest.TestCase):
    def test_default_build_has_no_ins_and_no_dashed_box(self) -> None:
        cfg, _ = default_build()
        for rel, t in html_files(cfg.dist_dir).items():
            self.assertNotIn("<ins", t, rel)                  # no unit id -> no ad markup at all
            self.assertNotIn('class="ad-slot"', t, rel)
            self.assertNotIn("ad-slot-placeholder", t, rel)
            self.assertNotRegex(t, r"border[^;\"]*dashed", rel)
        self.assertNotIn("dashed", css_text(cfg.dist_dir))

    def test_auto_ads_anchor_only(self) -> None:
        cfg, _ = default_build()
        for rel, t in html_files(cfg.dist_dir).items():
            self.assertNotIn("enable_page_level_ads", t, rel)    # no code-side Auto Ads opt-in (in-page/vignette)
            self.assertNotIn("overlays", t, rel)
            self.assertNotIn("google_ad_client", t, rel)

    def test_every_ins_has_a_slot(self) -> None:
        seen = 0
        for rel, t in html_files(slot_build()).items():
            for tag in INS.findall(t):
                seen += 1
                self.assertRegex(tag, r'data-ad-slot="\d+"', rel)
                self.assertIn('data-ad-client="ca-pub-', tag, rel)
                self.assertIn('class="adsbygoogle"', tag, rel)
            self.assertLessEqual(t.count('class="ad-slot"'), 1, rel)
            self.assertEqual(t.count("<ins"), t.count('class="ad-slot"'), rel)
        self.assertGreater(seen, 10)

    def test_slot_below_result_source_and_aff_box(self) -> None:
        t = html_files(slot_build())[CALC]
        self.assertEqual(t.count('class="ad-slot"'), 1)
        slot = t.index('class="ad-slot"')
        self.assertLess(t.index('class="result"'), slot)
        self.assertLess(t.index('class="source-note"'), slot)
        self.assertLess(t.index('class="aff-box"'), slot)
        self.assertLess(slot, t.index("</main>"))
        block = t[slot:t.index("</main>")]
        self.assertIn('<p class="ad-label">Advertisement</p>', block)
        self.assertIn('class="related"', block)                          # unfilled fallback, same height
        self.assertIn('data-ad-status="pending"', block)

    def test_anchor_reserve_only_with_ad_script(self) -> None:
        for rel, t in html_files(slot_build()).items():
            has_script = "adsbygoogle.js" in t
            self.assertEqual('data-anchor-ad="reserve"' in t, has_script, rel)
            if 'content="noindex' in t:
                self.assertFalse(has_script, rel)

    def test_css_rules(self) -> None:
        css = css_text(slot_build())
        self.assertIn("@media (max-width:767px){body[data-anchor-ad]{padding-bottom:100px}}", css)
        self.assertIn("scroll-padding-bottom:100px", css)


PAGES = ["index.html", CALC, "dividend/invest-for-1000-month-at-4_0-yield.html",
         "property/nnn-vs-residential-370k-7_5-cap.html", "saas/micro-saas-29-mo-for-1000-month.html", "hysa/"]

ANCHOR_JS = r"""
const out = {};
for (const p of cfg.pages) {
  await page.goto(cfg.base + cfg.bp + '/' + p, {waitUntil: 'load'});
  await page.evaluate(() => { const d = document.createElement('div'); d.setAttribute('data-ygg-stub', 'anchor');
    d.style.cssText = 'position:fixed;left:0;right:0;bottom:0;height:100px;z-index:2147483647;background:#888';
    document.body.appendChild(d); });
  const n = await page.evaluate(() => {
    const sel = 'a[href],button,input,select,textarea,summary,[tabindex]:not([tabindex="-1"])';
    const els = [...document.querySelectorAll(sel)].filter(e => !e.closest('[data-ygg-stub],[hidden]'));
    els.forEach((e, i) => e.setAttribute('data-ygg-i', i));
    return els.length;
  });
  const covered = [];
  let checked = 0;
  for (let i = 0; i < n; i++) {
    const r = await page.evaluate(async (i) => {
      const e = document.querySelector('[data-ygg-i="' + i + '"]');
      const cs = getComputedStyle(e), b0 = e.getBoundingClientRect();
      if (cs.visibility === 'hidden' || cs.display === 'none' || b0.width < 1 || b0.height < 1) return null;
      e.focus({ preventScroll: false });
      if (document.activeElement !== e) return null;
      await new Promise(res => requestAnimationFrame(() => requestAnimationFrame(res)));
      const b = e.getBoundingClientRect(), top = innerHeight - 100;
      const ok = b.height > top - 56 ? b.top < top : b.bottom <= top + 0.5;
      return { ok, tag: e.tagName.toLowerCase(), cls: (e.className || '').toString().slice(0, 40),
               text: (e.textContent || e.id || '').trim().slice(0, 30), bottom: Math.round(b.bottom) };
    }, i);
    if (!r) continue;
    checked++;
    if (!r.ok) covered.push(r);
  }
  const end = await page.evaluate(() => { window.scrollTo(0, document.documentElement.scrollHeight);
    const links = [...document.querySelectorAll('.ygg-footer a')]; const last = links[links.length - 1];
    return { bottom: Math.round(last.getBoundingClientRect().bottom),
             pad: getComputedStyle(document.body).paddingBottom, reserve: document.body.getAttribute('data-anchor-ad') }; });
  out[p] = { checked, covered, end };
}
return out;
"""

SLOT_JS = r"""
const res = {};
await page.goto(cfg.base + cfg.bp + '/' + cfg.calc, {waitUntil: 'load'});
const read = () => page.evaluate(() => {
  const s = document.querySelector('.ad-slot'), cs = getComputedStyle(s), lab = s.querySelector('.ad-label'),
        rel = s.querySelector('.related'), aff = document.querySelector('.aff-box'), result = document.querySelector('.result');
  const lc = getComputedStyle(lab);
  return { minH: cs.minHeight, h: Math.round(s.getBoundingClientRect().height), mt: parseFloat(cs.marginTop),
    bt: parseFloat(cs.borderTopWidth), bts: cs.borderTopStyle, bg: cs.backgroundColor, bodyBg: getComputedStyle(document.body).backgroundColor,
    bl: cs.borderLeftStyle, br: cs.borderRightStyle, bb: cs.borderBottomStyle,
    labDisp: lc.display, labFs: lc.fontSize, relVis: getComputedStyle(rel).visibility, status: s.getAttribute('data-ad-status'),
    gapAff: Math.round(s.getBoundingClientRect().top - aff.getBoundingClientRect().bottom),
    gapResult: Math.round(s.getBoundingClientRect().top - result.getBoundingClientRect().bottom) };
});
res.unfilled = await read();
await page.evaluate(() => document.querySelector('.ad-slot ins.adsbygoogle').setAttribute('data-ad-status', 'filled'));
await page.evaluate(() => new Promise(r => setTimeout(r, 50)));
res.filled = await read();
return res;
"""


@unittest.skipUnless(node_playwright_ok(), "node playwright unavailable")
class TestAdSlotBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.base = serve(slot_build())

    def test_slot_spec_390(self) -> None:
        r = run_node(SLOT_JS, {"base": self.base, "bp": BP, "calc": CALC})
        u, f = r["unfilled"], r["filled"]
        self.assertEqual(u["minH"], "280px")
        self.assertGreaterEqual(u["h"], 280)
        self.assertGreaterEqual(u["mt"], 24)
        self.assertGreaterEqual(u["bt"], 1)
        self.assertEqual(u["bts"], "solid")
        self.assertEqual((u["bl"], u["br"], u["bb"]), ("none", "none", "none"))
        self.assertEqual(u["bg"], u["bodyBg"])
        self.assertGreaterEqual(u["gapAff"], 24)
        self.assertGreaterEqual(u["gapResult"], 24)
        self.assertEqual(u["labDisp"], "none")
        self.assertEqual(u["relVis"], "visible")
        self.assertEqual(f["status"], "filled")                    # app.js mirrors the unit status
        self.assertNotEqual(f["labDisp"], "none")
        self.assertEqual(f["labFs"], "13px")
        self.assertEqual(f["relVis"], "hidden")

    def test_slot_min_height_1280(self) -> None:
        r = run_node(SLOT_JS, {"base": self.base, "bp": BP, "calc": CALC}, width=1280)
        self.assertEqual(r["unfilled"]["minH"], "250px")

    def test_anchor_stub_covers_nothing_390(self) -> None:
        r = run_node(ANCHOR_JS, {"base": self.base, "bp": BP, "pages": PAGES})
        for p in PAGES:
            got = r[p]
            self.assertGreater(got["checked"], 5, p)
            self.assertEqual(got["covered"], [], p)
            self.assertEqual(got["end"]["reserve"], "reserve", p)
            self.assertEqual(got["end"]["pad"], "100px", p)
            self.assertLessEqual(got["end"]["bottom"], 844 - 100, p)

    def test_no_reserve_at_768(self) -> None:
        out = run_node("await page.goto(cfg.base + cfg.bp + '/index.html', {waitUntil: 'load'});"
                       "const pb = await page.evaluate(() => getComputedStyle(document.body).paddingBottom);"
                       "return pb === '0px' ? 'ok' : pb;", {"base": self.base, "bp": BP}, width=768)
        self.assertEqual(out, "ok")


if __name__ == "__main__":
    unittest.main()
