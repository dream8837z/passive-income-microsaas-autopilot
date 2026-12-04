#!/usr/bin/env python3
"""YGG mobile/layout/byte checker (plan 2.1, 9.4; limits L-03..L-07, L-12, L-15). WS-1 original; copies byte-identical.

Usage:
  check_mobile.py --base http://127.0.0.1:8765 [--quick|--full] [--hub] [--reflow] [--dark]
                  [--baseline after.json] [--shots DIR] [--out result.json]
                  [--vitals N [--inp] [--after after.json]] PATH...
--vitals N adds N throttled loads per path (390 light, Lighthouse mobile simulation: latency 150 ms,
209715 B/s down, 96000 B/s up, CPU x4) and reports the median LCP/CLS/TBT (L-13); when IQR/median > 20 %
5 more loads are taken. --inp types into the first text input/combobox under CPU x4 and reports the max
Event Timing duration. --after writes the plan 2.1 after.json schema (one row per path).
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
const AD_HOSTS = ['googletagmanager.com', 'google-analytics.com', 'googlesyndication.com', 'daumcdn.net',
  'doubleclick.net', 'adservice.google.com', 'gstatic.com/adsense'];
const VITALS_INIT = () => {
  const v = window.__ygg_v = { lcp: 0, lcp_el: '', lcp_url: '', cls: 0, long: [], ev: 0 };
  const po = (type, fn, extra) => { try { new PerformanceObserver(l => l.getEntries().forEach(fn))
    .observe(Object.assign({ type, buffered: true }, extra || {})); } catch (e) {} };
  po('largest-contentful-paint', e => { v.lcp = e.startTime; v.lcp_url = e.url || '';
    const el = e.element; v.lcp_el = el ? (el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') +
      (el.className && typeof el.className === 'string' ? '.' + el.className.trim().split(/\s+/)[0] : '')) : ''; });
  po('layout-shift', e => { if (!e.hadRecentInput) v.cls += e.value; });
  po('longtask', e => v.long.push([e.startTime, e.duration]));
  po('event', e => { if (e.interactionId) v.ev = Math.max(v.ev, e.duration); }, { durationThreshold: 16 });
};
const VITALS_READ = (adHosts) => {
  const v = window.__ygg_v || {};
  const fcpE = performance.getEntriesByName('first-contentful-paint')[0];
  const fcp = fcpE ? fcpE.startTime : 0;
  const tbt = (v.long || []).filter(t => t[0] >= fcp).reduce((a, t) => a + Math.max(0, t[1] - 50), 0);
  const tp_before_paint = performance.getEntriesByType('resource').filter(r => {
    let h; try { h = new URL(r.name); } catch (e) { return false; }
    return h.origin !== location.origin && r.startTime < fcp && !adHosts.some(a => (h.host + h.pathname).includes(a));
  }).map(r => new URL(r.name).host);
  return { fcp_ms: Math.round(fcp), lcp_ms: Math.round(v.lcp || 0), lcp_element: v.lcp_el || '', lcp_url: v.lcp_url || '',
    cls: Math.round((v.cls || 0) * 10000) / 10000, tbt_ms: Math.round(tbt), event_max_ms: Math.round(v.ev || 0),
    third_party_before_paint: [...new Set(tp_before_paint)] };
};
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
    if (job.throttle) {
      await cdp.send('Network.emulateNetworkConditions', { offline: false, latency: 150, downloadThroughput: 209715, uploadThroughput: 96000 });
      await cdp.send('Emulation.setCPUThrottlingRate', { rate: 4 });
    }
    await page.addInitScript(VITALS_INIT);
    const urls = {}, bytes = {}, types = {}, errors = [];
    cdp.on('Network.requestWillBeSent', e => { urls[e.requestId] = e.request.url; });
    cdp.on('Network.responseReceived', e => { types[e.requestId] = e.type; });
    cdp.on('Network.loadingFinished', e => { bytes[e.requestId] = e.encodedDataLength; });
    page.on('pageerror', e => errors.push(String(e).slice(0, 200)));
    let status = 0;
    try { const resp = await page.goto(cfg.base + job.path, { waitUntil: 'load', timeout: 30000 }); status = resp ? resp.status() : 0; }
    catch (e) { errors.push('goto: ' + String(e).slice(0, 200)); }
    await page.waitForTimeout(job.throttle ? 3000 : 300);
    if (job.inp) {
      const sel = 'input[type=search],[role=combobox],input[inputmode=numeric],input[type=text],input[type=number]';
      const inp = await page.$(sel);
      if (inp) { try { await inp.click(); await page.keyboard.type(job.inp_text || '5000', { delay: 120 });
        await page.keyboard.press('ArrowDown'); await page.keyboard.press('ArrowDown'); } catch (e) { errors.push('inp: ' + String(e).slice(0, 100)); }
        await page.waitForTimeout(1500); }
      else errors.push('inp: no input');
    }
    const m = await page.evaluate(MEASURE).catch(e => ({ error: String(e) }));
    Object.assign(m, await page.evaluate(VITALS_READ, AD_HOSTS).catch(e => ({ vitals_error: String(e).slice(0, 100) })));
    if (cfg.axe) {
      try { await page.addScriptTag({ path: cfg.axe });
        const ax = await page.evaluate(async () => (await axe.run(document, { resultTypes: ['violations'] })).violations
          .filter(v => ['serious', 'critical'].includes(v.impact)).map(v => ({ id: v.id, impact: v.impact, nodes: v.nodes.length })));
        m.axe = ax; } catch (e) { m.axe = 'error: ' + String(e).slice(0, 100); }
    } else m.axe = 'unavailable';
    let fp = 0, tp = 0, n = 0, img = 0, font = 0, lcpImg = 0; const hosts = new Set(); const origin = new URL(cfg.base).host;
    for (const id of Object.keys(bytes)) { const u = urls[id]; if (!u || u.startsWith('data:')) continue; n++;
      const h = new URL(u).host; if (h === origin) fp += bytes[id]; else { tp += bytes[id]; hosts.add(h); }
      if (types[id] === 'Image') img += bytes[id]; if (types[id] === 'Font') font += bytes[id];
      if (m.lcp_url && u === m.lcp_url) lcpImg = bytes[id]; }
    m.image_bytes_total = img; m.font_bytes = font; m.lcp_image_bytes = lcpImg;
    m.first_party = fp; m.third_party = tp; m.transfer = fp + tp; m.requests = n; m.third_party_hosts = [...hosts];
    m.requested_urls = Object.values(urls).filter(u => !u.startsWith('data:')).map(u => u.replace(cfg.base, ''));
    m.status = status; m.errors = errors;
    if (job.shot) await page.screenshot({ path: job.shot, fullPage: false });
    results.push(Object.assign({ path: job.path, width: job.width, scheme: job.scheme, kind: job.kind || 'layout' }, m));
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
    if res.get("third_party_before_paint"):
        f.append(f"L-15 third-party before first paint {res['third_party_before_paint'][:3]}")
    if a.hub and w == 390:
        if res.get("h1_lines", 0) > 3:
            f.append(f"L-03 h1 lines {res['h1_lines']} > 3")
        if res.get("search_bottom", 0) > 520:
            f.append(f"L-03 search bottom {res['search_bottom']} > 520")
        if res.get("first_h2_top", 0) > 760:
            f.append(f"L-03 first h2 top {res['first_h2_top']} > 760")
        if res["height"] > 7000:
            f.append(f"L-04 height {res['height']} > 7000")
    if w == 390 and res.get("footer_height", 0) > 480:  # L-04 is defined at 390 px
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
    ap.add_argument("--vitals", type=int, default=0, help="throttled loads per path (L-13), e.g. 3")
    ap.add_argument("--inp", action="store_true", help="one throttled typing run per path (INP proxy)")
    ap.add_argument("--after", help="write the plan 2.1 after.json schema here")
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
    vitals = {}
    if a.vitals:
        vjobs = [{"path": p, "width": 390, "height": 844, "scheme": "light", "shot": None, "throttle": True, "kind": "vitals"}
                 for p in a.paths for _ in range(a.vitals)]
        if a.inp:
            vjobs += [{"path": p, "width": 390, "height": 844, "scheme": "light", "shot": None, "throttle": True,
                       "kind": "inp", "inp": True} for p in a.paths]
        vres = run_jobs(a.base, vjobs, None)
        noisy = [p for p in a.paths if _noisy([r for r in vres if r["path"] == p and r["kind"] == "vitals"])]
        if noisy:  # plan 2.1: IQR/median > 20 % -> 5 more loads
            vres += run_jobs(a.base, [{"path": p, "width": 390, "height": 844, "scheme": "light", "shot": None,
                                       "throttle": True, "kind": "vitals"} for p in noisy for _ in range(5)], None)
        vitals = summarize_vitals(a.paths, vres)
        for p, v in vitals.items():
            fails = judge_vitals(v)
            v["fails"] = fails
            print(f"{'FAIL' if fails else 'ok  '} {p} vitals n={v['runs']} lcp={v['lcp_ms']}ms cls={v['cls']} tbt={v['tbt_ms']}ms "
                  f"inp={v['inp_ms']} iqr={v['lcp_iqr_ratio']} " + "; ".join(fails))
    failed = 0
    for r in results:
        r["fails"] = judge(r, a, baseline)
        flag = "FAIL" if r["fails"] else "ok  "
        failed += bool(r["fails"])
        print(f"{flag} {r['path']} {r['width']} {r['scheme']} fp={r['first_party']}B tp={r['third_party']}B h={r['height']} " + "; ".join(r["fails"]))
    if a.out:
        Path(a.out).write_text(json.dumps(results + [dict(v, kind="vitals_summary") for v in vitals.values()],
                                          ensure_ascii=False, indent=2), encoding="utf-8")
    if a.after:
        Path(a.after).write_text(json.dumps(after_rows(a.paths, results, vitals), ensure_ascii=False, indent=2), encoding="utf-8")
    vfail = sum(bool(v["fails"]) for v in vitals.values())
    print(f"check_mobile: {len(results) - failed}/{len(results)} pass" + (f", vitals {len(vitals) - vfail}/{len(vitals)} pass" if vitals else ""))
    return 1 if failed or vfail else 0


def _median(xs: list[float]) -> float:
    xs = sorted(xs)
    n = len(xs)
    if not n:
        return 0
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def _iqr_ratio(xs: list[float]) -> float:
    xs = sorted(xs)
    if len(xs) < 2:
        return 0.0
    q1, q3 = _median(xs[: len(xs) // 2]), _median(xs[(len(xs) + 1) // 2:])
    med = _median(xs)
    return round((q3 - q1) / med, 3) if med else 0.0


def _noisy(rows: list[dict]) -> bool:
    return len(rows) >= 3 and (_iqr_ratio([r.get("lcp_ms", 0) for r in rows]) > 0.2
                               or _iqr_ratio([r.get("tbt_ms", 0) for r in rows]) > 0.2 and _median([r.get("tbt_ms", 0) for r in rows]) > 50)


def summarize_vitals(paths: list[str], vres: list[dict]) -> dict[str, dict]:
    out = {}
    for p in paths:
        rows = [r for r in vres if r["path"] == p and r["kind"] == "vitals" and not r.get("error")]
        inp = [r for r in vres if r["path"] == p and r["kind"] == "inp"]
        if not rows:
            continue
        lcp = [r.get("lcp_ms", 0) for r in rows]
        med = _median(lcp)
        rep = min(rows, key=lambda r: abs(r.get("lcp_ms", 0) - med))
        out[p] = {
            "path": p, "runs": len(rows), "lcp_ms": round(med), "lcp_runs": lcp, "lcp_iqr_ratio": _iqr_ratio(lcp),
            "lcp_element": rep.get("lcp_element", ""), "lcp_url": rep.get("lcp_url", ""),
            "lcp_image_bytes": rep.get("lcp_image_bytes", 0), "fcp_ms": round(_median([r.get("fcp_ms", 0) for r in rows])),
            "cls": round(_median([r.get("cls", 0) for r in rows]), 4), "tbt_ms": round(_median([r.get("tbt_ms", 0) for r in rows])),
            "tbt_iqr_ratio": _iqr_ratio([r.get("tbt_ms", 0) for r in rows]),
            "inp_ms": (inp[0].get("event_max_ms") if inp and not any(e.startswith("inp:") for e in inp[0].get("errors", [])) else None),
            "third_party_before_paint": sorted({h for r in rows for h in r.get("third_party_before_paint", [])}),
        }
    return out


def judge_vitals(v: dict) -> list[str]:
    f = []
    if v["lcp_ms"] > 2500:
        f.append(f"L-13 LCP {v['lcp_ms']} > 2500")
    if v["cls"] > 0.1:
        f.append(f"L-13 CLS {v['cls']} > 0.1")
    if v["tbt_ms"] > 200:
        f.append(f"L-13 TBT {v['tbt_ms']} > 200")
    if v["inp_ms"] is not None and v["inp_ms"] > 200:
        f.append(f"L-13 INP {v['inp_ms']} > 200")
    if v["third_party_before_paint"]:
        f.append(f"L-15 third-party before first paint {v['third_party_before_paint'][:3]}")
    return f


def after_rows(paths: list[str], results: list[dict], vitals: dict[str, dict]) -> list[dict]:
    """Plan 2.1 after.json schema; bytes and layout from the unthrottled 390 light load."""
    rows = []
    for p in paths:
        base = next((r for r in results if r["path"] == p and r["width"] == 390 and r["scheme"] == "light"), None)
        if not base:
            continue
        v = vitals.get(p, {})
        desk = next((r for r in results if r["path"] == p and r["width"] == 1280), None)
        rows.append({
            "path": p, "width": 390, "transfer": base["transfer"], "first_party": base["first_party"],
            "third_party": base["third_party"], "third_party_hosts": base["third_party_hosts"], "requests": base["requests"],
            "render_blocking": base["render_blocking"], "lcp_ms": v.get("lcp_ms"), "lcp_element": v.get("lcp_element"),
            "lcp_image_bytes": v.get("lcp_image_bytes", base.get("lcp_image_bytes", 0)),
            "image_bytes_total": base.get("image_bytes_total", 0), "font_bytes": base.get("font_bytes", 0),
            "dom_nodes": base["dom_nodes"], "cls": v.get("cls"), "tbt_ms": v.get("tbt_ms"), "inp_ms": v.get("inp_ms"),
            "height_390": base["height"],
            "desktop_1280_lcp_ms": desk.get("lcp_ms") if desk else None,
            "desktop_1280_cls_details_open": desk.get("cls") if desk else None,
            "vitals_runs": v.get("runs", 0), "lcp_iqr_ratio": v.get("lcp_iqr_ratio"),
            "third_party_before_paint": v.get("third_party_before_paint", base.get("third_party_before_paint", [])),
        })
    return rows


if __name__ == "__main__":
    sys.exit(main())
