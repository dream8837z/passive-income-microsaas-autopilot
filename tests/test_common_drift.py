"""Plan 9.3 / 9.6 drift 0: shared DS and script copies are byte-identical to the WS-1 hub originals.

scripts/COMMON_SHA256SUMS is a byte copy of the hub's list. Hub path assets/ds/* maps to microsaas_engine/web/ds/*.
site.css is not in the hub list, so it is checked against the hub file when that checkout exists, else a pinned hash.
"""
from __future__ import annotations

import hashlib
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HUB = Path(os.environ.get("YGG_HUB_DIR", "/home/user/dream8837z.github.io"))
SUMS = ROOT / "scripts" / "COMMON_SHA256SUMS"
SITE_CSS_SHA = "64bf6b450d76b41bbbdb1bdb71823c01af192b6d4edcbc139ec258d4adb0e62b"  # hub V2 site.css


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def local_path(hub_rel: str) -> Path:
    if hub_rel.startswith("assets/ds/"):
        return ROOT / "microsaas_engine" / "web" / "ds" / hub_rel[len("assets/ds/"):]
    return ROOT / hub_rel


class TestCommonDrift(unittest.TestCase):
    def test_sums_list_matches_hub(self) -> None:
        hub_sums = HUB / "scripts" / "COMMON_SHA256SUMS"
        if hub_sums.exists():
            self.assertEqual(SUMS.read_bytes(), hub_sums.read_bytes(), "scripts/COMMON_SHA256SUMS drifted from hub")

    def test_local_copies_match_sums(self) -> None:
        checked, diffs = 0, []
        for line in SUMS.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            digest, rel = line.split(None, 1)
            p = local_path(rel.strip())
            if not p.exists():
                continue  # file not used in this repo (merge_ledger.py, search.js, ...)
            checked += 1
            if sha(p) != digest:
                diffs.append(f"{p.relative_to(ROOT)}: {sha(p)} != {digest}")
        self.assertGreaterEqual(checked, 5)
        self.assertEqual(diffs, [])

    def test_site_css(self) -> None:
        local = ROOT / "microsaas_engine" / "web" / "ds" / "site.css"
        hub = HUB / "assets" / "ds" / "site.css"
        want = sha(hub) if hub.exists() else SITE_CSS_SHA
        self.assertEqual(sha(local), want, "site.css drifted from hub assets/ds/site.css")


if __name__ == "__main__":
    unittest.main()
