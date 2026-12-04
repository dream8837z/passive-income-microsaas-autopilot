"""WealthStack page layout on the shared design system (M-09, M-12; plan 3.2-3.4, R-07, R-08, R-12, R-13, R-14).

Every page is rendered here: one hashed stylesheet ``assets/site.<hash>.css`` (tokens.css + site.css WS-1
copies + the WealthStack accent block in microsaas.css), the English header with the three hub links, the
site subnav (five section hubs + Apps), breadcrumb, one ad slot below the result, footer, toast, and a
deferred ``assets/app.<hash>.js``. No inline CSS. The index policy pass (index_policy.py) rewrites robots,
canonical and ad code afterwards; ``DATE_PLACEHOLDER`` in JSON-LD is filled by the pipeline (R-16).
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .config import SiteConfig

WEB = Path(__file__).resolve().parent / "web"
BRAND = "WealthStack"
DATE_PLACEHOLDER = "__WS_DATE_MODIFIED__"
ROBOTS_INDEX = '<meta name="robots" content="index, follow">'
ANCHOR_ATTR = 'data-anchor-ad="reserve"'

# subnav = section hubs (plan 3.3, M-08); slugs are the existing directory names
SECTIONS: list[dict[str, str]] = [
    {"slug": "hysa", "label": "Savings"},
    {"slug": "dividend", "label": "Dividends"},
    {"slug": "property", "label": "Property"},
    {"slug": "saas", "label": "SaaS metrics"},
    {"slug": "pod", "label": "POD guide"},
    {"slug": "apps", "label": "Apps"},
]
SECTION_LABEL = {s["slug"]: s["label"] for s in SECTIONS}

ICON_MOON = ('<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" '
             'aria-hidden="true"><path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/></svg>')
ICON_OK = ('<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" '
           'aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>')
ICON_WARN = ('<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" '
             'aria-hidden="true"><path d="m21.7 18-8-14a2 2 0 0 0-3.4 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.7-3Z"/>'
             '<path d="M12 9v4M12 17h.01"/></svg>')
HEAD_THEME_JS = (
    "<script>(function(){try{var o=localStorage.getItem('mpl-theme');"
    "if(o&&!localStorage.getItem('ygg-theme'))localStorage.setItem('ygg-theme',o);"
    "var s=localStorage.getItem('ygg-theme');if(s)document.documentElement.setAttribute('data-theme',s);}catch(e){}})();</script>"
)
EN_AFFILIATE_DISCLOSURE = (
    "Disclosure: some links are affiliate links. If you buy through them, "
    "we may earn a commission at no extra cost to you."
)


def esc(s: Any) -> str:
    return html.escape(str(s), quote=True)


def fit_desc(text: str, limit: int = 155) -> str:
    """L-10 EN description <= 155: keep whole sentences, else cut at a word."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    out = ""
    for sent in text.replace(". ", ".\n").split("\n"):
        if len(out) + len(sent) + 1 > limit:
            break
        out = f"{out} {sent}".strip()
    if out:
        return out
    return text[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "."


def note(kind: str, text_html: str) -> str:
    """Status note with icon + text prefix (never color alone; plan 3.3)."""
    icon = ICON_OK if kind == "ok" else ICON_WARN
    return f'<div class="note note--{kind}">{icon}<p>{text_html}</p></div>'


# ---------------------------------------------------------------- assets


def min_css(src: str) -> str:
    """Stage 3 weight pass: drop comments and collapse whitespace. Source files stay byte-identical to WS-1
    (test_common_drift); only the published bundle is minified. ':' is left alone (descendant `a :hover`)."""
    s = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"\s*([{};,>])\s*", r"\1", s)
    return s.replace(";}", "}").strip() + "\n"


def min_js(src: str) -> str:
    """Conservative: strip indentation, blank lines and whole-line // comments (app.js has no template literals,
    every statement keeps its own line so ASI is unchanged)."""
    out = []
    for line in src.splitlines():
        t = line.strip()
        if not t or t.startswith("//") or (t.startswith("/*") and t.endswith("*/") and "*/" not in t[2:-2]):
            continue
        out.append(t)
    return "\n".join(out) + "\n"


# One 0.3 KB site icon, declared in <head> so browsers stop requesting the missing /favicon.ico (404 per page view).
FAVICON_SVG = (b'<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">'
               b'<rect width="64" height="64" rx="12" fill="#0f7a52"/><text x="32" y="45" text-anchor="middle" '
               b'font-family="-apple-system,Segoe UI,Roboto,sans-serif" font-size="36" font-weight="700" fill="#fff">W</text></svg>')


@lru_cache(maxsize=1)
def assets() -> dict[str, bytes]:
    """{published path: bytes} for the hashed CSS and JS (one file each), minified (stage 3)."""
    css_src = "".join((WEB / "ds" / n).read_text(encoding="utf-8") for n in ("tokens.css", "site.css"))
    css_src += (WEB / "microsaas.css").read_text(encoding="utf-8")
    css = min_css(css_src).encode("utf-8")
    js = min_js((WEB / "app.js").read_text(encoding="utf-8")).encode("utf-8")
    out = {}
    for name, ext, data in (("site", "css", css), ("app", "js", js)):
        h = hashlib.sha256(data).hexdigest()[:10]
        out[f"assets/{name}.{h}.{ext}"] = data
    out["favicon.svg"] = FAVICON_SVG
    return out


def asset_path(kind: str) -> str:
    return next(p for p in assets() if p.startswith(f"assets/{kind}."))


# ---------------------------------------------------------------- urls


def base_path(cfg: SiteConfig) -> str:
    return urlparse(cfg.site_url).path.rstrip("/")


def page_url(cfg: SiteConfig, rel: str) -> str:
    bp = base_path(cfg)
    if rel == "index.html":
        return f"{bp}/"
    if rel.endswith("/index.html"):
        return f"{bp}/{rel[: -len('index.html')]}"
    return f"{bp}/{rel}"


def canonical_url(cfg: SiteConfig, rel: str) -> str:
    origin = cfg.site_url[: len(cfg.site_url) - len(base_path(cfg))]
    return origin + page_url(cfg, rel)


def section_of(rel: str) -> str | None:
    head = rel.split("/", 1)[0] if "/" in rel else ""
    return head if head in SECTION_LABEL else None


# ---------------------------------------------------------------- shell


def header_html(cfg: SiteConfig, rel: str = "") -> str:
    bp = base_path(cfg)
    cur = ' aria-current="page"' if rel == "index.html" else ' aria-current="true"'
    return (
        '<a class="skip-link" href="#main">Skip to content</a>\n<header class="ygg-header">\n'
        f'  <a class="ygg-logo" href="{bp}/">{BRAND}</a>\n'
        '  <nav class="ygg-nav" aria-label="Main"><ul role="list">'
        f'<li><a href="{bp}/"{cur}>Calculators</a></li>'
        '<li><a href="/devtool-ai-utility-autopilot/">Developer tools</a></li>'
        '<li><a href="/" lang="ko" hreflang="ko">한국어(핀툴랩)</a></li></ul></nav>\n'
        f'  <button type="button" class="theme-toggle" aria-label="Dark mode" aria-pressed="false">{ICON_MOON}</button>\n'
        "</header>"
    )


def subnav_html(cfg: SiteConfig, rel: str) -> str:
    bp = base_path(cfg)
    sec = section_of(rel)
    items = []
    for s in SECTIONS:
        cur = ""
        if sec == s["slug"]:
            cur = ' aria-current="page"' if rel == f"{s['slug']}/index.html" else ' aria-current="true"'
        items.append(f'<li><a href="{bp}/{s["slug"]}/"{cur}>{esc(s["label"])}</a></li>')
    return '<nav class="ygg-subnav" aria-label="Site sections"><ul role="list">' + "".join(items) + "</ul></nav>"


def crumbs_for(cfg: SiteConfig, rel: str, title: str) -> list[tuple[str, str | None]]:
    """Trail after the WealthStack home crumb: section hub (if any) then the current page."""
    if rel == "index.html":
        return []
    sec = section_of(rel)
    bp = base_path(cfg)
    if sec and rel != f"{sec}/index.html":
        return [(SECTION_LABEL[sec], f"{bp}/{sec}/"), (title, None)]
    if sec:
        return [(SECTION_LABEL[sec], None)]
    return [(title, None)]


def breadcrumb_html(cfg: SiteConfig, crumbs: list[tuple[str, str | None]]) -> str:
    if not crumbs:
        return ""
    bp = base_path(cfg)
    trail = [(BRAND, f"{bp}/")] + list(crumbs)
    lis = []
    for label, href in trail:
        if href:
            lis.append(f'<li><a href="{esc(href)}" data-hit>{esc(label)}</a></li>')
        else:
            lis.append(f'<li aria-current="page">{esc(label)}</li>')
    parent = [c for c in trail if c[1]][-1]
    return (
        '<nav class="ygg-breadcrumb" aria-label="Breadcrumb"><ol>' + "".join(lis) + "</ol>"
        f'<a class="bc-mobile" href="{esc(parent[1])}" data-hit>&lsaquo; {esc(parent[0])}</a></nav>'
    )


@lru_cache(maxsize=1)
def _ko_nav() -> list[dict[str, str]]:
    return json.loads((WEB / "ds" / "nav_links_ko.json").read_text(encoding="utf-8"))


def footer_html(cfg: SiteConfig) -> str:
    bp = base_path(cfg)
    svc = "".join(f'<li><a href="{esc(c["href"])}" lang="ko">{esc(c["nav_label"])}</a></li>' for c in _ko_nav())
    svc += (
        '<li><a href="/shortform-agency/" lang="ko">숏폼랩</a></li>'
        f'<li><a href="{bp}/">WealthStack</a></li>'
        '<li><a href="/devtool-ai-utility-autopilot/">ToolForge</a></li>'
    )
    info = (
        f'<li><a href="{bp}/about.html">About</a></li><li><a href="/contact.html">Contact</a></li>'
        f'<li><a href="{bp}/privacy.html">Privacy</a></li><li><a href="{bp}/disclaimer.html">Disclaimer</a></li>'
        '<li><a href="/">FinToolLab</a></li>'
    )
    return (
        '<footer class="ygg-footer" lang="en">\n'
        f'  <nav aria-labelledby="ft-svc"><h2 id="ft-svc">Services</h2><ul>{svc}</ul></nav>\n'
        f'  <nav class="ft-info" aria-labelledby="ft-info"><h2 id="ft-info">Site information</h2><ul>{info}</ul></nav>\n'
        f'  <p>Some links may be affiliate links. <a class="inline" href="{bp}/disclaimer.html#affiliate">Details</a></p>\n'
        '  <p class="brand-line">A FinToolLab service.</p>\n'
        "</footer>"
    )


# ---------------------------------------------------------------- money blocks


def render_ad_slot(cfg: SiteConfig, slot_name: str = "content") -> str:
    """Kept for callers; inline ad units are gone (M-09: no slot-less <ins>). The single slot is in the layout."""
    return ""


def ad_unit_html(cfg: SiteConfig) -> str:
    """R-08/R-09: a manual unit only when both the client id and ADSENSE_SLOT_CONTENT are set."""
    slot = os.environ.get("ADSENSE_SLOT_CONTENT", "").strip()
    if not (cfg.adsense_client_id and slot):
        return ""
    return (
        f'<ins class="adsbygoogle" style="display:block" data-ad-client="{esc(cfg.adsense_client_id)}" '
        f'data-ad-slot="{esc(slot)}" data-ad-format="auto" data-full-width-responsive="true"></ins>'
        "<script>(adsbygoogle=window.adsbygoogle||[]).push({});</script>"
    )


def related_html(related: list[tuple[str, str]]) -> str:
    items = "".join(f'<li><a href="{esc(u)}">{esc(t)}</a></li>' for t, u in related[:3])
    return f'<ul class="related" aria-label="Related calculators">{items}</ul>'


def ad_slot_html(cfg: SiteConfig, related: list[tuple[str, str]]) -> str:
    """One `.ad-slot` below the result (plan 3.3); without a unit the related calculators show instead."""
    if not related:
        return ""
    unit = ad_unit_html(cfg)
    if unit:
        return (f'<div class="ad-slot" data-ad-status="pending"><p class="ad-label">Advertisement</p>'
                f"{related_html(related)}{unit}</div>")
    return ('<section class="next-calc" aria-labelledby="next-t"><h2 id="next-t">Try next</h2>'
            f"{related_html(related)}</section>")


def _affiliate_for(cfg: SiteConfig, rel_path: str) -> tuple[str, str, str, str]:
    """(category, url, title, button label) for the page family. url is "" when no US partner is set."""
    if rel_path.startswith("hysa/"):
        return ("hysa", cfg.affiliate_hysa_url, "Compare high-yield savings accounts",
                "See savings account offers from our partner")
    if rel_path.startswith("dividend/"):
        return ("dividend", cfg.affiliate_broker_url, "Open a brokerage account for dividend ETFs",
                "See brokerage offers from our partner")
    if rel_path.startswith("pod/") or "pod-studio" in rel_path:
        return ("pod", cfg.affiliate_pod_url, "Set up a print-on-demand store",
                "See print-on-demand offers from our partner")
    return ("property", cfg.affiliate_property_url, "Research rental and commercial property listings",
            "See property research offers from our partner")


def render_monetization_cta(cfg: SiteConfig, rel_path: str, prefix: str = "") -> str:
    """R-12: US affiliate box only when `AFFILIATE_US_*` is set (disclosure above the link, one link
    per placement, never Coupang). The free CSV template download sits on the home page only."""
    category, aff_url, aff_title, aff_btn = _affiliate_for(cfg, rel_path)
    if not aff_url:
        return ""
    return (
        f'<aside class="aff-box" data-aff-category="{category}" aria-label="Partner link">'
        f'<p class="aff-title">{esc(aff_title)}</p>'
        f'<p class="aff-disc">{esc(EN_AFFILIATE_DISCLOSURE)}</p>'
        f'<a class="btn btn-secondary" href="{esc(aff_url)}" target="_blank" rel="nofollow sponsored noopener">{esc(aff_btn)}</a>'
        "</aside>"
    )


def template_pack_html(cfg: SiteConfig) -> str:
    return (
        '<section class="download" aria-labelledby="dl-t">'
        '<p class="title" id="dl-t">Free CSV templates (.zip, 6 KB)</p>'
        "<p>Three CSV tables: 40 property prices comparing triple-net (NNN) lease and rental cash flow, 10 weekly "
        "income targets with the capital each needs, and 12 public-domain works with usage notes. Figures use example "
        "assumptions, not live rates.</p>"
        f'<a class="btn btn-secondary" href="{esc(cfg.template_pack_url)}" rel="noopener">Download the CSV templates</a>'
        "</section>"
    )


# ---------------------------------------------------------------- schema


def org_id(cfg: SiteConfig) -> str:
    return cfg.root_portal_url.rstrip("/") + "/#org"


def schema_graph(cfg: SiteConfig, rel: str, title: str, kind: str, crumbs: list[tuple[str, str | None]],
                 app: dict[str, Any] | None) -> list[dict[str, Any]]:
    url = canonical_url(cfg, rel)
    pub = {"@id": org_id(cfg)}
    graph: list[dict[str, Any]] = []
    if kind == "home":
        graph.append({"@type": "WebSite", "name": BRAND, "url": url, "inLanguage": "en", "publisher": pub})
    elif kind in ("tool", "app"):
        graph.append({
            "@type": "WebApplication", "name": (app or {}).get("name", title), "url": url,
            "applicationCategory": (app or {}).get("category", "FinanceApplication"),
            "operatingSystem": "Any (runs in the browser)",
            "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
            "publisher": pub, "dateModified": DATE_PLACEHOLDER,
        })
    elif kind == "article":
        graph.append({"@type": "Article", "headline": title, "url": url, "inLanguage": "en",
                      "publisher": pub, "dateModified": DATE_PLACEHOLDER})
    elif kind == "hub":
        graph.append({"@type": "CollectionPage", "name": title, "url": url, "publisher": pub})
    if kind != "home" and crumbs:
        origin = cfg.site_url[: len(cfg.site_url) - len(base_path(cfg))]
        items = [(BRAND, canonical_url(cfg, "index.html"))]
        for label, href in crumbs:
            items.append((label, origin + href if href else url))
        graph.append({"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": i + 1, "name": n, "item": u} for i, (n, u) in enumerate(items)]})
    return graph


# ---------------------------------------------------------------- page


def render_page(
    cfg: SiteConfig,
    rel_path: str,
    title: str,
    description: str,
    body_html: str,
    updated_date: str = "",
    json_ld: dict[str, Any] | None = None,
    extra_head: str = "",
    *,
    kind: str = "page",
    related: list[tuple[str, str]] | None = None,
    app: dict[str, Any] | None = None,
    crumb_title: str | None = None,
) -> str:
    """kind: home | hub | tool | app | article | legal | page. `title` is the task part; the brand is appended.
    `json_ld` is accepted for old callers but ignored: schema comes from `schema_graph` (R-14, no FAQPage)."""
    bp = base_path(cfg)
    url = canonical_url(cfg, rel_path)
    full_title = f"{title} | {BRAND}"
    desc = fit_desc(description)
    crumbs = crumbs_for(cfg, rel_path, crumb_title or title)
    graph = schema_graph(cfg, rel_path, title, kind, crumbs, app)
    ld = ('<script type="application/ld+json">'
          + json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False)
          + "</script>") if graph else ""
    adsense_head = ""
    if cfg.adsense_client_id:
        cid = esc(cfg.adsense_client_id)
        adsense_head = (f'<meta name="google-adsense-account" content="{cid}">\n  '
                        f'<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={cid}" '
                        'crossorigin="anonymous"></script>')
    ga4_head = ""
    gid = os.environ.get("GA4_MEASUREMENT_ID", "").strip()
    if gid:
        g = esc(gid)
        ga4_head = (
            "<script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}"
            "gtag('consent','default',{ad_storage:'denied',analytics_storage:'denied',ad_user_data:'denied',"
            "ad_personalization:'denied',region:['AT','BE','BG','HR','CY','CZ','DK','EE','FI','FR','DE','GR','HU','IS',"
            "'IE','IT','LV','LI','LT','LU','MT','NL','NO','PL','PT','RO','SK','SI','ES','SE','GB','CH']});"
            f"gtag('js',new Date());gtag('config','{g}');</script>\n  "
            f'<script async src="https://www.googletagmanager.com/gtag/js?id={g}"></script>'
        )
    aff = render_monetization_cta(cfg, rel_path) if kind in ("tool", "app", "hub") else ""
    # R-08: Auto Ads keeps only the bottom anchor (vignette off, in-page auto placement off on calculator pages;
    # both are AdSense console settings, U-4). Pages that load the ad script reserve the anchor's 100px at < 768
    # and app.js keeps the focused control above it. index_policy.apply drops the attribute with the script (R-07).
    anchor_attr = f' {ANCHOR_ATTR}' if adsense_head else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc(full_title)}</title>
  <meta name="description" content="{esc(desc)}">
  {ROBOTS_INDEX}
  <link rel="canonical" href="{esc(url)}">
  <meta property="og:type" content="website">
  <meta property="og:site_name" content="{BRAND}">
  <meta property="og:title" content="{esc(full_title)}">
  <meta property="og:description" content="{esc(desc)}">
  <meta property="og:url" content="{esc(url)}">
  <meta name="theme-color" content="#ffffff">
  <link rel="icon" href="{bp}/favicon.svg" type="image/svg+xml">
  <link rel="manifest" href="{bp}/manifest.json">
  {HEAD_THEME_JS}
  <link rel="stylesheet" href="{bp}/{asset_path('site')}">
  {ld}
  {extra_head}
  {adsense_head}
  {ga4_head}
</head>
<body data-page-type="{esc(kind)}"{anchor_attr}>
{header_html(cfg, rel_path)}
{subnav_html(cfg, rel_path)}
<main id="main" class="wrap">
{breadcrumb_html(cfg, crumbs)}
{body_html}
{aff}
{ad_slot_html(cfg, related or [])}
</main>
{footer_html(cfg)}
<div id="toast" class="toast" role="status" hidden></div>
<script src="{bp}/{asset_path('app')}" defer></script>
</body>
</html>
"""
