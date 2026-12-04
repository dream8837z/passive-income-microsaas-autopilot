#!/usr/bin/env python3
"""YGG static weight checker (plan 2.1, 2.3). WS-1 original; copies byte-identical.

Usage:
  check_weight.py [--site hub|pseo|devtool|microsaas] [--json out.json] ROOT
ROOT is the built tree: hub `_site/` (scripts/build_site.sh), pseo/devtool/microsaas `dist/`.

Judges only what a static tree can show (page transfer and the ratchet belong to check_mobile.py):
  1. File caps (2.3): public image <= 200 KB, OG image <= 150 KB, common CSS <= 15 KB gzip,
     page JS <= 20 KB gzip (pseo app.js <= 18 KB), search-index.json <= 30 KB gzip,
     woff2/woff only under kaira-admath-autopilot/, no ttf/otf at all.
  2. Breakdown (2.3 table) for pages that match a profile: first-load HTML/CSS/JS/font/image KB
     (gzip -6 for text, raw bytes for images and fonts, first-party only) must stay within each
     component value and the page cap. Deferred loads are not counted: <img loading=lazy>,
     search-index.json, data.json fetched later, video files (preload=none), async third-party.
Exit 1 when any cap or breakdown value is exceeded, 0 otherwise.
"""
from __future__ import annotations

import argparse
import fnmatch
import gzip
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

KB = 1024
TEXT_EXT = {".html", ".htm", ".css", ".js", ".mjs", ".json", ".svg", ".xml", ".txt"}
IMG_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif", ".svg", ".ico"}
FONT_EXT = {".woff2", ".woff", ".ttf", ".otf"}

# 2.3 table: (html, css, js, font, image) breakdown in KB and the page cap in KB.
PROFILES = {
    "hub_index": ((25, 15, 10, 0, 20), 150),
    "calc_tool": ((40, 15, 20, 0, 10), 200),
    "calc_home": ((60, 15, 20, 0, 10), 200),
    "blog_post": ((20, 15, 5, 0, 60), 120),
    "kaira_index": ((25, 20, 20, 120, 140), 350),
    "dashboard": ((60, 15, 20, 0, 0), 300),
}
# Static policy pages and ownership-verification files are not calculator pages: no breakdown profile.
STATIC_SKIP = [(f"**/{name}", None) for name in (
    "about.html", "privacy.html", "contact.html", "terms.html", "disclaimer.html", "404.html", "google*.html")]
# Page path globs (relative to ROOT, posix) -> profile, per site. First match wins. On the calculator
# sites every other page falls back to calc_tool ("**/*.html"), so a heavy non-index calculator page fails.
SITE_PAGES = {
    "hub": [
        ("index.html", "hub_index"),
        ("kaira-admath-autopilot/index.html", "kaira_index"),
        ("shortform-agency/blog/index.html", None),
        ("shortform-agency/blog/*.html", "blog_post"),
        ("shortform-agency/blog/*/index.html", "blog_post"),
        ("boring-marketing-studio/dashboard/index.html", "dashboard"),
        ("mlops-hq/index.html", "dashboard"),
        ("shortform-agency/studio/index.html", "dashboard"),
        ("shopshorts-studio/index.html", "dashboard"),
    ],
    "pseo": [
        ("index.html", "calc_home"),
        ("category/*/index.html", "calc_home"),
        ("en/index.html", "calc_home"),
        *STATIC_SKIP,
        ("**/index.html", "calc_tool"),
        ("**/*.html", "calc_tool"),
    ],
    "devtool": [("index.html", "calc_home"), *STATIC_SKIP, ("**/index.html", "calc_tool"), ("**/*.html", "calc_tool")],
    "microsaas": [("index.html", "calc_home"), *STATIC_SKIP, ("**/index.html", "calc_tool"), ("**/*.html", "calc_tool")],
}


def gz_size(data: bytes) -> int:
    return len(gzip.compress(data, compresslevel=6, mtime=0))


def weight(path: Path) -> int:
    data = path.read_bytes()
    return gz_size(data) if path.suffix.lower() in TEXT_EXT else len(data)


def file_caps(root: Path, site: str) -> list[dict]:
    errors = []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        ext = p.suffix.lower()
        name = p.name
        size = p.stat().st_size

        def bad(rule, value, cap):
            errors.append({"file": rel, "rule": rule, "kb": round(value / KB, 1), "cap_kb": cap})

        if ext in {".ttf", ".otf"}:
            bad("font_format", size, 0)
        elif ext in {".woff2", ".woff"} and not rel.startswith("kaira-admath-autopilot/"):
            bad("webfont_outside_kaira", size, 0)
        elif ext in IMG_EXT and ext != ".svg":
            is_og = "/og/" in f"/{rel}" or name.startswith("og") or name.startswith("og-")
            cap = 150 if is_og else 200
            if size > cap * KB:
                bad("og_image" if is_og else "public_image", size, cap)
        elif ext == ".css":
            common = rel.startswith("assets/") or "/assets/" in rel or name in {"site.css", "tokens.css", "style.css"}
            if common and gz_size(p.read_bytes()) > 15 * KB:
                bad("common_css", gz_size(p.read_bytes()), 15)
        elif ext in {".js", ".mjs"}:
            cap = 18 if (site == "pseo" and name == "app.js") else 20
            g = gz_size(p.read_bytes())
            if g > cap * KB:
                bad("page_js", g, cap)
        elif name == "search-index.json":
            g = gz_size(p.read_bytes())
            if g > 30 * KB:
                bad("search_index", g, 30)
    return errors


class _Refs(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.css, self.js, self.img, self.fonts = [], [], [], []

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        rel = a.get("rel", "").lower().split()
        if tag == "link" and "stylesheet" in rel and a.get("href"):
            self.css.append(a["href"])
        elif tag == "link" and "preload" in rel and a.get("as") == "font" and a.get("href"):
            self.fonts.append(a["href"])
        elif tag == "link" and "preload" in rel and a.get("as") == "image" and a.get("href"):
            self.img.append(a["href"])
        elif tag == "script" and a.get("src"):
            self.js.append(a["src"])
        elif tag == "img" and a.get("src") and a.get("loading", "").lower() != "lazy":
            self.img.append(a["src"])
        elif tag == "video" and a.get("poster"):
            self.img.append(a["poster"])


def _resolve(root: Path, page: Path, ref: str) -> Path | None:
    parts = urlsplit(ref)
    if parts.scheme or parts.netloc or ref.startswith("data:"):
        return None  # third party or inline: not first-party bytes
    path = parts.path
    if not path:
        return None
    target = (root / path.lstrip("/")) if path.startswith("/") else (page.parent / path)
    # site trees mounted under a repo prefix (/pseo-revenue-autopilot/...) fall back to the tree root
    if not target.exists() and path.startswith("/"):
        segs = path.lstrip("/").split("/", 1)
        if len(segs) == 2:
            target = root / segs[1]
    try:
        target = target.resolve()
        target.relative_to(root.resolve())
    except (ValueError, OSError):
        return None
    return target if target.is_file() else None


FONT_URL = re.compile(r"url\(\s*['\"]?([^'\")]+\.woff2?)(?:[?#][^'\")]*)?['\"]?\s*\)", re.I)


def breakdown(root: Path, page: Path) -> dict:
    html = page.read_bytes()
    refs = _Refs()
    refs.feed(html.decode("utf-8", "replace"))
    seen: set[Path] = set()
    out = {"html": gz_size(html), "css": 0, "js": 0, "font": 0, "image": 0, "missing": []}

    def add(kind, ref, base=page):
        t = _resolve(root, base, ref)
        if t is None:
            if not urlsplit(ref).scheme and not ref.startswith("data:"):
                out["missing"].append(ref)
            return None
        if t in seen:
            return None
        seen.add(t)
        out[kind] += weight(t)
        return t

    for ref in refs.css:
        t = add("css", ref)
        if t is not None:
            for fref in FONT_URL.findall(t.read_text("utf-8", "replace")):
                add("font", fref, base=t)
    for ref in refs.js:
        add("js", ref)
    for ref in refs.fonts:
        add("font", ref)
    for ref in refs.img:
        add("image", ref)
    return out


def match_profile(rel: str, site: str) -> str | None:
    for pattern, profile in SITE_PAGES.get(site, []):
        if fnmatch.fnmatchcase(rel, pattern) or (pattern.startswith("**/") and fnmatch.fnmatchcase(rel, pattern[3:])):
            return profile if profile else "__skip__"
    return None


def check(root: Path, site: str) -> dict:
    root = root.resolve()
    result = {"root": str(root), "site": site, "file_errors": file_caps(root, site), "pages": [], "page_errors": []}
    for page in sorted(root.rglob("*.html")):
        rel = page.relative_to(root).as_posix()
        profile = match_profile(rel, site)
        if profile in (None, "__skip__"):
            continue
        (limits, cap) = PROFILES[profile]
        b = breakdown(root, page)
        kb = {k: round(b[k] / KB, 1) for k in ("html", "css", "js", "font", "image")}
        total = round(sum(kb.values()), 1)
        row = {"path": rel, "profile": profile, **kb, "total": total, "cap": cap, "missing": b["missing"]}
        result["pages"].append(row)
        for key, lim in zip(("html", "css", "js", "font", "image"), limits):
            if kb[key] > lim:
                result["page_errors"].append({"path": rel, "component": key, "kb": kb[key], "limit_kb": lim})
        if total > cap:
            result["page_errors"].append({"path": rel, "component": "total", "kb": total, "limit_kb": cap})
    result["ok"] = not result["file_errors"] and not result["page_errors"]
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("root")
    ap.add_argument("--site", default="hub", choices=sorted(SITE_PAGES))
    ap.add_argument("--json", dest="json_out")
    args = ap.parse_args(argv)
    root = Path(args.root)
    if not root.is_dir():
        print(f"check_weight: no such tree {root} (build it first)", file=sys.stderr)
        return 2
    res = check(root, args.site)
    for row in res["pages"]:
        print(f"{row['path']}: [{row['profile']}] html {row['html']} css {row['css']} js {row['js']} "
              f"font {row['font']} img {row['image']} = {row['total']} / {row['cap']} KB")
    for e in res["file_errors"]:
        print(f"FAIL file {e['file']}: {e['rule']} {e['kb']} KB > {e['cap_kb']} KB")
    for e in res["page_errors"]:
        print(f"FAIL page {e['path']}: {e['component']} {e['kb']} KB > {e['limit_kb']} KB")
    print("check_weight: " + ("OK" if res["ok"] else "FAIL"))
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
