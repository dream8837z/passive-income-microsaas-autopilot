"""Shared test helpers: one default DRY_RUN build per process, a gzip server, and a node Playwright runner."""
from __future__ import annotations

import atexit
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from microsaas_engine.config import SiteConfig  # noqa: E402
from microsaas_engine.pipeline import run_pipeline  # noqa: E402

BP = "/passive-income-microsaas-autopilot"
_STATE: dict = {}


def make_cfg(root: Path, *, standalone_domain: bool | None = True) -> SiteConfig:
    return SiteConfig(
        site_name="WealthStack", site_url="https://dream8837z.github.io/passive-income-microsaas-autopilot",
        root_portal_url="https://dream8837z.github.io/", kr_hub_url="https://dream8837z.github.io/pseo-revenue-autopilot/",
        adsense_client_id="ca-pub-9014872001634608", contact_email="contact@example.invalid", dry_run=True,
        dist_dir=root / "dist", data_dir=root / "data", standalone_domain=standalone_domain)


def build(root: Path | None = None, **env) -> tuple[SiteConfig, dict]:
    if root is None:
        root = Path(tempfile.mkdtemp(prefix="ws-test-"))
        atexit.register(shutil.rmtree, root, True)
    keep = {k: v for k, v in os.environ.items() if not k.startswith(("AFFILIATE", "GA4", "ADSENSE_SLOT", "PAGE_HASHES", "STANDALONE_DOMAIN"))}
    keep.update({"DRY_RUN": "true", **env})
    standalone = None if "STANDALONE_DOMAIN" in env else True
    cfg = make_cfg(root, standalone_domain=standalone)
    with mock.patch.dict(os.environ, keep, clear=True):
        res = run_pipeline(cfg)
    return cfg, res


def default_build() -> tuple[SiteConfig, dict]:
    if "cfg" not in _STATE:
        _STATE["cfg"], _STATE["res"] = build()
    return _STATE["cfg"], _STATE["res"]


def html_files(dist: Path) -> dict[str, str]:
    return {f.relative_to(dist).as_posix(): f.read_text(encoding="utf-8") for f in dist.rglob("*.html")}


def _node_env() -> dict:
    env = os.environ.copy()
    if shutil.which("npm"):
        root = subprocess.run(["npm", "root", "-g"], capture_output=True, text=True).stdout.strip()
        env["NODE_PATH"] = os.pathsep.join(filter(None, [env.get("NODE_PATH"), root, "/opt/node-tools/node_modules"]))
    return env


def node_playwright_ok() -> bool:
    if shutil.which("node") is None:
        return False
    return subprocess.run(["node", "-e", "require('playwright')"], capture_output=True, env=_node_env()).returncode == 0


def serve(dist: Path) -> str:
    key = f"srv:{dist}"
    if key in _STATE:
        return _STATE[key]
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen([sys.executable, str(ROOT / "scripts" / "serve_gzip.py"), str(dist), str(port),
                             "--mount", f"{BP}/={dist}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    atexit.register(lambda: (proc.terminate(), proc.wait()))
    for _ in range(50):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                break
        except OSError:
            time.sleep(0.1)
    _STATE[key] = f"http://127.0.0.1:{port}"
    return _STATE[key]


def run_node(script: str, payload: dict, width: int = 390) -> object:
    """script: body of async (page, cfg) => value; requests outside cfg.base are aborted."""
    src = (
        "const { chromium } = require('playwright');\nconst cfg = JSON.parse(process.argv[2]);\n"
        "(async () => { const browser = await chromium.launch();\n"
        f"  const ctx = await browser.newContext({{ viewport: {{ width: {width}, height: 844 }}, deviceScaleFactor: 1 }});\n"
        "  await ctx.route(u => !u.href.startsWith(cfg.base), r => r.abort());\n"
        "  const page = await ctx.newPage();\n"
        "  try { const out = await (async (page, cfg) => {" + script + "})(page, cfg);\n"
        "    console.log(JSON.stringify(out)); } finally { await browser.close(); } })()\n"
        "  .catch(e => { console.error(e); process.exit(1); });\n"
    )
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as fh:
        fh.write(src)
        path = fh.name
    try:
        r = subprocess.run(["node", path, json.dumps(payload)], capture_output=True, text=True, timeout=180, env=_node_env())
    finally:
        os.unlink(path)
    if r.returncode != 0:
        raise AssertionError(r.stderr[-2000:])
    return json.loads(r.stdout.strip().splitlines()[-1])
