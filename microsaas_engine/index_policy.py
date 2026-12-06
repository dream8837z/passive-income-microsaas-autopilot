"""Index policy for WealthStack (M-08; R-01, R-02, R-03, R-05, R-07, L-17).

Runs on the rendered pages ({rel: html}) before they are written.

R-01  5-gram Jaccard vs the family representative: J >= 0.8 -> canonical to the representative only;
      0.6 <= J < 0.8 -> noindex,follow only (self canonical, needs the GSC CSV); J < 0.6 -> index.
      A page never carries noindex together with a foreign canonical.
R-02  data/gsc_pages_microsaas.csv (90 days): clicks >= 10 or impressions >= 300 -> exempt; the
      representative is the most-clicked URL of the family. Without the CSV only canonical is applied
      (noindex 0). A URL outside the site prefix raises GscPrefixError (the audit fails).
R-03  microsaas: family hub (``<family>/index.html``) + 2 variants per family (the representative is one of the 2). Variants over the cap
      get canonical (no CSV) or noindex (CSV). The apps directory holds four different apps and the
      exchange-rate note, not variants of one template, so it is not capped.
R-05  sitemap.xml = index pages; noindex,follow pages go to sitemap-deprecated.xml for 4 weeks.
R-07  noindex / foreign-canonical pages carry no ad script, ad unit or AdSense account meta.
L-17  index count <= 30 (checked by the audit).
"""
from __future__ import annotations

import csv
import html as html_lib
import json
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

J_CANONICAL = 0.8
J_NOINDEX = 0.6
GSC_MIN_CLICKS = 10
GSC_MIN_IMPRESSIONS = 300
FAMILY_VARIANTS = 2
MAX_INDEX = 30
DEPRECATED_DAYS = 28
# pages always kept out of the index (none today; the family cap keeps the site within L-17)
NOINDEX_ALWAYS: set[str] = set()
FAMILIES = ("hysa", "dividend", "property", "saas", "pod")
# representative (most typical scenario) and second variant per family, used when no GSC data exists
DEFAULT_KEEP: dict[str, tuple[str, str]] = {
    "hysa": ("hysa/hysa-10k-4_2-apy.html", "hysa/hysa-100k-4_5-apy.html"),
    "dividend": ("dividend/invest-for-1000-month-at-4_0-yield.html", "dividend/invest-for-100-week-at-2_97-yield.html"),
    "property": ("property/nnn-vs-residential-370k-7_5-cap.html", "property/nnn-vs-residential-1000k-6_5-cap.html"),
    "saas": ("saas/micro-saas-29-mo-for-1000-month.html", "saas/micro-saas-99-mo-for-10000-month.html"),
    "pod": ("pod/sherlock-holmes-public-domain-pod-guide.html", "pod/steamboat-willie-public-domain-pod-guide.html"),
}

_MAIN_RE = re.compile(r"<main\b[^>]*>(.*?)</main>", re.S)
_SCRIPT_RE = re.compile(r"<script\b.*?</script>", re.S)
_TAG_RE = re.compile(r"<[^>]+>")
_ROBOTS_RE = re.compile(r'<meta name="robots" content="[^"]*">')
_CANON_RE = re.compile(r'<link rel="canonical" href="[^"]*">')
_ADS_RE = re.compile(
    r'\s*<meta name="google-adsense-account"[^>]*>'
    r'|\s*<script[^>]*pagead2\.googlesyndication\.com[^>]*></script>'
    r'|\s*<script>\(adsbygoogle=window\.adsbygoogle\|\|\[\]\)\.push\(\{\}\);</script>'
)
_AD_SLOT_RE = re.compile(r'<div class="ad-slot"[^>]*><p class="ad-label">Advertisement</p>(<ul class="related".*?</ul>).*?</div>', re.S)


class GscPrefixError(ValueError):
    """GSC CSV contains URLs outside this site's prefix (R-02)."""


@dataclass
class Decision:
    rel: str
    family: str
    jaccard: float
    status: str  # index | noindex | canonical
    canonical_to: str = ""
    reason: str = ""


@dataclass
class Summary:
    decisions: dict[str, Decision] = field(default_factory=dict)
    gsc_present: bool = False

    def counts(self) -> dict[str, int]:
        out = {"index": 0, "noindex": 0, "canonical": 0}
        for d in self.decisions.values():
            out[d.status] += 1
        return out

    def by_family(self) -> dict[str, dict[str, int]]:
        out: dict[str, dict[str, int]] = {}
        for d in self.decisions.values():
            key = d.family or "(root)"
            out.setdefault(key, {"index": 0, "noindex": 0, "canonical": 0})[d.status] += 1
        return out

    def markdown(self) -> str:
        c = self.counts()
        lines = ["## WealthStack index policy (R-01~05)", "",
                 f"- gsc_csv: {'present' if self.gsc_present else 'missing (canonical only, noindex 0)'}",
                 f"- index {c['index']} / noindex {c['noindex']} / canonical {c['canonical']}", "",
                 "| directory | index | noindex | canonical |", "|---|---|---|---|"]
        for k, v in sorted(self.by_family().items()):
            lines.append(f"| {k} | {v['index']} | {v['noindex']} | {v['canonical']} |")
        return "\n".join(lines) + "\n"


def main_text(page_html: str) -> str:
    m = _MAIN_RE.search(page_html)
    body = _SCRIPT_RE.sub(" ", m.group(1) if m else page_html)
    return html_lib.unescape(_TAG_RE.sub(" ", body))


def shingles(text: str, n: int = 5) -> set[tuple[str, ...]]:
    w = text.lower().split()
    if len(w) < n:
        return {tuple(w)} if w else set()
    return {tuple(w[i : i + n]) for i in range(len(w) - n + 1)}


def jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / max(1, len(a | b))


def load_gsc(data_dir: Path, site_url: str) -> dict[str, tuple[int, int]] | None:
    path = data_dir / "gsc_pages_microsaas.csv"
    if not path.exists():
        return None
    prefix = site_url.rstrip("/") + "/"
    out: dict[str, tuple[int, int]] = {}
    with path.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            url = (row.get("page") or row.get("url") or row.get("Top pages") or "").strip()
            if not url:
                continue
            if not url.startswith(prefix):
                raise GscPrefixError(f"GSC URL outside site prefix: {url}")
            rel = url[len(prefix):] or "index.html"
            if rel.endswith("/"):
                rel += "index.html"
            out[rel] = (int(float(row.get("clicks") or row.get("Clicks") or 0)),
                        int(float(row.get("impressions") or row.get("Impressions") or 0)))
    return out


def decide(pages: dict[str, str], gsc: dict[str, tuple[int, int]] | None, *, standalone: bool = True) -> Summary:
    summary = Summary(gsc_present=gsc is not None)
    if not standalone:
        for rel in pages:
            fam = rel.split("/", 1)[0] if "/" in rel else ""
            summary.decisions[rel] = Decision(rel, fam, 0.0, "noindex", "", reason="standalone_domain=false")
        return summary
    exempt = {r for r, (c, i) in (gsc or {}).items() if c >= GSC_MIN_CLICKS or i >= GSC_MIN_IMPRESSIONS}
    fam_pages: dict[str, list[str]] = {f: [] for f in FAMILIES}
    for rel in pages:
        fam = rel.split("/", 1)[0] if "/" in rel else ""
        if fam in fam_pages and not rel.endswith("/index.html"):
            fam_pages[fam].append(rel)
        elif rel in NOINDEX_ALWAYS:
            summary.decisions[rel] = Decision(rel, fam, 0.0, "noindex", reason="legal boilerplate (L-17)")
        else:
            summary.decisions[rel] = Decision(rel, fam, 0.0, "index", reason="hub/root/app")
    for fam, rels in fam_pages.items():
        if not rels:
            continue
        rels.sort()
        keep_default = [r for r in DEFAULT_KEEP.get(fam, ()) if r in pages]
        if gsc and any(r in gsc for r in rels):
            rep = max(rels, key=lambda r: (gsc.get(r, (0, 0))[0], gsc.get(r, (0, 0))[1], r == (keep_default or [""])[0]))
        else:
            rep = keep_default[0] if keep_default else rels[0]
        sh_rep = shingles(main_text(pages[rep]))
        dec: dict[str, Decision] = {}
        for rel in rels:
            j = 1.0 if rel == rep else jaccard(shingles(main_text(pages[rel])), sh_rep)
            if rel == rep:
                dec[rel] = Decision(rel, fam, j, "index", reason="representative")
            elif rel in exempt:
                dec[rel] = Decision(rel, fam, j, "index", reason="gsc_exempt")
            elif j >= J_CANONICAL:
                dec[rel] = Decision(rel, fam, j, "canonical", rep, "R-01 J>=0.8")
            elif j >= J_NOINDEX and gsc is not None:
                dec[rel] = Decision(rel, fam, j, "noindex", reason="R-01 0.6<=J<0.8")
            else:
                dec[rel] = Decision(rel, fam, j, "index", reason="R-01 J<0.6")
        # R-03: representative + exempt first, then the default second variant, then the most distinct pages
        second = [r for r in keep_default if r != rep]
        keep = [r for r in rels if dec[r].status == "index"]
        keep.sort(key=lambda r: (r != rep, r not in exempt, r not in second, dec[r].jaccard, r))
        for rel in keep[FAMILY_VARIANTS:]:
            if rel in exempt or rel == rep:
                continue
            d = dec[rel]
            if gsc is not None:
                d.status, d.canonical_to, d.reason = "noindex", "", "R-03 cap"
            else:
                d.status, d.canonical_to, d.reason = "canonical", rep, "R-03 cap"
        summary.decisions.update(dec)
    return summary


def apply(pages: dict[str, str], summary: Summary, canonical_of) -> dict[str, str]:
    """Rewrite robots/canonical and strip ad code from non-index pages (R-01, R-07)."""
    out: dict[str, str] = {}
    for rel, doc in pages.items():
        d = summary.decisions[rel]
        if d.status == "canonical":
            doc = _CANON_RE.sub(f'<link rel="canonical" href="{html_lib.escape(canonical_of(d.canonical_to))}">', doc, 1)
            doc = _ROBOTS_RE.sub('<meta name="robots" content="index, follow">', doc, 1)
        elif d.status == "noindex":
            doc = _ROBOTS_RE.sub('<meta name="robots" content="noindex, follow">', doc, 1)
        if d.status != "index":
            doc = _ADS_RE.sub("", doc)
            doc = doc.replace(' data-anchor-ad="reserve"', "", 1)
            doc = _AD_SLOT_RE.sub(lambda m: ('<section class="next-calc" aria-labelledby="next-t"><h2 id="next-t">Try next</h2>'
                                             + m.group(1) + "</section>"), doc)
        out[rel] = doc
    return out


def update_deprecated(path: Path, noindex_rels: list[str], today: date) -> dict[str, str]:
    """R-05: noindex,follow pages stay in sitemap-deprecated.xml for 4 weeks from first seen."""
    try:
        state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError):
        state = {}
    keep: dict[str, str] = {}
    for rel in noindex_rels:
        keep[rel] = state.get(rel) or (today + timedelta(days=DEPRECATED_DAYS)).isoformat()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(keep, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return {r: until for r, until in keep.items() if until >= today.isoformat()}
