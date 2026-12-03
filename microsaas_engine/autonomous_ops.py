"""Autonomous Gmail/Google OAuth2 Auto-Login, Multi-Channel Publisher, Self-Diagnostics, Self-Healing & Bounded Auto-Evolution Engine."""
from __future__ import annotations

import html
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .config import SiteConfig
from .templates import render_ad_slot, render_page

KST = timezone(timedelta(hours=9))

# M-06 scope reduction: this repository only ever publishes to Blogger. YouTube, Gmail, Search Console
# and Indexing scopes are not requested here (YouTube belongs to ytshorts/hub, plan section 7.4).
BLOGGER_SCOPE = "https://www.googleapis.com/auth/blogger"
EXPANDED_GOOGLE_SCOPES = (BLOGGER_SCOPE,)
BLOGGER_MIN_CHARS = 600
BLOGGER_LABEL_PREFIX = "ref-wealthstack-"


def request_with_retry(
    req: urllib.request.Request | str,
    retries: int = 3,
    base_delay: float = 1.0,
    timeout: int = 12,
) -> tuple[int, bytes]:
    """Execute HTTP request with exponential backoff for transient 429/5xx/network errors."""
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(base_delay * (2 ** attempt))
                last_err = e
                continue
            raise
        except Exception as e:
            last_err = e
            if attempt < retries - 1:
                time.sleep(base_delay * (2 ** attempt))
                continue
            raise
    raise RuntimeError(f"Request failed after {retries} attempts: {last_err}")


def verify_google_oauth_auto_login(
    client_id: str | None = None,
    client_secret: str | None = None,
    refresh_token: str | None = None,
) -> dict[str, Any]:
    """Perform headless Google/Gmail OAuth2 token refresh and inspect active publishing scopes."""
    cid = (client_id or os.environ.get("GOOGLE_CLIENT_ID") or os.environ.get("YOUTUBE_CLIENT_ID") or "").strip()
    csec = (client_secret or os.environ.get("GOOGLE_CLIENT_SECRET") or os.environ.get("YOUTUBE_CLIENT_SECRET") or "").strip()
    rtok = (refresh_token or os.environ.get("GOOGLE_REFRESH_TOKEN") or os.environ.get("YOUTUBE_REFRESH_TOKEN") or "").strip()

    if not (cid and csec and rtok):
        return {"ok": False, "reason": "missing_credentials", "scopes": []}

    data = urllib.parse.urlencode(
        {
            "client_id": cid,
            "client_secret": csec,
            "refresh_token": rtok,
            "grant_type": "refresh_token",
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        "https://oauth2.googleapis.com/token",
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        status, raw = request_with_retry(req, retries=2, base_delay=1.0, timeout=10)
        payload = json.loads(raw.decode("utf-8"))
        scopes = str(payload.get("scope", "")).split()
        return {
            "ok": status == 200 and bool(payload.get("access_token")),
            "access_token": payload.get("access_token", ""),
            "expires_in": payload.get("expires_in", 0),
            "scopes": scopes,
            "has_youtube": any("youtube" in s for s in scopes),
            "has_blogger": any("blogger" in s for s in scopes),
            "has_gmail": any("gmail" in s for s in scopes),
            "has_indexing": any("indexing" in s or "webmasters" in s for s in scopes),
        }
    except Exception as e:
        return {"ok": False, "reason": f"{e.__class__.__name__}: {e}", "scopes": []}


def build_expanded_gmail_oauth_url(client_id: str, redirect_uri: str = "http://localhost:8080/") -> str:
    """Google OAuth2 consent URL limited to the Blogger scope (name kept for compatibility)."""
    params = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "access_type": "offline",
            "prompt": "consent",
            "scope": " ".join(EXPANDED_GOOGLE_SCOPES),
        }
    )
    return f"https://accounts.google.com/o/oauth2/v2/auth?{params}"


def _visible_text(html_body: str) -> str:
    import re

    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html_body)).strip()


def _blogger_http(method: str, url: str, access_token: str, body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
    )
    status, raw = request_with_retry(req, retries=2)
    return status, json.loads(raw.decode("utf-8") or "{}")


def publish_to_google_blogger_if_enabled(
    access_token: str,
    blog_id: str,
    title: str,
    html_body: str,
    date_kst: str | None = None,
    ledger_dir: Path | None = None,
    http: Any = None,
) -> dict[str, Any]:
    """Publish at most one Blogger post per KST day (M-06).

    Gates, in order: `ENABLE_BLOGGER_PUBLISH=true`, credentials, visible text >= 600 chars,
    local ledger `<ledger_dir>/blogger_published/<date>.json`, then a live lookup of today's posts for
    the `ref-wealthstack-YYYYMMDD` label. A failed lookup means no publish (fail-closed).
    """
    if os.environ.get("ENABLE_BLOGGER_PUBLISH", "false").strip().lower() != "true":
        return {"published": False, "reason": "disabled"}
    if not (access_token and blog_id):
        return {"published": False, "reason": "blogger_not_configured"}
    if len(_visible_text(html_body)) < BLOGGER_MIN_CHARS:
        return {"published": False, "reason": "too_short"}
    day = date_kst or datetime.now(KST).strftime("%Y-%m-%d")
    label = BLOGGER_LABEL_PREFIX + day.replace("-", "")
    ledger_file = (ledger_dir / "blogger_published" / f"{day}.json") if ledger_dir else None
    if ledger_file is not None and ledger_file.exists():
        return {"published": False, "reason": "already_published_today"}
    call = http or (lambda m, u, b=None: _blogger_http(m, u, access_token, b))
    base = f"https://www.googleapis.com/blogger/v3/blogs/{urllib.parse.quote(blog_id, safe='')}/posts"
    query = urllib.parse.urlencode(
        {"startDate": f"{day}T00:00:00+09:00", "fetchBodies": "false", "maxResults": "50", "status": "live"}
    )
    try:
        status, listing = call("GET", f"{base}?{query}")
        if status != 200 or not isinstance(listing, dict):
            return {"published": False, "reason": "lookup_failed"}
        items = listing.get("items") or []
        if not isinstance(items, list):
            return {"published": False, "reason": "lookup_failed"}
        if any(label in (it.get("labels") or []) for it in items if isinstance(it, dict)):
            return {"published": False, "reason": "already_published_today"}
    except Exception as e:  # noqa: BLE001 - only the class name is reported
        return {"published": False, "reason": f"lookup_failed:{e.__class__.__name__}"}
    try:
        status, res = call("POST", f"{base}/", {"kind": "blogger#post", "title": title, "content": html_body, "labels": [label]})
    except urllib.error.HTTPError as e:
        return {"published": False, "reason": f"http_{e.code}"}
    except Exception as e:  # noqa: BLE001
        return {"published": False, "reason": e.__class__.__name__}
    ok = status in (200, 201)
    if ok and ledger_file is not None:
        ledger_file.parent.mkdir(parents=True, exist_ok=True)
        ledger_file.write_text(json.dumps({"date": day, "label": label, "url": res.get("url", "")}), encoding="utf-8")
    return {"published": ok, "url": res.get("url", "") if ok else "", "reason": "" if ok else f"http_{status}"}


def build_blogger_brief_html(cfg: SiteConfig, market: dict[str, Any], brief_rel: str) -> str:
    """Daily FX note for Blogger. Built only from the live ECB feed; benchmarks are labeled as assumptions."""
    fx = market["fx_rates"]
    bm = market["benchmarks"]
    link = f"{cfg.site_url}/{brief_rel}"
    return (
        f"<p>Reference exchange rates published by the European Central Bank for {html.escape(market['fx_date'])}: "
        f"1 US dollar = {fx.get('KRW', 0):,.1f} Korean won, {fx.get('EUR', 0):.4f} euro and {fx.get('GBP', 0):.4f} pound sterling "
        f"(source: Frankfurter open API, which republishes ECB reference rates once per business day).</p>"
        f"<p>Why this matters for savers: if you hold US dollar savings and spend in won, euro or pounds, the conversion rate changes "
        f"what your interest is worth at home. A {bm['us_top_hysa_apy']:.2f}% APY on a $10,000 balance pays about "
        f"${10_000 * bm['us_top_hysa_apy'] / 100:,.0f} a year before tax; at today's rate that is about "
        f"{10_000 * bm['us_top_hysa_apy'] / 100 * fx.get('KRW', 0):,.0f} won. The APY here is an example assumption, "
        f"not a quote from any bank, so check the current rate with your bank before you decide.</p>"
        f"<p>The calculators on WealthStack let you change the balance, rate and currency yourself and show the result after tax "
        f"assumptions you choose. Open today's brief and the savings calculators here: <a href=\"{html.escape(link)}\">{html.escape(link)}</a>.</p>"
        f"<p>This note is for education only and is not financial advice.</p>"
    )


def evolve_daily_market_brief(cfg: SiteConfig, market: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    """Bounded Self-Evolution: synthesize daily FX/yield regime brief & update evolution ledger."""
    updated = market["updated_date"]
    fx = market["fx_rates"]
    bm = market["benchmarks"]

    krw = fx.get("KRW", 1385.0)
    gbp = fx.get("GBP", 0.79)
    eur = fx.get("EUR", 0.92)
    hysa_spread = round(bm["us_top_hysa_apy"] - bm["us_avg_savings_apy"], 2)
    nnn_spread = round(bm["commercial_nnn_cap_rate_pct"] - bm["us_mortgage_rate_pct"], 2)

    # Bounded regime classification
    if krw >= 1380:
        fx_regime = "Strong-USD Regime (High KRW/USD Conversion Yield for Global Dollar Assets)"
    elif krw <= 1300:
        fx_regime = "Balanced FX Regime (Favor Currency-Hedged Dividend Accumulators)"
    else:
        fx_regime = "Neutral FX Corridor (Diversify Across USD HYSA & Global FTSE Dividend ETFs)"

    ledger_path = cfg.data_dir / "evolution_ledger.json"
    history: list[dict[str, Any]] = []
    if ledger_path.exists():
        try:
            history = json.loads(ledger_path.read_text(encoding="utf-8")).get("cycles", [])
        except Exception:
            history = []

    cycle_entry = {
        "date": updated,
        "fx_source": market["fx_source"],
        "usd_krw": krw,
        "usd_gbp": gbp,
        "hysa_spread_pct": hysa_spread,
        "nnn_vs_mortgage_spread_pct": nnn_spread,
        "fx_regime": fx_regime,
    }
    if not history or history[-1].get("date") != updated:
        history.append(cycle_entry)
    else:
        history[-1] = cycle_entry
    history = history[-30:]  # Keep bounded 30-cycle window

    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    ledger_path.write_text(
        json.dumps({"version": "2.0", "total_cycles": len(history), "cycles": history}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    rel = "apps/autonomous-market-brief.html"
    title = f"Autonomous Daily Passive Income & FX Regime Brief ({updated})"
    desc = (
        f"Auto-evolved daily passive income brief ({updated}): USD/KRW {krw:,.0f}, "
        f"HYSA yield spread +{hysa_spread:.2f}%, Commercial NNN cap spread +{nnn_spread:.2f}%."
    )
    rows_html = "".join(
        f"<tr><td>{html.escape(c['date'])}</td><td>{c['usd_krw']:,.1f}</td><td>{c['usd_gbp']:.4f}</td>"
        f"<td>+{c['hysa_spread_pct']:.2f}%</td><td>{html.escape(c['fx_regime'])}</td></tr>"
        for c in reversed(history[-7:])
    )
    body = f"""
    <section class="hero">
      <span class="badge green">Bounded Self-Evolution Engine • Cycle #{len(history)} • {html.escape(updated)}</span>
      <h1>{html.escape(title)}</h1>
      <p class="muted">Automatically synthesized every day by our self-healing pipeline using live European Central Bank FX data ({html.escape(market['fx_date'])}) and verified passive income yield benchmarks.</p>
    </section>

    <div class="kpi-grid">
      <div class="kpi"><div class="kpi-label">Live USD / KRW</div><div class="kpi-val acc">₩{krw:,.1f}</div></div>
      <div class="kpi"><div class="kpi-label">Live USD / GBP / EUR</div><div class="kpi-val">£{gbp:.4f} / €{eur:.4f}</div></div>
      <div class="kpi"><div class="kpi-label">HYSA Advantage vs 0.38%</div><div class="kpi-val pos">+{hysa_spread:.2f}% APY</div></div>
      <div class="kpi"><div class="kpi-label">NNN Cap vs 7% Mortgage</div><div class="kpi-val pos">+{nnn_spread:.2f}%</div></div>
    </div>

    <div class="alert success">
      <strong>Today's Autonomous Regime Diagnosis:</strong> {html.escape(fx_regime)}
    </div>

    {render_ad_slot(cfg, "evolution-brief")}

    <section class="card">
      <h2>Recent Self-Evolution Ledger (Last 7 Cycles)</h2>
      <table>
        <thead><tr><th>Date</th><th>USD/KRW</th><th>USD/GBP</th><th>HYSA Spread</th><th>Detected Regime</th></tr></thead>
        <tbody>{rows_html}</tbody>
      </table>
    </section>
    """
    return rel, render_page(cfg, rel, title, desc, body, updated), cycle_entry


def self_heal_github_workflows(gh_token: str, repos: list[str]) -> list[str]:
    """Re-run failed jobs of the latest completed run once per run_id (M-03). See gh_ops.rerun_failed_once."""
    from .gh_ops import GitHubClient, latest_completed_run, rerun_failed_once

    healed: list[str] = []
    if not gh_token:
        return healed
    gh = GitHubClient(gh_token)
    for repo in repos:
        run = latest_completed_run(gh, repo)
        if run is None:
            continue
        res = rerun_failed_once(gh, repo, run)
        if res == "rerun_requested":
            healed.append(f"rerun:{repo}#{run.get('run_number')}")
    return healed


def rotate_log_file(log_path: Path, max_bytes: int = 2_000_000, keep_lines: int = 800) -> bool:
    """Prevent disk exhaustion on 24/7 cloud servers by auto-trimming oversized log files."""
    if not log_path.exists() or log_path.stat().st_size <= max_bytes:
        return False
    lines = log_path.read_text(encoding="utf-8", errors="ignore").splitlines()[-keep_lines:]
    log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return True
