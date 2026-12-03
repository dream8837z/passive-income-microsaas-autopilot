#!/usr/bin/env python3
"""YGG mobile/layout/byte checker (plan 2.1, 9.4; limits L-03..L-07, L-12, L-15). WS-1 original; copies byte-identical.

Usage:
  check_mobile.py --base http://127.0.0.1:8765 [--quick|--full] [--hub] [--reflow] [--dark]
                  [--baseline after.json] [--shots DIR] [--out result.json] PATH...
Runs Playwright (python package if importable, otherwise the node `playwright` module via an embedded
script) at 390x844, DSF 1, cache disabled. Bytes come from CDP Network.loadingFinished.encodedDataLength,
split into first_party / third_party (googletagmanager, google-analytics, googlesyndication, daumcdn).
Exit 1 when a blocking check fails (bytes, layout, text size, touch targets, tables, render-blocking).
axe-core is used only when AXE_JS points at axe.min.js; otherwise reported as "axe": "unavailable".
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

THIRD_PARTY_HOSTS = ["googletagmanager.com", "google-analytics.com", "googlesyndication.com", "daumcdn.net"]

NODE_SCRIPT = r"""
const { chromium } = require('playwright');
const fs = require('fs');
const cfg = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const MEASURE = () => {
  const out = {};
  const de = document.documentElement;
  out.scroll_width = de.scrollWidth; out.client_width = de.clientWidth; out.height = de.scrollHeight;
  out.dom_nodes = document.getElementsByTagName('*').length;
  const vis = el => { const s = getComputedStyle(el); const r = el.getBoundingClientRect();
    return s.visibility !== 'hidden' && s.display !== 'none' && r.width > 1 && r.height > 1; };
  const excluded = el => el.closest('.sr-only,ins.adsbygoogle,[data-ygg-stub],[aria-hidden="true"]') ||
    getComputedStyle(el).clip === 'rect(0px, 0px, 0px, 0px)';
  // L-06
  let small = [], excl = 0;
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const n = walker.currentNode; if (!n.textContent.trim()) continue;
    const el = n.parentElement; if (!el || ['SCRIPT','STYLE','NOSCRIPT'].includes(el.tagName)) continue;
    if (!vis(el)) continue;
    if (excluded(el)) { excl++; continue; }
    const fs_ = parseFloat(getComputedStyle(el).fontSize);
    if (fs_ < 13) small.push({ text: n.textContent.trim().slice(0, 30), px: fs_ });
  }
  out.small_text = small.slice(0, 20); out.small_text_count = small.length; out.excluded_small_text = excl;
  out.small_inputs = [...document.querySelectorAll('input,select,textarea,[role=combobox]')].filter(vis)
    .filter(e => parseFloat(getComputedStyle(e).fontSize) < 16).map(e => e.id || e.name || e.tagName);
  // L-07
  const inlineLink = a => { const p = a.parentElement; if (!p) return false;
    const block = ['P','LI','TD','DD','SPAN','SMALL','FIGCAPTION','BLOCKQUOTE'].includes(p.tagName);
    const txt = [...p.childNodes].some(c => c !== a && c.nodeType === 3 && c.textContent.trim());
    return block && txt; };
  const tt = [];
  for (const el of document.querySelectorAll('a[href],button,input:not([type=hidden]),select,textarea,[role=button],summary')) {
    if (!vis(el) || excluded(el)) continue;
    if (el.tagName === 'A' && inlineLink(el)) continue;
    const r = el.getBoundingClientRect();
    let ok = r.width >= 44 && r.height >= 44;
    if (!ok && el.hasAttribute('data-hit')) {
      const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
      const up = document.elementFromPoint(cx, cy - 20), dn = document.elementFromPoint(cx, cy + 20);
      ok = r.width >= 44 && up && dn && (up === el || el.contains(up)) && (dn === el || el.contains(dn));
    }
    if (!ok) tt.push({ el: el.tagName + (el.className ? '.' + String(el.className).split(' ')[0] : ''), text: (el.textContent || el.value || '').trim().slice(0, 20), w: Math.round(r.width), h: Math.round(r.height) });
  }
  out.small_targets = tt.slice(0, 30); out.small_target_count = tt.length;
  // L-12
  out.bad_tables = [];
  for (const t of document.querySelectorAll('table')) {
    const cols = t.rows[0] ? t.rows[0].cells.length : 0;
    const wrap = t.closest('.table-wrap') || t;
    const narrow = [...t.querySelectorAll('td')].filter(td => td.getBoundingClientRect().width < 48).length;
    if ((cols <= 3 && wrap.scrollWidth > wrap.clientWidth) || narrow) out.bad_tables.push({ cols, narrow });
  }
  // L-15
  out.render_blocking = [...document.head.querySelectorAll('link[rel=stylesheet]:not([media=print]):not([onload]),script[src]:not([async]):not([defer]):not([type=module])')].length;
  // L-03 hub
  const h1 = document.querySelector('h1');
  if (h1) { const lh = parseFloat(getComputedStyle(h1).lineHeight) || parseFloat(getComputedStyle(h1).fontSize) * 1.3;
    out.h1_lines = Math.round(h1.getBoundingClientRect().height / lh); }
  const s = document.querySelector('[role=combobox],input[type=search]');
  if (s) out.search_bottom = Math.round(s.getBoundingClientRect().bottom + scrollY);
  const h2 = document.querySelector('main h2, h2');
  if (h2) out.first_h2_top = Math.round(h2.getBoundingClientRect().top + scrollY);
  const f = document.querySelector('footer'); if (f) out.footer_height = Math.round(f.getBoundingClientRect().height);
  return out;
};
(async () => {
  const browser = await chromium.launch();
  const results = [];
  for (const job of cfg.jobs) {
    const ctx = await browser.newContext({ viewport: { width: job.width, height: job.height }, deviceScaleFactor: 1,
      colorScheme: job.scheme, isMobile: job.width < 768, hasTouch: job.width < 768 });
    const page = await ctx.newPage();
    const cdp = await ctx.newCDPSession(page);
    await cdp.send('Network.enable'); await cdp.send('Network.setCacheDisabled', { cacheDisabled: true });
    const urls = {}, bytes = {}, errors = [];
    cdp.on('Network.requestWillBeSent', e => { urls[e.requestId] = e.request.url; });
    cdp.on('Network.loadingFinished', e => { bytes[e.requestId] = e.encodedDataLength; });
    page.on('pageerror', e => errors.push(String(e).slice(0, 200)));
    let status = 0;
    try { const resp = await page.goto(cfg.base + job.path, { waitUntil: 'load', timeout: 30000 }); status = resp ? resp.status() : 0; }
    catch (e) { errors.push('goto: ' + String(e).slice(0, 200)); }
    await page.waitForTimeout(300);
    const m = await page.evaluate(MEASURE).catch(e => ({ error: String(e) }));
    if (cfg.axe) {
      try { await page.addScriptTag({ path: cfg.axe });
        const ax = await page.evaluate(async () => (await axe.run(document, { resultTypes: ['violations'] })).violations
          .filter(v => ['serious', 'critical'].includes(v.impact)).map(v => ({ id: v.id, impact: v.impact, nodes: v.nodes.length })));
        m.axe = ax; } catch (e) { m.axe = 'error: ' + String(e).slice(0, 100); }
    } else m.axe = 'unavailable';
    let fp = 0, tp = 0, n = 0; const hosts = new Set(); const origin = new URL(cfg.base).host;
    for (const id of Object.keys(bytes)) { const u = urls[id]; if (!u || u.startsWith('data:')) continue; n++;
      const h = new URL(u).host; if (h === origin) fp += bytes[id]; else { tp += bytes[id]; hosts.add(h); } }
    m.first_party = fp; m.third_party = tp; m.transfer = fp + tp; m.requests = n; m.third_party_hosts = [...hosts];
    m.requested_urls = Object.values(urls).filter(u => !u.startsWith('data:')).map(u => u.replace(cfg.base, ''));
    m.status = status; m.errors = errors;
    if (job.shot) await page.screenshot({ path: job.shot, fullPage: false });
    results.push(Object.assign({ path: job.path, width: job.width, scheme: job.scheme }, m));
    await ctx.close();
  }
  await browser.close();
  fs.writeFileSync(cfg.out, JSON.stringify(results));
})().catch(e => { console.error(e); process.exit(2); });
"""


def run_jobs(base: str, jobs: list[dict], axe: str | None) -> list[dict]:
    with tempfile.TemporaryDirectory() as d:
        cfg = Path(d) / "cfg.json"
        out = Path(d) / "out.json"
        script = Path(d) / "check_mobile_runner.js"
        script.write_text(NODE_SCRIPT, encoding="utf-8")
        cfg.write_text(json.dumps({"base": base.rstrip("/"), "jobs": jobs, "out": str(out), "axe": axe}), encoding="utf-8")
        node = shutil.which("node")
        if not node:
            raise SystemExit("check_mobile: node not found (Playwright runner)")
        env = dict(os.environ)
        npm_root = subprocess.run(["npm", "root", "-g"], capture_output=True, text=True).stdout.strip() if shutil.which("npm") else ""
        if npm_root:
            env["NODE_PATH"] = os.pathsep.join(filter(None, [env.get("NODE_PATH"), npm_root]))
        r = subprocess.run([node, str(script), str(cfg)], env=env, capture_output=True, text=True, timeout=900)
        if r.returncode != 0:
            raise SystemExit(f"check_mobile: runner failed: {r.stderr[-800:]}")
        return json.loads(out.read_text(encoding="utf-8"))


def judge(res: dict, a: argparse.Namespace, baseline: dict[str, dict]) -> list[str]:
    f = []
    w = res["width"]
    if res.get("error"):
        return [f"evaluate error {res['error']}"]
    if res["scroll_width"] > w + 1:
        f.append(f"L-05 scrollWidth {res['scroll_width']} > {w + 1}")
    if res["small_text_count"]:
        f.append(f"L-06 {res['small_text_count']} text nodes < 13px")
    if res["small_inputs"]:
        f.append(f"L-06 inputs < 16px: {res['small_inputs'][:5]}")
    if res["small_target_count"]:
        f.append(f"L-07 {res['small_target_count']} targets < 44x44")
    if res["bad_tables"]:
        f.append(f"L-12 tables {res['bad_tables'][:3]}")
    if res["render_blocking"] > 1:
        f.append(f"L-15 render-blocking {res['render_blocking']} > 1")
    if a.hub and w == 390:
        if res.get("h1_lines", 0) > 3:
            f.append(f"L-03 h1 lines {res['h1_lines']} > 3")
        if res.get("search_bottom", 0) > 520:
            f.append(f"L-03 search bottom {res['search_bottom']} > 520")
        if res.get("first_h2_top", 0) > 760:
            f.append(f"L-03 first h2 top {res['first_h2_top']} > 760")
        if res["height"] > 7000:
            f.append(f"L-04 height {res['height']} > 7000")
    if res.get("footer_height", 0) > 480:
        f.append(f"L-04 footer {res['footer_height']} > 480")
    b = baseline.get(res["path"])
    if b and res["first_party"] > b.get("first_party", 0) * 1.1:
        f.append(f"ratchet first_party {res['first_party']} > {b['first_party']} x 1.1")
    if isinstance(res.get("axe"), list) and res["axe"]:
        f.append(f"axe serious/critical {[v['id'] for v in res['axe']]}")
    return f


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--base", default="http://127.0.0.1:8765")
    ap.add_argument("--quick", action="store_true", help="390 light only (default)")
    ap.add_argument("--full", action="store_true", help="390 light+dark, 1280 light, 320 reflow")
    ap.add_argument("--hub", action="store_true")
    ap.add_argument("--reflow", action="store_true")
    ap.add_argument("--dark", action="store_true")
    ap.add_argument("--baseline")
    ap.add_argument("--shots")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    variants = [(390, 844, "light")]
    if a.dark or a.full:
        variants.append((390, 844, "dark"))
    if a.full:
        variants.append((1280, 800, "light"))
    if a.reflow or a.full:
        variants.append((320, 640, "light"))
    jobs = []
    for p in a.paths:
        for w, h, sch in variants:
            shot = None
            if a.shots:
                Path(a.shots).mkdir(parents=True, exist_ok=True)
                slug = p.strip("/").replace("/", "_") or "root"
                shot = str(Path(a.shots) / f"{slug}_{w}_{sch}.png")
            jobs.append({"path": p, "width": w, "height": h, "scheme": sch, "shot": shot})
    baseline = {}
    if a.baseline and Path(a.baseline).exists():
        baseline = {r["path"]: r for r in json.loads(Path(a.baseline).read_text(encoding="utf-8")) if r.get("width") == 390}
    axe = os.environ.get("AXE_JS") if os.environ.get("AXE_JS") and Path(os.environ["AXE_JS"]).exists() else None
    results = run_jobs(a.base, jobs, axe)
    failed = 0
    for r in results:
        r["fails"] = judge(r, a, baseline)
        flag = "FAIL" if r["fails"] else "ok  "
        failed += bool(r["fails"])
        print(f"{flag} {r['path']} {r['width']} {r['scheme']} fp={r['first_party']}B tp={r['third_party']}B h={r['height']} " + "; ".join(r["fails"]))
    if a.out:
        Path(a.out).write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"check_mobile: {len(results) - failed}/{len(results)} pass")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
