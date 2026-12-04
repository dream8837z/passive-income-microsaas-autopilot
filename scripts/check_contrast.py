#!/usr/bin/env python3
"""YGG token contrast checker (plan 3.2 / 3.4, limit L-08). WS-1 original; copies byte-identical.

Usage:
  check_contrast.py [tokens.css] [--site hub|pseo|microsaas|devtool|shortform|all] [--oklch] [--json]
Parses the light :root block and the two dark blocks (@media and [data-theme=dark]); the two dark
blocks must be identical. Checks text tokens x backgrounds >= 4.5, accent-ink x accent >= 4.5,
border-input/focus x (bg, surface) >= 3.0. Exit 1 on any failure.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

DEFAULT_TOKENS = Path(__file__).resolve().parent.parent / "assets" / "ds" / "tokens.css"

# plan 3.4: site -> (light accent, ink, weak), (dark accent, ink, weak)
SITE_ACCENTS = {
    "hub": (("#1a4fe0", "#ffffff", "#e8efff"), ("#6d97ff", "#0b1020", "#1b2540")),
    "pseo": (("#1a4fe0", "#ffffff", "#e8efff"), ("#6d97ff", "#0b1020", "#1b2540")),
    "microsaas": (("#0f7a52", "#ffffff", "#e3f3ec"), ("#3ccf8e", "#0b1020", "#10281e")),
    "devtool": (("#5b3fd1", "#ffffff", "#eeeafd"), ("#a593ff", "#0b1020", "#221c3f")),
    "shortform": (("#b93d0b", "#ffffff", "#fdece3"), ("#fb923c", "#0b1020", "#2b190d")),
}
TEXT_TOKENS = ["text", "text-2", "text-3", "brand", "ok", "warn", "danger", "ad-label", "accent"]
BG_TOKENS = ["bg", "surface", "surface-2", "accent-weak"]
OKLCH_L = {"light": (0.47, 0.56), "dark": (0.69, 0.77)}


def hex_to_rgb(h: str) -> tuple[float, float, float]:
    h = h.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", h):
        raise ValueError(f"not a hex colour: {h}")
    return tuple(int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4))  # type: ignore[return-value]


def _lin(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def luminance(h: str) -> float:
    r, g, b = (_lin(c) for c in hex_to_rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return round((la + 0.05) / (lb + 0.05), 2)


def oklch_l(h: str) -> float:
    r, g, b = (_lin(c) for c in hex_to_rgb(h))
    l_ = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m_ = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s_ = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l_, m_, s_ = (math.copysign(abs(v) ** (1 / 3), v) for v in (l_, m_, s_))
    return round(0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_, 3)


def _decls(body: str) -> dict[str, str]:
    return {m.group(1): m.group(2).strip() for m in re.finditer(r"--([\w-]+)\s*:\s*([^;}]+)", body)}


def parse_tokens(css: str) -> dict:
    css_nc = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    light = re.search(r"(?<![\w\]\)]):root\s*\{([^}]*)\}", css_nc)
    media = re.search(
        r"@media\s*\(prefers-color-scheme:\s*dark\)\s*\{\s*:root:not\(\[data-theme=\"light\"\]\)\s*\{([^}]*)\}\s*\}", css_nc
    )
    attr = re.search(r":root\[data-theme=\"dark\"\]\s*\{([^}]*)\}", css_nc)
    if not (light and media and attr):
        raise ValueError("could not find light, @media dark and [data-theme=dark] blocks")
    return {
        "light": _decls(light.group(1)),
        "dark_media_raw": media.group(1).strip(),
        "dark_attr_raw": attr.group(1).strip(),
        "dark": _decls(media.group(1)),
    }


def resolve(base: dict[str, str], overlay: dict[str, str]) -> dict[str, str]:
    vals = dict(base)
    vals.update(overlay)
    out: dict[str, str] = {}
    for k in vals:
        v, seen = vals[k], set()
        while True:
            m = re.fullmatch(r"var\(--([\w-]+)\)", v.strip())
            if not m or m.group(1) in seen:
                break
            seen.add(m.group(1))
            v = vals.get(m.group(1), v)
        out[k] = v
    return out


def mode_sets(tokens: dict, site: str | None) -> dict[str, dict[str, str]]:
    light = resolve(tokens["light"], {})
    dark = resolve(tokens["light"], tokens["dark"])
    if site:
        (la, li, lw), (da, di, dw) = SITE_ACCENTS[site]
        light = resolve(tokens["light"], {"accent": la, "accent-ink": li, "accent-weak": lw})
        dark = resolve(dict(tokens["light"], **tokens["dark"]), {"accent": da, "accent-ink": di, "accent-weak": dw})
    return {"light": light, "dark": dark}


def check(tokens: dict, site: str | None = None) -> list[dict]:
    results = []
    if re.sub(r"\s+", "", tokens["dark_media_raw"]) != re.sub(r"\s+", "", tokens["dark_attr_raw"]):
        results.append({"mode": "dark", "pair": "@media vs [data-theme]", "ratio": 0, "min": 0, "ok": False})
    for mode, v in mode_sets(tokens, site).items():
        pairs = [(fg, bg, 4.5) for fg in TEXT_TOKENS for bg in BG_TOKENS]
        pairs.append(("accent-ink", "accent", 4.5))
        pairs += [(fg, bg, 3.0) for fg in ("border-input", "focus") for bg in ("bg", "surface")]
        for fg, bg, need in pairs:
            r = contrast(v[fg], v[bg])
            results.append({"mode": mode, "pair": f"{fg} x {bg}", "fg": v[fg], "bg": v[bg], "ratio": r, "min": need, "ok": r >= need})
    return results


def check_oklch() -> list[dict]:
    out = []
    for idx, mode in enumerate(("light", "dark")):
        ls = {s: oklch_l(SITE_ACCENTS[s][idx][0]) for s in SITE_ACCENTS}
        lo, hi = OKLCH_L[mode]
        for s, l in ls.items():
            out.append({"mode": mode, "pair": f"oklch L {s}", "ratio": l, "min": lo, "ok": lo <= l <= hi})
        spread = round(max(ls.values()) - min(ls.values()), 3)
        out.append({"mode": mode, "pair": "oklch L spread", "ratio": spread, "min": 0.08, "ok": spread <= 0.08})
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("tokens", nargs="?", default=str(DEFAULT_TOKENS))
    ap.add_argument("--site", choices=sorted(SITE_ACCENTS) + ["all"])
    ap.add_argument("--oklch", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    tokens = parse_tokens(Path(a.tokens).read_text(encoding="utf-8"))
    sites = sorted(SITE_ACCENTS) if a.site == "all" else [a.site]
    results = []
    for s in sites:
        for r in check(tokens, s):
            r["site"] = s or "base"
            results.append(r)
    if a.oklch:
        results += [dict(r, site="*") for r in check_oklch()]
    fails = [r for r in results if not r["ok"]]
    if a.json:
        print(json.dumps({"fails": fails, "checked": len(results)}, ensure_ascii=False, indent=2))
    else:
        for r in fails:
            print(f"FAIL {r['site']} {r['mode']} {r['pair']}: {r['ratio']} < {r['min']}")
        print(f"check_contrast: {len(results) - len(fails)}/{len(results)} pass")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
