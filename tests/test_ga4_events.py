"""R-13: GA4 only with GA4_MEASUREMENT_ID (Consent Mode default denied); calc_complete fires once after 600 ms."""
from __future__ import annotations

import unittest

from _support import BP, build, default_build, html_files, node_playwright_ok, run_node, serve


class TestGa4Events(unittest.TestCase):
    def test_no_env_no_gtag(self):
        cfg, _ = default_build()
        for rel, doc in html_files(cfg.dist_dir).items():
            self.assertNotIn("googletagmanager", doc, rel)
            self.assertNotIn("gtag(", doc, rel)

    def test_env_adds_gtag_before_head_end_with_consent(self):
        cfg, _ = build(GA4_MEASUREMENT_ID="G-TEST123")
        doc = (cfg.dist_dir / "hysa/hysa-10k-4_2-apy.html").read_text()
        head = doc.split("</head>")[0]
        self.assertIn("googletagmanager.com/gtag/js?id=G-TEST123", head)
        self.assertIn("gtag('consent','default'", head)
        self.assertIn('<script async src="https://www.googletagmanager.com', head)
        if not node_playwright_ok():
            self.skipTest("node playwright missing")
        base = serve(cfg.dist_dir)
        out = run_node(
            """await page.goto(cfg.base + cfg.bp + '/hysa/hysa-10k-4_2-apy.html', {waitUntil: 'load'});
            await page.fill('#h-amt', ''); await page.type('#h-amt', '25000');
            await page.waitForTimeout(900);
            await page.type('#h-apy', '5'); await page.waitForTimeout(900);
            const ev = await page.evaluate(() => (window.dataLayer || []).map(a => Array.from(a)).filter(a => a[0] === 'event').map(a => a[1]));
            const main = await page.textContent('#hysa-res-main');
            await page.click('.ygg-subnav a');
            return {ev, main};""", {"base": base, "bp": BP})
        self.assertEqual(out["ev"].count("calc_complete"), 1, out)
        self.assertEqual(out["main"], "$819.00")


if __name__ == "__main__":
    unittest.main()
