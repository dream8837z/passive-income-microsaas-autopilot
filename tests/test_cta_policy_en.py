"""R-12 / M-05: English site has no Coupang or Korean financial CPA; US affiliates need env + disclosure."""
from __future__ import annotations

import os
import re
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from microsaas_engine.config import SiteConfig, load_config, us_affiliate_url
from microsaas_engine.pipeline import run_pipeline
from microsaas_engine.templates import EN_AFFILIATE_DISCLOSURE, render_monetization_cta

BANNED = re.compile(r"coupang|쿠팡|iryan\.kr|tenping|AF9272027", re.I)


def make_cfg(root: Path, **kw) -> SiteConfig:
    return SiteConfig(
        site_name="WealthStack", site_url="https://dream8837z.github.io/passive-income-microsaas-autopilot",
        root_portal_url="https://dream8837z.github.io/", kr_hub_url="https://dream8837z.github.io/pseo-revenue-autopilot/",
        adsense_client_id="ca-pub-9014872001634608", contact_email="contact@example.com", dry_run=True,
        dist_dir=root / "dist", data_dir=root / "data", **kw)


@contextmanager
def clean_env(**extra):
    keep = {k: v for k, v in os.environ.items() if not k.startswith(("AFFILIATE", "GUMROAD", "TEMPLATE_PACK"))}
    keep.update(extra)
    with mock.patch.dict(os.environ, keep, clear=True):
        yield


class TestCtaPolicyEn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.cfg = make_cfg(Path(cls.tmp.name))
        with clean_env(DRY_RUN="true"):
            run_pipeline(cls.cfg)
        cls.pages = {p: p.read_text(encoding="utf-8") for p in cls.cfg.dist_dir.rglob("*.html")}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_no_coupang_or_kr_cpa_anywhere(self):
        for p in list(self.cfg.dist_dir.rglob("*")):
            if p.is_file():
                hit = BANNED.search(p.read_text(encoding="utf-8", errors="ignore"))
                self.assertIsNone(hit, f"{p.relative_to(self.cfg.dist_dir)}: {hit and hit.group(0)}")

    def test_no_sponsored_link_without_us_env(self):
        for p, text in self.pages.items():
            self.assertNotIn("sponsored", text, p.name)
            self.assertNotIn('class="aff-box"', text, p.name)

    def test_template_pack_is_described_honestly(self):
        idx = self.pages[self.cfg.dist_dir / "index.html"]
        self.assertIn("Free CSV templates", idx)
        self.assertNotRegex(idx, r"Pro (Pack|Spreadsheet|Digital)")
        self.assertNotIn("Notion Pack", idx)

    def test_disclaimer_has_affiliate_disclosure(self):
        text = self.pages[self.cfg.dist_dir / "disclaimer.html"]
        self.assertIn("Affiliate Disclosure", text)
        self.assertIn('id="affiliate"', text)

    def test_us_env_renders_disclosure_above_single_link(self):
        cfg = make_cfg(Path(self.tmp.name), affiliate_hysa_url="https://partner.example.com/hysa?ref=1")
        html_box = render_monetization_cta(cfg, "hysa/x.html", "../")
        self.assertEqual(html_box.count("partner.example.com"), 1)
        self.assertLess(html_box.index(EN_AFFILIATE_DISCLOSURE), html_box.index("partner.example.com"))
        self.assertIn('rel="nofollow sponsored noopener"', html_box)
        # other families stay without affiliate box
        self.assertNotIn("aff-box", render_monetization_cta(cfg, "dividend/x.html", "../"))

    def test_env_loader_rejects_coupang_and_old_names(self):
        with clean_env(AFFILIATE_US_HYSA="https://link.coupang.com/a/iSVpT5nClE",
                       AFFILIATE_HYSA_URL="https://link.coupang.com/a/iSVpT5nClE",
                       AFFILIATE_US_BROKER="https://partner.example.com/b", AFFILIATE_US_POD="http://insecure.example.com"):
            self.assertEqual(us_affiliate_url("HYSA"), "")
            self.assertEqual(us_affiliate_url("POD"), "")
            cfg = load_config()
            self.assertEqual(cfg.affiliate_hysa_url, "")
            self.assertEqual(cfg.affiliate_broker_url, "https://partner.example.com/b")
            self.assertFalse(hasattr(cfg, "coupang_partner_id"))


if __name__ == "__main__":
    unittest.main()
