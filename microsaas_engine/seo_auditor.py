"""SEO and integrity audit of dist/ (titles, descriptions, links, index policy, sitemap, ad code; R-05, R-07, L-10, L-17)."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .config import SiteConfig
from .index_policy import FAMILIES, FAMILY_VARIANTS, MAX_INDEX, GscPrefixError, load_gsc
from .templates import DATE_PLACEHOLDER, base_path

SM = "{http://www.sitemaps.org/schemas/sitemap/0.9}loc"


def _sitemap_locs(path: Path) -> set[str]:
    try:
        return {e.text or "" for e in ET.parse(path).iter(SM)}
    except (ET.ParseError, OSError):
        return set()


def audit_dist(cfg: SiteConfig) -> dict[str, Any]:
    dist = cfg.dist_dir
    bp = base_path(cfg)
    html_files = sorted(dist.rglob("*.html"))
    errors: list[str] = []
    warnings: list[str] = []

    if len(html_files) < 100:
        errors.append(f"Expected >= 100 HTML pages, found {len(html_files)}")
    for required in ("sitemap.xml", "sitemap-deprecated.xml", "robots.txt", "ads.txt", "manifest.json", "llms.txt", "search-index.json"):
        if not (dist / required).exists():
            errors.append(f"Missing required root file: {required}")
    sitemap = _sitemap_locs(dist / "sitemap.xml")
    deprecated = _sitemap_locs(dist / "sitemap-deprecated.xml")

    # R-02: a GSC CSV row outside this site's prefix fails the audit
    try:
        load_gsc(cfg.data_dir, cfg.site_url)
    except GscPrefixError as exc:
        errors.append(f"data/gsc_pages_microsaas.csv: {exc} (R-02)")

    seen_titles: set[str] = set()
    index_count = 0
    by_dir: dict[str, dict[str, int]] = {}
    for f in html_files:
        content = f.read_text(encoding="utf-8")
        rel = f.relative_to(dist).as_posix()

        m_title = re.search(r"<title>(.*?)</title>", content, re.S)
        if not m_title or len(m_title.group(1).strip()) < 10:
            errors.append(f"{rel}: missing or too short <title>")
        else:
            t = m_title.group(1).strip()
            if t in seen_titles:
                errors.append(f"{rel}: duplicate <title>: {t}")
            if len(t.replace("&amp;", "&")) > 60:
                errors.append(f"{rel}: title over 60 characters (L-10)")
            seen_titles.add(t)
        m_desc = re.search(r'<meta name="description" content="([^"]*)">', content)
        if not m_desc:
            errors.append(f"{rel}: missing meta description")
        elif len(m_desc.group(1).replace("&amp;", "&").replace("&#x27;", "'").replace("&quot;", '"')) > 155:
            errors.append(f"{rel}: description over 155 characters (L-10)")
        m_canon = re.search(r'<link rel="canonical" href="([^"]+)">', content)
        m_robots = re.search(r'<meta name="robots" content="([^"]+)">', content)
        if not m_canon or not m_robots:
            errors.append(f"{rel}: missing canonical or robots meta")
            continue
        canon, robots = m_canon.group(1), m_robots.group(1)
        self_url = cfg.site_url + "/" + ("" if rel == "index.html" else rel.removesuffix("index.html"))
        noindex = "noindex" in robots
        foreign = canon != self_url
        if noindex and foreign:
            errors.append(f"{rel}: noindex together with a foreign canonical (R-01)")
        is_index = not noindex and not foreign
        index_count += is_index
        d = rel.split("/", 1)[0] if "/" in rel else ""
        by_dir.setdefault(d, {"index": 0, "noindex": 0, "canonical": 0})[
            "index" if is_index else ("canonical" if foreign else "noindex")] += 1
        if is_index and d in FAMILIES and rel != f"{d}/index.html":
            by_dir[d]["variants"] = by_dir[d].get("variants", 0) + 1
        if is_index != (self_url in sitemap):
            errors.append(f"{rel}: sitemap membership disagrees with robots/canonical (R-05)")
        if foreign and self_url in deprecated:
            errors.append(f"{rel}: canonical variant listed in sitemap-deprecated.xml (R-05)")
        if not is_index and ("googlesyndication" in content or "adsbygoogle" in content):
            errors.append(f"{rel}: ad code on a noindex or canonical page (R-07)")
        if is_index and cfg.adsense_client_id and cfg.adsense_client_id not in content:
            errors.append(f"{rel}: missing AdSense client id")
        if DATE_PLACEHOLDER in content:
            errors.append(f"{rel}: dateModified placeholder left in JSON-LD")
        if '"FAQPage"' in content:
            errors.append(f"{rel}: FAQPage schema (R-14)")

        for href in re.findall(r'(?:href|src)="([^"]+)"', content):
            if href.startswith(("http://", "https://", "#", "mailto:", "javascript:", "data:")):
                continue
            path = urlparse(href).path
            if path.startswith("/"):
                if not path.startswith(bp + "/"):
                    continue  # another site on the same origin (hub, pseo, devtool)
                target = dist / path[len(bp) + 1:]
            else:
                target = (f.parent / path).resolve()
            if path.endswith("/"):
                target = target / "index.html"
            if not target.exists():
                errors.append(f"{rel}: broken internal link -> {href}")

    if index_count > MAX_INDEX:
        errors.append(f"index pages {index_count} > {MAX_INDEX} (L-17)")
    # R-03: microsaas family = hub 1 + variants 2 (GSC-exempt URLs may add more only when the CSV exists)
    gsc_present = (cfg.data_dir / "gsc_pages_microsaas.csv").exists()
    for fam in FAMILIES:
        c = by_dir.get(fam, {})
        if not gsc_present and c.get("variants", 0) > FAMILY_VARIANTS:
            errors.append(f"{fam}: {c['variants']} index variants > {FAMILY_VARIANTS} (R-03)")
    summary_lines = [f"{d or '(root)'}: index {c['index']} / noindex {c['noindex']} / canonical {c['canonical']}"
                     for d, c in sorted(by_dir.items())]
    summary_lines.append(f"TOTAL: index {index_count} / pages {len(html_files)}")

    status = "PASS" if not errors else "FAIL"
    return {
        "status": status,
        "page_count": len(html_files),
        "index_count": index_count,
        "index_counts": by_dir,
        "summary_lines": summary_lines,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors[:25],
        "warnings": warnings[:25],
    }
