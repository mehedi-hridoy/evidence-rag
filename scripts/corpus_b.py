#!/usr/bin/env python3
"""Fetch, convert and verify corpus B (English + Bangla Wikipedia, pinned revisions; ING-7).

    python3 scripts/corpus_b.py pin           # resolve topics to revision ids -> pins file
    python3 scripts/corpus_b.py fetch         # download the pinned revisions -> corpus/bangladesh-wiki/
    python3 scripts/corpus_b.py verify        # check files against the manifest (no network)
    python3 scripts/corpus_b.py manifest      # (re)write the manifest from the files on disk

Stdlib only. Wikipedia text is CC BY-SA 4.0; see docs/corpus/bangladesh-wiki.md. Requests use a
generic User-Agent and wait between calls. The HTML-to-Markdown conversion is deterministic, so
the same pins give the same bytes (the manifest checks it).
"""

import hashlib
import json
import re
import subprocess
import sys
import time
import unicodedata
import urllib.parse
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "corpus" / "bangladesh-wiki"
PINS = ROOT / "docs" / "corpus" / "bangladesh-wiki-pins.tsv"
MANIFEST = ROOT / "docs" / "corpus" / "bangladesh-wiki-manifest.tsv"
USER_AGENT = "evidencerag-corpus-fetch/1.0"
DELAY = 0.5  # seconds between API calls

# slug -> English title. The Bangla title comes from the English page's interlanguage link.
TOPICS = {
    "bangladesh": "Bangladesh",
    "dhaka": "Dhaka",
    "chittagong": "Chittagong",
    "sylhet": "Sylhet",
    "padma-river": "Padma River",
    "jamuna-river": "Jamuna River",
    "sundarbans": "Sundarbans",
    "coxs-bazar": "Cox's Bazar",
    "liberation-war": "Bangladesh Liberation War",
    "language-movement": "Bengali Language Movement",
    "sheikh-mujibur-rahman": "Sheikh Mujibur Rahman",
    "rabindranath-tagore": "Rabindranath Tagore",
    "kazi-nazrul-islam": "Kazi Nazrul Islam",
    "ilish": "Ilish",
    "pohela-boishakh": "Pohela Boishakh",
    "jamdani": "Jamdani",
    "university-of-dhaka": "University of Dhaka",
    "grameen-bank": "Grameen Bank",
    "muhammad-yunus": "Muhammad Yunus",
    "jatiya-sangsad": "Jatiya Sangsad",
    "bengal-tiger": "Bengal tiger",
    "bengal-famine-1943": "Bengal famine of 1943",
    "partition-of-bengal-1905": "Partition of Bengal (1905)",
    "international-mother-language-day": "International Mother Language Day",
    "bengali-alphabet": "Bengali alphabet",
    "baul": "Baul",
    "shaheed-minar": "Shaheed Minar, Dhaka",
    "rajshahi": "Rajshahi",
    "lalon": "Lalon",
    "bhola-cyclone": "1970 Bhola cyclone",
}

STOP_HEADINGS = {
    "references", "external links", "see also", "notes", "further reading", "bibliography",
    "sources", "footnotes", "citations", "gallery", "works cited",
    "তথ্যসূত্র", "বহিঃসংযোগ", "আরও দেখুন", "টীকা", "গ্রন্থপঞ্জি", "উৎস", "বহি:সংযোগ",
    "বহিঃস্থ সংযোগ", "পাদটীকা", "আরও পড়ুন", "প্রসঙ্গ", "বহিঃসংযোগসমূহ", "গ্যালারি", "ইহাও দেখুন",
}  # fmt: skip
SKIP_TAGS = {"style", "script", "table", "sup", "figure", "noscript", "sty"}
SKIP_CLASSES = {
    "navbox", "hatnote", "mw-editsection", "reflist", "references", "mw-references-wrap", "toc",
    "metadata", "noprint", "sidebar", "thumb", "mw-empty-elt", "infobox", "ambox", "navbox-styles",
    "printfooter", "catlinks", "mw-cite-backlink", "reference", "gallery", "thumbcaption",
    "mw-authority-control", "side-box", "shortdescription", "toc-title", "navigation-not-searchable",
}  # fmt: skip
VOID = {"br", "img", "hr", "meta", "link", "input", "wbr", "source", "col"}


class _Md(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, bool]] = []  # (tag, this element starts a skip region)
        self.skip = 0
        self.blocks: list[str] = []
        self.buf: list[str] = []
        self.kind = "p"  # "p" | "li" | "h2".."h4"
        self.stopped = False
        self.in_heading = False

    def _flush(self) -> None:
        text = re.sub(r"\s+", " ", "".join(self.buf)).strip()
        self.buf = []
        if not text or self.stopped:
            return
        if self.kind.startswith("h"):
            if text.lower() in STOP_HEADINGS:
                self.stopped = True
                return
            self.blocks.append("#" * int(self.kind[1]) + " " + text)
        elif self.kind == "li":
            self.blocks.append("- " + text)
        else:
            self.blocks.append(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in VOID:
            if tag == "br" and not self.skip:
                self.buf.append(" ")
            return
        classes = set((dict(attrs).get("class") or "").split())
        ids = dict(attrs).get("id") or ""
        skipping = tag in SKIP_TAGS or bool(classes & SKIP_CLASSES) or ids in {"toc", "References"}
        self.stack.append((tag, skipping))
        if skipping:
            self.skip += 1
        if self.skip or self.stopped:
            return
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._flush()
            self.kind = "h" + str(min(max(int(tag[1]), 2), 4))
        elif tag in ("p", "blockquote", "dd", "dt"):
            self._flush()
            self.kind = "p"
        elif tag == "li":
            self._flush()
            self.kind = "li"

    def handle_endtag(self, tag: str) -> None:
        if tag in VOID:
            return
        while self.stack:
            top, skipping = self.stack.pop()
            if skipping:
                self.skip -= 1
            if top == tag:
                break
        if self.skip:
            return
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote", "dd", "dt"):
            self._flush()
            self.kind = "p"

    def handle_data(self, data: str) -> None:
        if not self.skip and not self.stopped:
            self.buf.append(data)

    def markdown(self) -> str:
        self._flush()
        return "\n\n".join(self.blocks) + "\n"


def html_to_markdown(html: str) -> str:
    p = _Md()
    p.feed(html)
    p.close()
    text = unicodedata.normalize("NFC", p.markdown())
    text = re.sub(r"\[(?:\d+|[a-z]|সম্পাদনা|সূত্র প্রয়োজন|citation needed)\]", "", text)
    text = re.sub(r"[ \t]+([,.;:!?।])", r"\1", text)
    return re.sub(r" {2,}", " ", text)


def _api(lang: str, **params: str) -> dict:
    url = f"https://{lang}.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
        {**params, "format": "json", "formatversion": "2"}
    )
    for attempt in range(8):
        # curl: it answers in under a second where urllib stalled on this host's resolver.
        proc = subprocess.run(
            ["curl", "-sS", "--fail", "--max-time", "90", "-A", USER_AGENT, url],
            capture_output=True,
            check=False,
        )
        if proc.returncode == 0:
            time.sleep(DELAY)
            return json.loads(proc.stdout)
        time.sleep(3 * (attempt + 1))
    sys.exit(f"API call failed: {url}")


def _resolve_many(lang: str, titles: list[str]) -> dict[str, tuple[str, int, str | None]]:
    """One batched query (up to 50 titles): requested title -> (canonical title, revid, bn title)."""
    d = _api(
        lang, action="query", titles="|".join(titles), prop="revisions|langlinks", rvprop="ids",
        lllang="bn", lllimit="500", redirects="1",
    )  # fmt: skip
    q = d["query"]
    alias = {t: t for t in titles}
    for key in ("normalized", "redirects"):
        for m in q.get(key, []):
            for orig, cur in list(alias.items()):
                if cur == m["from"]:
                    alias[orig] = m["to"]
    pages = {p["title"]: p for p in q["pages"]}
    out = {}
    for orig, cur in alias.items():
        page = pages[cur]
        links = page.get("langlinks") or []
        out[orig] = (cur, page["revisions"][0]["revid"], links[0]["title"] if links else None)
    return out


def pin() -> None:
    """Resolve every topic to en and bn revision ids with two batched API calls."""
    en = _resolve_many("en", list(TOPICS.values()))
    bn_titles = [v[2] for v in en.values() if v[2]]
    bn = _resolve_many("bn", bn_titles)
    rows = []
    for slug, en_title in TOPICS.items():
        title, revid, bn_title = en[en_title]
        if bn_title is None:
            print(f"skip {slug}: no Bangla article", file=sys.stderr)
            continue
        bn_canon, bn_rev, _ = bn[bn_title]
        rows += [(slug, "en", title, revid), (slug, "bn", bn_canon, bn_rev)]
    PINS.write_text(
        "slug\tlang\ttitle\trevid\n" + "".join(f"{s}\t{lg}\t{t}\t{r}\n" for s, lg, t, r in rows),
        encoding="utf-8",
    )
    print(f"pinned {len(rows) // 2} topics ({len(rows)} articles)")


def read_pins() -> list[tuple[str, str, str, int]]:
    lines = PINS.read_text(encoding="utf-8").splitlines()[1:]
    out = []
    for line in lines:
        slug, lang, title, revid = line.split("\t")
        out.append((slug, lang, title, int(revid)))
    return out


def fetch() -> None:
    for slug, lang, title, revid in read_pins():
        if (OUT / lang / f"{slug}.md").exists() and "--force" not in sys.argv:
            continue  # resumable; pass --force to refetch everything
        d = _api(lang, action="parse", oldid=str(revid), prop="text", disableeditsection="1")
        md = html_to_markdown(d["parse"]["text"])
        path = OUT / lang / f"{slug}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(md.encode("utf-8"))
        print(f"{lang}/{slug}.md  {len(md):>8} chars  {title}")


def _files() -> list[Path]:
    return sorted(p for p in OUT.rglob("*.md"))


def manifest() -> None:
    rows = []
    for p in _files():
        data = p.read_bytes()
        rows.append(f"{p.relative_to(OUT)}\t{len(data)}\t{hashlib.sha256(data).hexdigest()}\n")
    MANIFEST.write_text("".join(rows), encoding="utf-8")
    print(f"wrote {MANIFEST} ({len(rows)} files)")


def verify() -> None:
    want = {}
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        rel, size, sha = line.split("\t")
        want[rel] = (int(size), sha)
    have = {str(p.relative_to(OUT)): p.read_bytes() for p in _files()}
    bad = [f"missing {r}" for r in want if r not in have]
    bad += [f"unexpected {r}" for r in have if r not in want]
    for r, data in have.items():
        if r in want and (len(data), hashlib.sha256(data).hexdigest()) != want[r]:
            bad.append(f"modified {r}")
    if bad:
        sys.exit("verify failed:\n  " + "\n  ".join(bad))
    print(f"ok: {len(have)} files match the manifest")


if __name__ == "__main__":
    cmds = {"pin": pin, "fetch": fetch, "manifest": manifest, "verify": verify}
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd not in cmds:
        sys.exit(__doc__)
    cmds[cmd]()
