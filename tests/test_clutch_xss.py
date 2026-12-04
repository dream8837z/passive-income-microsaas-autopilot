"""M-04: Playwright (Node) check that Clutch never executes HTML from imports or localStorage."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from microsaas_engine.config import SiteConfig
from microsaas_engine.data_fetcher import fetch_live_market_data
from microsaas_engine.apps_builder import build_clutch_app

HERE = Path(__file__).resolve().parent
NODE_PATHS = [p for p in (os.environ.get("NODE_PATH", ""), "/opt/node-tools/node_modules") if p]
SHOT_DIR = os.environ.get("YGG_SHOT_DIR", "/tmp/claude-0/ygg-shots/microsaas")


def node_env():
    env = dict(os.environ)
    env["NODE_PATH"] = os.pathsep.join(NODE_PATHS)
    return env


def playwright_available() -> bool:
    if not shutil.which("node"):
        return False
    r = subprocess.run(["node", "-e", "require('playwright')"], env=node_env(), capture_output=True)
    return r.returncode == 0


@unittest.skipUnless(playwright_available(), "node playwright not available")
class TestClutchXss(unittest.TestCase):
    def test_payloads_render_as_text(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cfg = SiteConfig("W", "https://example.invalid/ws", "", "", "", "", True, root / "dist", root / "data")
            market = fetch_live_market_data(cfg.data_dir, dry_run=True)
            rel, doc = build_clutch_app(cfg, market)
            page = root / "clutch.html"
            page.write_text(doc, encoding="utf-8")
            r = subprocess.run(["node", str(HERE / "e2e" / "clutch_xss.cjs"), str(page), td, SHOT_DIR],
                               env=node_env(), capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr)
            res = json.loads(r.stdout.strip().splitlines()[-1])
        c = res["checks"]
        self.assertEqual(res["dialogs"], [])
        self.assertEqual(c["alert_calls"], 0)
        self.assertEqual(c["injected_nodes"], 0)
        self.assertEqual(c["storage_injected_nodes"], 0)
        self.assertTrue(c["name_as_text"])
        self.assertTrue(c["topic_as_text"])
        self.assertTrue(c["bad_rejected_keeps_state"])
        self.assertTrue(c["poisoned_storage_falls_back"])


if __name__ == "__main__":
    unittest.main()
