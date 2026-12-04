"""R-07: noindex and foreign-canonical pages carry no ad script, AdSense meta, ad unit, .ad-slot or anchor
reserve (manual and Auto Ads); index pages keep them. Checked on the default build (canonical variants)
and on the GSC-fixture build (noindex variants), both with a manual unit id."""
from __future__ import annotations

import re
import unittest

from _policy_fixtures import gsc_build, slot_build
from _support import html_files

ADS = ("googlesyndication", "adsbygoogle", "google-adsense-account", 'class="ad-slot"', "data-anchor-ad")


def check(tc: unittest.TestCase, cfg) -> tuple[int, int]:
    with_ads = skipped = 0
    for rel, t in html_files(cfg.dist_dir).items():
        robots = re.search(r'<meta name="robots" content="([^"]+)">', t).group(1)
        canon = re.search(r'<link rel="canonical" href="([^"]+)">', t).group(1)
        self_url = cfg.site_url + "/" + ("" if rel == "index.html" else rel.removesuffix("index.html"))
        if "noindex" in robots or canon != self_url:
            skipped += 1
            for marker in ADS:
                tc.assertNotIn(marker, t, (rel, marker))
        else:
            tc.assertIn("adsbygoogle.js?client=", t, rel)
            tc.assertIn('data-anchor-ad="reserve"', t, rel)
            with_ads += 1
    return with_ads, skipped


class TestNoAdsOnNoindex(unittest.TestCase):
    def test_canonical_variants_have_no_ads(self) -> None:
        cfg, res = slot_build()
        self.assertEqual(res["audit"]["status"], "PASS", res["audit"]["errors"])
        with_ads, skipped = check(self, cfg)
        self.assertGreater(with_ads, 15)
        self.assertEqual(skipped, res["index_policy"]["canonical"])
        slots = sum('class="ad-slot"' in t for t in html_files(cfg.dist_dir).values())
        self.assertGreater(slots, 10)                     # index calculators keep the manual slot

    def test_noindex_variants_have_no_ads(self) -> None:
        cfg, res = gsc_build(ADSENSE_SLOT_CONTENT="1234567890")
        self.assertGreater(res["index_policy"]["noindex"], 0)
        _, skipped = check(self, cfg)
        self.assertEqual(skipped, res["index_policy"]["noindex"] + res["index_policy"]["canonical"])

    def test_non_index_pages_keep_next_links(self) -> None:
        cfg, _ = slot_build()
        t = html_files(cfg.dist_dir)["hysa/hysa-10k-4_0-apy.html"]
        self.assertNotIn('class="ad-slot"', t)
        self.assertIn('class="next-calc"', t)            # the related list stays as "Try next"


if __name__ == "__main__":
    unittest.main()
