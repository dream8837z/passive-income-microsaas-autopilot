#!/usr/bin/env python3
"""Throttled Web Vitals runs for WS-4 (plan 2.1 full mode, reduced: representative paths x N runs; L-13, L-15).

WS-4 local helper (not a common file). Usage:
  measure_vitals.py --base http://127.0.0.1:PORT [--runs 3] [--inp PATH] [--out vitals.json] PATH...
Each run: fresh context 390x844 DSF 1, cache disabled, CDP emulateNetworkConditions(latency=150,
download=209715, upload=96000) + setCPUThrottlingRate(4). Third-party requests are aborted (ad-excluded
verdict). LCP/CLS/long tasks are observed from document start (addInitScript). TBT = sum(longtask - 50ms)
for tasks that start after FCP, observed until load + 3 s. Times are medians of the runs; when
IQR / median > 20 % two more runs are added (plan 2.1). A 1280 unthrottled run gives desktop LCP.
INP (--inp): type an amount into the first number input and click two chips under CPU x4; max duration of
interaction events (pointerdown/up, click, key*), hover-only events excluded as in INP.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

NODE = r"""
const { chromium } = require('playwright');
const fs = require('fs');
const cfg = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const INIT = () => {
  window.__v = { lcp: 0, lcpEl: '', lcpUrl: '', lcpSize: 0, cls: 0, lt: [], fcp: 0, ev: [] };
  try { new PerformanceObserver(l => { for (const e of l.getEntries()) { const v = window.__v; v.lcp = e.startTime;
      const el = e.element; v.lcpEl = el ? (el.tagName.toLowerCase() + (el.className ? '.' + String(el.className).split(' ')[0] : '')) : '';
      v.lcpUrl = e.url || ''; v.lcpSize = e.size; } }).observe({ type: 'largest-contentful-paint', buffered: true }); } catch (e) {}
  try { new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) window.__v.cls += e.value; })
      .observe({ type: 'layout-shift', buffered: true }); } catch (e) {}
  try { new PerformanceObserver(l => { for (const e of l.getEntries()) window.__v.lt.push([e.startTime, e.duration]); })
      .observe({ type: 'longtask', buffered: true }); } catch (e) {}
  try { new PerformanceObserver(l => { for (const e of l.getEntries()) if (e.name === 'first-contentful-paint') window.__v.fcp = e.startTime; })
      .observe({ type: 'paint', buffered: true }); } catch (e) {}
  try { new PerformanceObserver(l => { for (const e of l.getEntries()) window.__v.ev.push([e.name, e.duration]); })
      .observe({ type: 'event', buffered: true, durationThreshold: 16 }); } catch (e) {}
};
async function one(browser, job) {
  const ctx = await browser.newContext({ viewport: { width: job.width, height: job.width < 768 ? 844 : 800 }, deviceScaleFactor: 1,
    isMobile: job.width < 768, hasTouch: job.width < 768, colorScheme: 'light' });
  const origin = new URL(cfg.base).host;
  await ctx.route('**/*', r => new URL(r.request().url()).host === origin ? r.continue() : r.abort());
  await ctx.addInitScript(INIT);
  const page = await ctx.newPage();
  const cdp = await ctx.newCDPSession(page);
  await cdp.send('Network.enable'); await cdp.send('Network.setCacheDisabled', { cacheDisabled: true });
  if (job.throttle) {
    await cdp.send('Network.emulateNetworkConditions', { offline: false, latency: 150, downloadThroughput: 209715, uploadThroughput: 96000 });
    await cdp.send('Emulation.setCPUThrottlingRate', { rate: 4 });
  }
  const urls = {}, types = {}, bytes = {};
  cdp.on('Network.requestWillBeSent', e => { urls[e.requestId] = e.request.url; });
  cdp.on('Network.responseReceived', e => { types[e.requestId] = e.type; });
  cdp.on('Network.loadingFinished', e => { bytes[e.requestId] = e.encodedDataLength; });
  await page.goto(cfg.base + job.path, { waitUntil: 'load', timeout: 120000 });
  await page.waitForTimeout(3000);
  let inp = null;
  if (job.inp) {
    const input = page.locator('input[type=number], input[inputmode=decimal], input[inputmode=numeric]').first();
    if (await input.count()) { await input.click(); await input.fill(''); await input.pressSequentially('25000', { delay: 60 }); }
    const chips = page.locator('.chip');
    const n = await chips.count();
    for (let i = 0; i < Math.min(2, n); i++) { await chips.nth(i).click(); await page.waitForTimeout(150); }
    await page.waitForTimeout(500);
    inp = await page.evaluate(() => { const ev = window.__v.ev.filter(e => /^(pointerdown|pointerup|click|keydown|keyup|keypress|mousedown|mouseup)$/.test(e[0]));
      return { max_ms: ev.reduce((m, e) => Math.max(m, e[1]), 0), events: ev.length }; });
  }
  const v = await page.evaluate(() => {
    const d = document.documentElement;
    const rb = [...document.head.querySelectorAll('link[rel=stylesheet]:not([media=print]):not([onload]),script[src]:not([async]):not([defer]):not([type=module])')].length;
    return Object.assign({}, window.__v, { dom: document.getElementsByTagName('*').length, height: d.scrollHeight, rb });
  });
  let fp = 0, tp = 0, n = 0, img = 0, font = 0; const hosts = new Set();
  for (const id of Object.keys(bytes)) { const u = urls[id]; if (!u || u.startsWith('data:')) continue; n++;
    const h = new URL(u).host; if (h === origin) fp += bytes[id]; else { tp += bytes[id]; hosts.add(h); }
    if (types[id] === 'Image') img += bytes[id]; if (types[id] === 'Font') font += bytes[id];
    if (job.lcpUrl && u === v.lcpUrl) v.lcpImg = bytes[id]; }
  const tbt = v.lt.filter(t => t[0] >= v.fcp).reduce((s, t) => s + Math.max(0, t[1] - 50), 0);
  await ctx.close();
  return { lcp_ms: Math.round(v.lcp), fcp_ms: Math.round(v.fcp), lcp_element: v.lcpEl, lcp_url: v.lcpUrl,
    lcp_image_bytes: v.lcpUrl ? (Object.keys(urls).filter(i => urls[i] === v.lcpUrl).map(i => bytes[i] || 0)[0] || 0) : 0,
    cls: Math.round(v.cls * 10000) / 10000, tbt_ms: Math.round(tbt), dom_nodes: v.dom, height: v.height, render_blocking: v.rb,
    first_party: fp, third_party: tp, transfer: fp + tp, requests: n, third_party_hosts: [...hosts], image_bytes_total: img,
    font_bytes: font, inp };
}
(async () => {
  const browser = await chromium.launch();
  const out = [];
  for (const job of cfg.jobs) { try { out.push(Object.assign({ path: job.path, width: job.width, throttle: job.throttle }, await one(browser, job))); }
    catch (e) { out.push({ path: job.path, width: job.width, error: String(e).slice(0, 300) }); } }
  await browser.close();
  fs.writeFileSync(cfg.out, JSON.stringify(out));
})().catch(e => { console.error(e); process.exit(2); });
"""


def run(base: str, jobs: list[dict]) -> list[dict]:
    with tempfile.TemporaryDirectory() as d:
        script, cfgp, out = Path(d) / "v.js", Path(d) / "cfg.json", Path(d) / "out.json"
        script.write_text(NODE, encoding="utf-8")
        cfgp.write_text(json.dumps({"base": base.rstrip("/"), "jobs": jobs, "out": str(out)}), encoding="utf-8")
        env = dict(os.environ)
        if shutil.which("npm"):
            root = subprocess.run(["npm", "root", "-g"], capture_output=True, text=True).stdout.strip()
            env["NODE_PATH"] = os.pathsep.join(filter(None, [env.get("NODE_PATH"), root]))
        r = subprocess.run(["node", str(script), str(cfgp)], env=env, capture_output=True, text=True, timeout=1800)
        if r.returncode:
            raise SystemExit(f"measure_vitals: runner failed: {r.stderr[-800:]}")
        return json.loads(out.read_text(encoding="utf-8"))


def iqr_ratio(xs: list[float]) -> float:
    if len(xs) < 3 or not statistics.median(xs):
        return 0.0
    q = statistics.quantiles(xs, n=4)
    return (q[2] - q[0]) / statistics.median(xs)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--base", required=True)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--inp", action="append", default=[])
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    summary = []
    for p in a.paths:
        runs = run(a.base, [{"path": p, "width": 390, "throttle": True} for _ in range(a.runs)])
        ok = [r for r in runs if "error" not in r]
        if ok and any(iqr_ratio([r[k] for r in ok]) > 0.2 for k in ("lcp_ms", "tbt_ms")):
            more = run(a.base, [{"path": p, "width": 390, "throttle": True} for _ in range(2)])
            runs += more
            ok += [r for r in more if "error" not in r]
        desk = run(a.base, [{"path": p, "width": 1280, "throttle": False}])[0]
        inp = None
        if p in a.inp:
            inp = run(a.base, [{"path": p, "width": 390, "throttle": True, "inp": True}])[0].get("inp")
        med = lambda k: statistics.median([r[k] for r in ok]) if ok else None  # noqa: E731
        last = ok[-1] if ok else {}
        row = {"path": p, "runs": len(ok), "lcp_ms": med("lcp_ms"), "fcp_ms": med("fcp_ms"), "cls": med("cls"),
               "tbt_ms": med("tbt_ms"), "lcp_element": last.get("lcp_element"), "lcp_image_bytes": last.get("lcp_image_bytes"),
               "iqr_ratio_lcp": round(iqr_ratio([r["lcp_ms"] for r in ok]), 3),
               "desktop_lcp_ms": desk.get("lcp_ms"), "inp_ms": (inp or {}).get("max_ms"), "inp_events": (inp or {}).get("events"),
               **{k: last.get(k) for k in ("transfer", "first_party", "third_party", "third_party_hosts", "requests",
                                           "render_blocking", "image_bytes_total", "font_bytes", "dom_nodes")},
               "height_390": last.get("height"), "raw": runs}
        summary.append(row)
        print(f"{p}: LCP {row['lcp_ms']}ms CLS {row['cls']} TBT {row['tbt_ms']}ms desktopLCP {row['desktop_lcp_ms']}ms "
              f"INP {row['inp_ms']} fp={row['first_party']}B dom={row['dom_nodes']} rb={row['render_blocking']}")
    if a.out:
        Path(a.out).write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
