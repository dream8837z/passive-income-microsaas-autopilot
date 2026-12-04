"""R-15 / L-10: EN titles '{Task} ... | WealthStack' <= 60 with the key phrase in the first 15 characters,
calculator pages '{Task} calculator | WealthStack', descriptions <= 155 and input-first
('Enter ... to ...') on calculator pages, unique titles, no em dash."""
from __future__ import annotations

import html
import re
import unittest

from _support import default_build, html_files

SUFFIX = " | WealthStack"
KEY = re.compile(r"\$\d|\d%|APY|NNN|dividend|subscriber|calculator|savings|public-domain|Clutch|dollar|WealthStack", re.I)


class TestSerpLengths(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cfg, _ = default_build()
        cls.docs = html_files(cfg.dist_dir)

    def test_lengths_and_suffix(self) -> None:
        titles: set[str] = set()
        for rel, t in self.docs.items():
            title = html.unescape(re.search(r"<title>(.*?)</title>", t).group(1))
            desc = html.unescape(re.search(r'<meta name="description" content="([^"]*)"', t).group(1))
            self.assertTrue(title.endswith(SUFFIX), rel)
            self.assertLessEqual(len(title), 60, (rel, title))
            self.assertTrue(0 < len(desc) <= 155, (rel, len(desc)))
            self.assertNotIn("—", title, rel)
            self.assertNotIn(title, titles, rel)
            titles.add(title)

    def test_calculator_template(self) -> None:
        n = 0
        for rel, t in self.docs.items():
            if 'data-page-type="tool"' not in t:
                continue
            n += 1
            title = html.unescape(re.search(r"<title>(.*?)</title>", t).group(1))
            desc = html.unescape(re.search(r'<meta name="description" content="([^"]*)"', t).group(1))
            self.assertTrue(title.endswith(" calculator" + SUFFIX), (rel, title))
            self.assertRegex(title[:15], KEY, (rel, title))          # key phrase in the first 15 characters
            self.assertTrue(desc.startswith("Enter "), (rel, desc))   # '{input} -> {result}' order
            self.assertRegex(desc, r"\bto (see|compare)\b", rel)
        self.assertGreaterEqual(n, 80)

    def test_samples(self) -> None:
        self.assertIn("<title>$10,000 at 4.2% APY interest calculator | WealthStack</title>", self.docs["hysa/hysa-10k-4_2-apy.html"])
        self.assertIn("<title>$1,000 a month dividends at 4.00% calculator | WealthStack</title>",
                      self.docs["dividend/invest-for-1000-month-at-4_0-yield.html"])
        self.assertIn("<title>$370,000 NNN vs rental 7.5% cap calculator | WealthStack</title>",
                      self.docs["property/nnn-vs-residential-370k-7_5-cap.html"])
        self.assertIn("<title>Subscribers for $1,000/mo at $29 calculator | WealthStack</title>",
                      self.docs["saas/micro-saas-29-mo-for-1000-month.html"])


if __name__ == "__main__":
    unittest.main()
