#!/usr/bin/env python3
"""YGG copy linter (plan 4.1 rule table, L-09, L-10, L-11). WS-1 original; copies byte-identical.

Usage: lint_copy.py [--cards] [--guides] [--allow FILE] [--lang ko|en] PATH...
PATH = .html/.htm/.txt/.md files or directories. Output `file:line:rule:word`; exit 1 when anything is found.
Video metadata (titles, descriptions, pinned comments) can import `lint_text()` / `lint_title()`.
"""
from __future__ import annotations

import argparse
import html as html_lib
import fnmatch
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

ALLOW_DEFAULT = Path(__file__).resolve().parent / "lint_copy_allow.txt"

TEXT_RULES: list[tuple[str, re.Pattern]] = [
    ("K1", re.compile(r"무조건|완벽|역대급|품절대란|난리|화제인|올인원|초특가|필수템|이거 하나면 끝|아직도 .{0,10}하세요|억대|월 \d+천만")),
    ("K2", re.compile(r"(?:금리|수익|이자|수익률).{0,10}확정|확정.{0,10}(?:금리|수익|이자)")),
    ("K3", re.compile(r"(?:수익|원금|금리|이자|당첨).{0,6}보장")),
    ("K5", re.compile(r"실시간|최저가|오늘의 .{0,6}특가")),
    ("K6", re.compile(r"무인(?!도|양|카페|점포|계산대)|자동\s?생성|AI\s?(?:가\s?)?자동|자동화로\s?만든|자가진화|관제|에이전시|올인원 허브")),
    ("K6", re.compile(r"(?<![\w/.-])Autopilot(?![\w/.-])", re.I)),
    ("E1", re.compile(r"Vibe-Coded|Self-Evolution|Self-healing|Autonomous|Zero-Touch|High-Converting|High-Impact|Viral|Free Forever|Award|World-class|Cycle #|B2B Micro-SaaS|Free Online|\bPro\b")),
]
K4 = re.compile(r"100\s?%")
K4_OK = re.compile(r"LTV|DSR|비율|입력|출처")
K7 = re.compile(r"\d+(?:\.\d)?/100|EXPERT COMMITTEE|\d+종|\d+개 페이지|순이익률|ROAS \d+배")
K7_OK = re.compile(r"가정")
HOOK = re.compile(r"아직도|모르면 손해|이것만|충격")
TITLE_SUFFIX = re.compile(r"& \d{4} .*비교")
EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿\U0001F000-\U0001F2FF️]")
SLA = re.compile(r"\d+\s*(?:시간|편|분|일)")
SENT_SPLIT = re.compile(r"(?<=[.!?。])\s+|\n+")
CHROME_TAGS = {"header", "nav", "footer", "button"}
SKIP_TAGS = {"script", "style", "noscript", "template", "svg"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}


def sentences(text: str) -> list[str]:
    return [s for s in SENT_SPLIT.split(text) if s.strip()]


def lint_text(text: str) -> list[tuple[str, str]]:
    """Rules K1-K7 and E1 over a plain string. Returns (rule, word)."""
    hits: list[tuple[str, str]] = []
    for rule, rx in TEXT_RULES:
        hits += [(rule, m.group(0)) for m in rx.finditer(text)]
    for s in sentences(text):
        if K4.search(s) and not K4_OK.search(s):
            hits.append(("K4", K4.search(s).group(0)))
        if not K7_OK.search(s):
            hits += [("K7", m.group(0)) for m in K7.finditer(s)]
    return hits


def is_en(text: str) -> bool:
    return not re.search(r"[가-힣]", text)


def lint_title(title: str, lang: str | None = None, kind: str = "title") -> list[tuple[str, str]]:
    """F1/F3 checks for a page title (or video title). kind: title|description|heading."""
    lang = lang or ("en" if is_en(title) else "ko")
    hits: list[tuple[str, str]] = []
    n = len(title.strip())
    if kind == "title":
        lim = 60 if lang == "en" else 30
        if n > lim:
            hits.append(("F1", f"title {n}>{lim}"))
        if title.count("(") > 1:
            hits.append(("F1", "title parentheses>1"))
        if TITLE_SUFFIX.search(title):
            hits.append(("F1", TITLE_SUFFIX.search(title).group(0)))
    if kind == "description":
        lim = 155 if lang == "en" else 80
        if n > lim:
            hits.append(("F1", f"description {n}>{lim}"))
    if kind in ("title", "heading"):
        if "—" in title:
            hits.append(("F1", "em dash in title/heading"))
        if HOOK.search(title):
            hits.append(("F3", HOOK.search(title).group(0)))
    return hits


class Node:
    __slots__ = ("tag", "attrs", "children", "parent", "line", "text")

    def __init__(self, tag, attrs, parent, line):
        self.tag, self.attrs, self.parent, self.line = tag, dict(attrs), parent, line
        self.children: list = []
        self.text = ""

    def classes(self):
        return (self.attrs.get("class") or "").split()

    def ancestors(self):
        n = self.parent
        while n is not None:
            yield n
            n = n.parent

    def all_text(self) -> str:
        out = []
        for c in self.children:
            if isinstance(c, tuple):
                out.append(c[0])
            elif c.tag not in SKIP_TAGS:
                out.append(c.all_text())
        return "".join(out)

    def visible_text(self) -> str:
        out = []
        for c in self.children:
            if isinstance(c, tuple):
                out.append(c[0])
            elif c.tag not in SKIP_TAGS and "sr-only" not in c.classes():
                out.append(c.visible_text())
        return "".join(out)

    def iter(self):
        for c in self.children:
            if not isinstance(c, tuple):
                yield c
                yield from c.iter()


class Tree(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", [], None, 1)
        self.cur = self.root
        self.texts: list[tuple[str, int, Node]] = []

    def handle_starttag(self, tag, attrs):
        n = Node(tag, attrs, self.cur, self.getpos()[0])
        self.cur.children.append(n)
        if tag not in VOID:
            self.cur = n

    def handle_startendtag(self, tag, attrs):
        self.cur.children.append(Node(tag, attrs, self.cur, self.getpos()[0]))

    def handle_endtag(self, tag):
        n = self.cur
        while n is not None and n.tag != tag:
            n = n.parent
        if n is not None and n.parent is not None:
            self.cur = n.parent

    def handle_data(self, data):
        self.cur.children.append((data, self.getpos()[0]))
        if data.strip():
            self.texts.append((data, self.getpos()[0], self.cur))


def parse(html: str) -> Tree:
    t = Tree()
    t.feed(html)
    t.close()
    return t


def _find(root: Node, pred):
    return [n for n in root.iter() if pred(n)]


def lint_html(path: str, html: str, cards: bool = False, guides: bool = False) -> list[tuple[int, str, str]]:
    tree = parse(html)
    out: list[tuple[int, str, str]] = []
    htmls = _find(tree.root, lambda n: n.tag == "html")
    lang = (htmls[0].attrs.get("lang") if htmls else "") or ""
    lang = "en" if lang.startswith("en") else ("ko" if lang else None)

    emdash_body = 0
    emoji_body = 0
    for data, line, node in tree.texts:
        chain = [node] + list(node.ancestors())
        tags = {n.tag for n in chain}
        if tags & SKIP_TAGS:
            continue
        live = any(n.attrs.get("data-live") == "true" for n in chain)
        for rule, word in lint_text(data):
            if rule == "K5" and live:
                continue
            out.append((line, rule, word))
        heading = bool(tags & {"h1", "h2", "h3", "h4", "title"})
        if "—" in data and not heading:
            emdash_body += data.count("—")
            if emdash_body > 2:
                out.append((line, "F1", "em dash >2 in body"))
        if EMOJI.search(data):
            if tags & CHROME_TAGS:
                out.append((line, "F1", f"emoji in UI chrome {EMOJI.search(data).group(0)}"))
            else:
                emoji_body += 1
                if emoji_body > 1:
                    out.append((line, "F1", "emoji >1 in body"))
        if re.search(r"(^|/)shortform-agency/", path.replace("\\", "/")) and SLA.search(data):
            if not any("data-sla-ref" in n.attrs for n in chain):
                out.append((line, "F2", SLA.search(data).group(0)))

    for n in tree.root.iter():
        if n.tag == "title":
            for rule, word in lint_title(n.all_text().strip(), lang, "title"):
                out.append((n.line, rule, word))
        elif n.tag in ("h1", "h2", "h3"):
            for rule, word in lint_title(n.all_text().strip(), lang, "heading"):
                out.append((n.line, rule, word))
        elif n.tag == "meta":
            key = n.attrs.get("name") or n.attrs.get("property") or ""
            content = n.attrs.get("content") or ""
            if key in ("description", "og:description", "twitter:description"):
                for rule, word in lint_text(content) + lint_title(content, lang, "description"):
                    out.append((n.line, rule, word))
            elif key in ("og:title", "twitter:title"):
                for rule, word in lint_text(content) + lint_title(content, lang, "title"):
                    out.append((n.line, rule, word))
    if cards:
        out += lint_cards(tree)
    if guides:
        out += lint_guides(tree)
    return out


def lint_cards(tree: Tree) -> list[tuple[int, str, str]]:
    """L-09 card copy lengths and one tag."""
    out = []
    ids = {n.attrs["id"]: n for n in tree.root.iter() if "id" in n.attrs}
    for card in _find(tree.root, lambda n: "card" in n.classes()):
        compact = any("card-grid--compact" in a.classes() for a in card.ancestors())
        tmax, dmax = (10, 18) if compact else (14, 40)
        if "card--featured" in card.classes():
            tmax, dmax = 30, 80
        t = ids.get(card.attrs.get("aria-labelledby", "")) or next(
            (n for n in card.iter() if "card__title" in n.classes()), None)
        d = ids.get(card.attrs.get("aria-describedby", "")) or next(
            (n for n in card.iter() if {"card__desc", "card__preview"} & set(n.classes())), None)
        tl = len(t.visible_text().strip()) if t is not None else 0
        dl = len(d.visible_text().strip()) if d is not None else 0
        if tl > tmax:
            out.append((card.line, "L09", f"card title {tl}>{tmax}"))
        if dl > dmax:
            out.append((card.line, "L09", f"card desc {dl}>{dmax}"))
        tags = [n for n in card.iter() if "tag" in n.classes()]
        if len(tags) > 1:
            out.append((card.line, "L09", f"card tags {len(tags)}>1"))
    return out


def _grams(text: str, n: int = 5) -> set[str]:
    t = re.sub(r"\s+", "", text)
    return {t[i : i + n] for i in range(max(0, len(t) - n + 1))}


def _ending(sentence: str) -> str:
    s = re.sub(r"[\s.!?。]+$", "", sentence)
    return s[-2:] if len(s) >= 2 else s


def lint_guides(tree: Tree) -> list[tuple[int, str, str]]:
    """L-11 over `[data-guide]` sections (summary = `.guide-summary`)."""
    out = []
    secs = _find(tree.root, lambda n: "data-guide" in n.attrs)
    texts = []
    for s in secs:
        full = re.sub(r"\s+", " ", s.all_text()).strip()
        texts.append((s, full))
        summ = [n for n in s.iter() if "guide-summary" in n.classes()]
        if summ:
            k = len(re.sub(r"\s+", " ", summ[0].all_text()).strip())
            if not 120 <= k <= 180:
                out.append((s.line, "F3", f"guide summary {k} not in 120-180"))
        if not 400 <= len(full) <= 800:
            out.append((s.line, "F3", f"guide section {len(full)} not in 400-800"))
        ends = [_ending(x) for x in sentences(full)]
        run = 1
        for i in range(1, len(ends)):
            run = run + 1 if ends[i] == ends[i - 1] else 1
            if run >= 4:
                out.append((s.line, "F3", f"4 consecutive endings '{ends[i]}'"))
                break
    for i in range(len(texts)):
        for j in range(i + 1, len(texts)):
            a, b = _grams(texts[i][1]), _grams(texts[j][1])
            jac = len(a & b) / len(a | b) if a | b else 0.0
            if jac > 0.3:
                out.append((texts[j][0].line, "F3", f"5-gram J {jac:.2f}>0.3"))
            if texts[i][1].split()[:3] == texts[j][1].split()[:3]:
                out.append((texts[j][0].line, "F3", "same first 3 words"))
    firsts = [_ending(sentences(t)[0]) for _, t in texts if sentences(t)]
    if len(firsts) >= 2:
        top = max(firsts.count(e) for e in set(firsts))
        if top / len(firsts) > 0.5:
            out.append((texts[0][0].line, "F3", f"first-sentence same ending {top}/{len(firsts)}"))
    return out


def load_allow(path: Path) -> list[tuple[str, str]]:
    rules = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            parts = line.split(":", 2)
            if len(parts) == 3 and parts[2].strip():
                rules.append((parts[0].strip(), parts[1].strip()))
    return rules


def title_hits(html: str) -> set[tuple[str, str]]:
    """Plan 4.1: <title> and og/twitter:title stay lint targets even on allow-listed pages."""
    titles = [html_lib.unescape(re.sub(r"<[^>]+>", "", t)).strip()
              for t in re.findall(r"<title\b[^>]*>(.*?)</title>", html, re.S | re.I)]
    titles += [html_lib.unescape(m) for m in
               re.findall(r'<meta[^>]+(?:property|name)="(?:og|twitter):title"[^>]+content="([^"]*)"', html, re.I)]
    out: set[tuple[str, str]] = set()
    for t in titles:
        out.update(lint_text(t) + lint_title(t, None, "title"))
    return out


def allowed(path: str, rule: str, allow: list[tuple[str, str]], html: str, word: str = "",
            titles: set[tuple[str, str]] | None = None) -> bool:
    rel = path.replace("\\", "/")
    for glob, r in allow:  # owner-frozen files (plan 0, 3a) must stay identical to origin/main, titles included
        if r == "FROZEN" and (fnmatch.fnmatch(rel, glob) or fnmatch.fnmatch(rel, "*/" + glob)):
            return True
    if titles is not None and (rule, word) in titles:
        return False  # a title hit is never allow-listed (plan 4.1)
    for glob, r in allow:
        if (r == "*" or r == rule) and (fnmatch.fnmatch(rel, glob) or fnmatch.fnmatch(rel, "*/" + glob)):
            if "kaira-admath-autopilot" in glob and not re.search(r'<meta[^>]+name="robots"[^>]+noindex', html):
                continue  # kaira mirror is allowed only while it carries noindex
            return True
    return False


def iter_files(paths: list[str]):
    for p in paths:
        pp = Path(p)
        if pp.is_dir():
            for f in sorted(pp.rglob("*")):
                if f.suffix.lower() in (".html", ".htm", ".txt", ".md") and ".git" not in f.parts and "node_modules" not in f.parts:
                    yield f
        elif pp.exists():
            yield pp


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--cards", action="store_true")
    ap.add_argument("--guides", action="store_true")
    ap.add_argument("--allow", default=str(ALLOW_DEFAULT))
    a = ap.parse_args(argv)
    allow = load_allow(Path(a.allow))
    found = 0
    for f in iter_files(a.paths):
        text = f.read_text(encoding="utf-8", errors="replace")
        rel = str(f)
        if f.suffix.lower() in (".html", ".htm"):
            hits = lint_html(rel, text, cards=a.cards, guides=a.guides)
        else:
            hits = [(i, r, w) for i, line in enumerate(text.splitlines(), 1) for r, w in lint_text(line)]
        titles = title_hits(text) if f.suffix.lower() in (".html", ".htm") else set()
        for line, rule, word in hits:
            if allowed(rel, rule, allow, text, word, titles):
                continue
            found += 1
            print(f"{rel}:{line}:{rule}:{word}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
