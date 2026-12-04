"""Shared fixtures for the R-02/R-03/R-05/R-07 tests: synthetic pages and a build with the GSC CSV fixture."""
from __future__ import annotations

import atexit
import shutil
import tempfile
from pathlib import Path

from _support import ROOT, build

GSC_FIXTURE = ROOT / "tests" / "fixtures" / "gsc_pages_microsaas.csv"
SITE = "https://dream8837z.github.io/passive-income-microsaas-autopilot"
BASE = [f"w{i}" for i in range(200)]
_CACHE: dict = {}


def synthetic_page(words: list[str], rel: str = "hysa/x.html") -> str:
    return (
        f"<!DOCTYPE html><html><head><title>{rel}</title>"
        '<meta name="robots" content="index, follow">'
        f'<link rel="canonical" href="{SITE}/{rel}">'
        '<meta name="google-adsense-account" content="ca-pub-1">'
        '<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=ca-pub-1" crossorigin="anonymous"></script>'
        '</head><body data-page-type="tool" data-anchor-ad="reserve"><main>' + " ".join(words)
        + '<div class="ad-slot" data-ad-status="pending"><p class="ad-label">Advertisement</p>'
        '<ul class="related" aria-label="Related calculators"><li><a href="/x">x</a></li></ul>'
        '<ins class="adsbygoogle" data-ad-slot="1"></ins></div></main></body></html>'
    )


def variant(base: list[str], shared_fraction: float, tag: str) -> list[str]:
    keep = int(len(base) * shared_fraction)
    return base[:keep] + [f"{tag}{i}" for i in range(len(base) - keep)]


def gsc_build(**env):
    """DRY_RUN build with tests/fixtures/gsc_pages_microsaas.csv as data/gsc_pages_microsaas.csv (cached)."""
    key = "gsc:" + ",".join(f"{k}={v}" for k, v in sorted(env.items()))
    if key not in _CACHE:
        root = Path(tempfile.mkdtemp(prefix="ws-gsc-"))
        atexit.register(shutil.rmtree, root, True)
        (root / "data").mkdir(parents=True)
        shutil.copy(GSC_FIXTURE, root / "data" / "gsc_pages_microsaas.csv")
        _CACHE[key] = build(root, **env)
    return _CACHE[key]


def slot_build():
    """Default build plus a manual unit id (ADSENSE_SLOT_CONTENT), so `.ad-slot` renders (cached)."""
    if "slot" not in _CACHE:
        _CACHE["slot"] = build(ADSENSE_SLOT_CONTENT="1234567890")
    return _CACHE["slot"]
