"""Main pipeline: fetch -> build pages -> index policy -> content-hash lastmod -> sitemap -> audit (M-08, R-01~05, R-16)."""
from __future__ import annotations

import hashlib
import html as html_lib
import json
import os
import re
import shutil
import urllib.request
import xml.etree.ElementTree as ET  # noqa: S405 - parses our own sitemap
from datetime import datetime, timezone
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
from .index_policy import GscPrefixError, apply, decide, load_gsc, update_deprecated
from .pseo_pages import (
    build_core_pages,
    build_section_hubs,
    build_dividend_pages,
    build_hysa_pages,
    build_pod_pages,
    build_property_pages,
    build_saas_pages,
)
from .seo_auditor import audit_dist
from .templates import DATE_PLACEHOLDER, assets, base_path, canonical_url, page_url


def _write_file(base: Path, rel: str, content: str) -> None:
    target = base / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def live_sitemap_lastmods(cfg: SiteConfig) -> dict[str, str]:
    """R-16 cache miss: previous lastmod per page from the live sitemap.xml.

    ``LIVE_SITEMAP_FILE`` (a local fixture) wins; DRY_RUN never touches the network and returns {} without it.
    Any fetch or parse error returns {} (those pages fall back to today)."""
    src = os.environ.get("LIVE_SITEMAP_FILE", "").strip()
    try:
        if src:
            text = Path(src).read_text(encoding="utf-8")
        elif cfg.dry_run:
            return {}
        else:
            with urllib.request.urlopen(cfg.site_url.rstrip("/") + "/sitemap.xml", timeout=10) as resp:  # noqa: S310
                text = resp.read().decode("utf-8", "replace")
        root = ET.fromstring(text)
    except (OSError, ValueError, ET.ParseError):
        return {}
    ns = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
    prefix = cfg.site_url.rstrip("/") + "/"
    out: dict[str, str] = {}
    for url in root.iter(f"{ns}url"):
        loc = (url.findtext(f"{ns}loc") or "").strip()
        lm = (url.findtext(f"{ns}lastmod") or "").strip()[:10]
        if loc.startswith(prefix) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", lm):
            rel = loc[len(prefix):] or "index.html"
            out[rel + "index.html" if rel.endswith("/") else rel] = lm
    return out


def hashes_path(cfg: SiteConfig) -> Path:
    env = os.environ.get("PAGE_HASHES_PATH", "").strip()
    return Path(env) if env else cfg.data_dir / "page_hashes.json"


APPS = [
    ("apps/clutch-driving-instructor.html", "Clutch", "Lessons and learners for instructors"),
    ("apps/commercial-nnn-analyzer.html", "PropYield", "Rental vs NNN lease cash flow"),
    ("apps/passive-income-planner.html", "DiviFlow", "Savings and dividend income goals"),
    ("apps/public-domain-pod-studio.html", "PD-POD Studio", "Print files from public-domain works"),
    ("apps/autonomous-market-brief.html", "Dollar rates", "Dollar exchange rates and what they mean"),
]


def run_pipeline(cfg: SiteConfig | None = None) -> dict[str, Any]:
    cfg = cfg or load_config()
    market = fetch_live_market_data(cfg.data_dir, dry_run=cfg.dry_run)
    today = datetime.now(timezone.utc).date()

    if cfg.dist_dir.exists():
        shutil.rmtree(cfg.dist_dir)
    cfg.dist_dir.mkdir(parents=True, exist_ok=True)

    pages: dict[str, str] = {}
    titles: dict[str, str] = {}

    # 1. four browser apps + the exchange-rate note
    for rel, html_doc in build_all_micro_apps(cfg, market):
        pages[rel] = html_doc
    brief_rel, brief_doc, evolution_entry = evolve_daily_market_brief(cfg, market)
    pages[brief_rel] = brief_doc

    # 2. five page families, their section hubs and the apps hub (M-08)
    families = {
        "hysa": build_hysa_pages(cfg, market),
        "dividend": build_dividend_pages(cfg, market),
        "property": build_property_pages(cfg, market),
        "pod": build_pod_pages(cfg, market),
        "saas": build_saas_pages(cfg, market),
    }
    for group in families.values():
        for rel, title, html_doc in group:
            pages[rel] = html_doc
            titles[rel] = title
    for rel, html_doc in build_section_hubs(cfg, market, families, APPS):
        pages[rel] = html_doc

    # 3. home and legal pages
    for rel, html_doc in build_core_pages(cfg, market, families["hysa"], families["dividend"], families["property"],
                                          families["pod"], families["saas"]):
        pages[rel] = html_doc

    # 4. index policy (R-01~03, R-07), content-hash lastmod (R-16), sitemap (R-05)
    try:
        gsc = load_gsc(cfg.data_dir, cfg.site_url)
    except GscPrefixError:
        gsc = None  # R-02: build canonical-only, the audit below reports the CSV and fails the run
    policy = decide(pages, gsc, standalone=cfg.is_standalone)
    pages = apply(pages, policy, lambda rel: canonical_url(cfg, rel))

    hp = hashes_path(cfg)
    old: dict[str, dict[str, str]] = {}
    if hp.exists():
        try:
            old = json.loads(hp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            old = {}
    cache_miss = not old
    live = live_sitemap_lastmods(cfg) if cache_miss else {}
    new: dict[str, dict[str, str]] = {}
    changed: list[str] = []
    for rel, doc in sorted(pages.items()):
        h = hashlib.sha256(doc.encode("utf-8")).hexdigest()[:16]
        prev = old.get(rel)
        if cache_miss:
            lastmod = live.get(rel, today.isoformat())  # R-16: no hash history, keep the live sitemap date
        else:
            lastmod = prev["lastmod"] if prev and prev.get("hash") == h else today.isoformat()
        if not cache_miss and (not prev or prev.get("hash") != h) and policy.decisions[rel].status == "index":
            changed.append(canonical_url(cfg, rel))
        new[rel] = {"hash": h, "lastmod": lastmod}
        _write_file(cfg.dist_dir, rel, doc.replace(DATE_PLACEHOLDER, lastmod))
    hp.parent.mkdir(parents=True, exist_ok=True)
    hp.write_text(json.dumps(new, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    for rel, data in assets().items():
        target = cfg.dist_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    indexed = sorted(r for r, d in policy.decisions.items() if d.status == "index") if cfg.is_standalone else []
    noindexed = sorted(r for r, d in policy.decisions.items() if d.status == "noindex") if cfg.is_standalone else []
    url_entries = [f"  <url><loc>{html_lib.escape(canonical_url(cfg, r))}</loc><lastmod>{new[r]['lastmod']}</lastmod></url>"
                   for r in indexed]
    sitemap_head = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    _write_file(cfg.dist_dir, "sitemap.xml", sitemap_head + "\n".join(url_entries) + ("\n" if url_entries else "") + "</urlset>\n")
    dep = update_deprecated(cfg.data_dir / "deprecated_until.json", noindexed, today)
    _write_file(cfg.dist_dir, "sitemap-deprecated.xml", sitemap_head + "\n".join(
        f"  <url><loc>{html_lib.escape(canonical_url(cfg, r))}</loc><lastmod>{new[r]['lastmod']}</lastmod></url>" for r in sorted(dep)
    ) + ("\n" if dep else "") + "</urlset>\n")
    updated = market["updated_date"]
    _write_file(cfg.dist_dir, "robots.txt", f"User-agent: *\nAllow: /\n\nSitemap: {cfg.site_url}/sitemap.xml\n")
    bp = base_path(cfg)
    search_rows = [{"t": titles.get(r, ""), "u": page_url(cfg, r), "c": "WealthStack", "site": "microsaas", "lang": "en"}
                   for r in indexed if r in titles]
    if cfg.is_standalone:
        for rel, name, _ in APPS:
            search_rows.append({"t": name, "u": page_url(cfg, rel), "c": "WealthStack", "site": "microsaas", "lang": "en"})
    _write_file(cfg.dist_dir, "search-index.json", json.dumps(search_rows, ensure_ascii=False, separators=(",", ":")))
    llms = [
        "# WealthStack",
        "> Savings, dividend, rental and subscription calculators in English, with browser apps that keep data on the device.",
        "> A FinToolLab service. Figures use example assumptions unless a source and date are shown.",
        "",
        "## Sections",
        *[f"- [{lbl}]({cfg.site_url}/{slug}/)" for slug, lbl in (("hysa", "Savings interest"), ("dividend", "Dividend income"),
                                                                 ("property", "Rental vs NNN lease"), ("saas", "SaaS subscribers"),
                                                                 ("pod", "Public-domain status guides"), ("apps", "Browser apps"))],
        "",
        "## Apps",
        *[f"- [{name}]({cfg.site_url}/{rel}): {d}" for rel, name, d in APPS],
        "",
        "## Related sites",
        f"- [FinToolLab Korean finance calculators]({cfg.kr_hub_url})",
    ]
    _write_file(cfg.dist_dir, "llms.txt", "\n".join(llms) + "\n")
    _write_file(cfg.dist_dir, "ads.txt", f"google.com, {cfg.adsense_pub_id}, DIRECT, f08c47fec0942fa0\n")
    _write_file(
        cfg.dist_dir,
        "manifest.json",
        json.dumps({"name": "WealthStack", "short_name": "WealthStack", "start_url": f"{bp}/",
                    "display": "standalone", "background_color": "#ffffff", "theme_color": "#ffffff"}, indent=2),
    )
    _write_file(cfg.dist_dir, ".nojekyll", "")
    summary_md = policy.markdown()
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a", encoding="utf-8") as fh:
            fh.write(summary_md)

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
        "index_policy": policy.counts(),
        "changed_index_urls": len(changed),  # 0 on a hash-cache miss (R-16: no IndexNow that run)
        "hash_cache_miss": cache_miss,
        "live_sitemap_lastmods": len(live),
    }
    if audit["status"] != "PASS":
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        sys.exit(1)
    return summary
