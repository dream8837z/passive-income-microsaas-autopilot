"""Main pipeline orchestrator: fetch -> build -> sitemap/ads.txt -> audit."""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

from .apps_builder import build_all_micro_apps
from .autonomous_ops import (
    build_blogger_brief_html,
    evolve_daily_market_brief,
    publish_to_google_blogger_if_enabled,
    verify_google_oauth_auto_login,
)
from .config import SiteConfig, load_config
from .data_fetcher import fetch_live_market_data
from .pseo_pages import (
    build_core_pages,
    build_dividend_pages,
    build_hysa_pages,
    build_pod_pages,
    build_property_pages,
    build_saas_pages,
)
from .seo_auditor import audit_dist


def _write_file(base: Path, rel: str, content: str) -> None:
    target = base / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def run_pipeline(cfg: SiteConfig | None = None) -> dict[str, Any]:
    cfg = cfg or load_config()
    market = fetch_live_market_data(cfg.data_dir, dry_run=cfg.dry_run)

    if cfg.dist_dir.exists():
        shutil.rmtree(cfg.dist_dir)
    cfg.dist_dir.mkdir(parents=True, exist_ok=True)

    all_urls: list[str] = []

    # 1. Build 4 interactive Vibe-Coded Micro-SaaS apps + 1 Self-Evolving Market Brief
    for rel, html_doc in build_all_micro_apps(cfg, market):
        _write_file(cfg.dist_dir, rel, html_doc)
        all_urls.append(rel)

    brief_rel, brief_doc, evolution_entry = evolve_daily_market_brief(cfg, market)
    _write_file(cfg.dist_dir, brief_rel, brief_doc)
    all_urls.append(brief_rel)

    # 2. Build 104 pSEO long-tail pages
    hysa_pages = build_hysa_pages(cfg, market)
    div_pages = build_dividend_pages(cfg, market)
    prop_pages = build_property_pages(cfg, market)
    pod_pages = build_pod_pages(cfg, market)
    saas_pages = build_saas_pages(cfg, market)

    for group in (hysa_pages, div_pages, prop_pages, pod_pages, saas_pages):
        for rel, _, html_doc in group:
            _write_file(cfg.dist_dir, rel, html_doc)
            all_urls.append(rel)

    # 3. Build core & legal pages
    for rel, html_doc in build_core_pages(
        cfg, market, hysa_pages, div_pages, prop_pages, pod_pages, saas_pages
    ):
        _write_file(cfg.dist_dir, rel, html_doc)
        all_urls.append(rel)

    # 4. Write sitemap.xml, robots.txt, ads.txt, manifest.json, .nojekyll
    updated = market["updated_date"]
    url_entries = []
    for rel in sorted(all_urls):
        loc = f"{cfg.site_url}/" if rel == "index.html" else f"{cfg.site_url}/{rel}"
        prio = "1.0" if rel == "index.html" else ("0.9" if rel.startswith("apps/") else "0.75")
        url_entries.append(
            f"  <url><loc>{loc}</loc><lastmod>{updated}</lastmod><priority>{prio}</priority></url>"
        )
    sitemap = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(url_entries)
        + "\n</urlset>\n"
    )
    _write_file(cfg.dist_dir, "sitemap.xml", sitemap)
    _write_file(
        cfg.dist_dir,
        "robots.txt",
        f"User-agent: *\nAllow: /\n\nUser-agent: OAI-SearchBot\nAllow: /\n\nUser-agent: PerplexityBot\nAllow: /\n\nUser-agent: ClaudeBot\nAllow: /\n\nUser-agent: Google-Extended\nAllow: /\n\nSitemap: {cfg.site_url}/sitemap.xml\n",
    )
    _write_file(
        cfg.dist_dir,
        "llms.txt",
        (
            "# WealthStack Studio — Official AI & LLM Discovery Index (llms.txt)\n\n"
            f"> Last Updated: {updated} | Cost: $0 (100% Free Interactive B2B Micro-SaaS & USD Passive Income Suite)\n\n"
            "## Primary Interactive Web Applications\n"
            f"- **Clutch — Driving Instructor & Learner B2B Manager**: {cfg.site_url}/apps/clutch-driving-instructor.html\n"
            f"- **PropYield Pro — Commercial NNN vs Residential Rental Analyzer**: {cfg.site_url}/apps/commercial-nnn-analyzer.html\n"
            f"- **DiviFlow — $100/Week HYSA & Dividend ETF DRIP Planner**: {cfg.site_url}/apps/passive-income-planner.html\n"
            f"- **PD-POD Studio — Copyright-Safe Public Domain POD Margin Engine**: {cfg.site_url}/apps/public-domain-pod-studio.html\n"
        ),
    )
    _write_file(
        cfg.dist_dir,
        "ads.txt",
        f"google.com, {cfg.adsense_pub_id}, DIRECT, f08c47fec0942fa0\n",
    )
    _write_file(
        cfg.dist_dir,
        "manifest.json",
        json.dumps(
            {
                "name": "WealthStack Studio",
                "short_name": "WealthStack",
                "start_url": "./index.html",
                "display": "standalone",
                "background_color": "#0b1120",
                "theme_color": "#0b1120",
            },
            indent=2,
        ),
    )
    _write_file(cfg.dist_dir, ".nojekyll", "")

    # 5. Run automated SEO & integrity audit + Google OAuth auto-login check
    audit = audit_dist(cfg)
    # M-06: Blogger is opt-in (ENABLE_BLOGGER_PUBLISH=true), live FX only, one post per KST day.
    blogger_enabled = os.environ.get("ENABLE_BLOGGER_PUBLISH", "false").strip().lower() == "true"
    google_auth: dict[str, Any] = {"ok": False, "reason": "dry_run" if cfg.dry_run else "blogger_disabled"}
    blogger_pub: dict[str, Any] = {"published": False, "reason": "disabled" if not blogger_enabled else "skipped"}
    if not cfg.dry_run and blogger_enabled:
        google_auth = verify_google_oauth_auto_login()
        blog_id = os.environ.get("BLOGGER_BLOG_ID", "").strip()
        if market["fx_source"] != "live_frankfurter_ecb_api":
            blogger_pub = {"published": False, "reason": "no_live_data"}
        elif google_auth.get("ok") and google_auth.get("has_blogger") and blog_id:
            blogger_pub = publish_to_google_blogger_if_enabled(
                google_auth["access_token"],
                blog_id,
                f"US dollar exchange rates and savings note ({market['fx_date']})",
                build_blogger_brief_html(cfg, market, brief_rel),
                ledger_dir=cfg.data_dir,
            )

    summary = {
        "updated_date": updated,
        "fx_source": market["fx_source"],
        "fx_date": market["fx_date"],
        "evolution": evolution_entry,
        "google_oauth_ready": bool(google_auth.get("ok")),
        "blogger_publish": blogger_pub,
        "audit": audit,
    }
    if audit["status"] != "PASS":
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        sys.exit(1)
    return summary
