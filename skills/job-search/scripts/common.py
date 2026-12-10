"""Shared helpers for the job-search scripts: reading resumes, the term taxonomy, matching.

Standard library only (Python 3.9+), so every script runs anywhere without installing anything.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree

SCRIPT_DIR = Path(__file__).resolve().parent
ASSETS_DIR = SCRIPT_DIR.parent / "assets"
TAXONOMY_PATH = ASSETS_DIR / "skills-taxonomy.json"

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

NUMBER_WORDS = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
    "eight": "8", "nine": "9", "ten": "10", "eleven": "11", "twelve": "12", "fifteen": "15",
    "twenty": "20", "thirty": "30", "forty": "40", "fifty": "50", "hundred": "100",
}


class InputError(Exception):
    """A problem with a file the user gave us; printed as a one-line error, not a traceback."""


def fail(message: str, code: int = 2) -> None:
    print(f"error: {message}", file=sys.stderr)
    sys.exit(code)


# ---------------------------------------------------------------- reading documents

def docx_xml(path: Path) -> dict[str, bytes]:
    """Return the XML parts of a .docx that hold text (body, headers, footers)."""
    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            return {n: zf.read(n) for n in names if n.startswith("word/") and n.endswith(".xml")}
    except zipfile.BadZipFile as exc:
        raise InputError(f"{path} is not a valid .docx file ({exc})") from exc


def docx_paragraphs(xml: bytes) -> list[str]:
    """Paragraph texts from one WordprocessingML part, tabs and breaks kept as spaces/newlines."""
    root = ElementTree.fromstring(xml)
    paras = []
    for p in root.iter(f"{W_NS}p"):
        parts = []
        for node in p.iter():
            if node.tag == f"{W_NS}t" and node.text:
                parts.append(node.text)
            elif node.tag == f"{W_NS}tab":
                parts.append("\t")
            elif node.tag in (f"{W_NS}br", f"{W_NS}cr"):
                parts.append("\n")
        paras.append("".join(parts))
    return paras


def pdf_text(path: Path) -> str:
    """Text of a PDF via pdftotext -layout, which is close to what an ATS parser extracts."""
    exe = shutil.which("pdftotext")
    if not exe:
        raise InputError(
            "reading a PDF needs `pdftotext` (poppler-utils: `apt install poppler-utils`, "
            "`brew install poppler`). Or pass the resume as .docx, .md or .txt."
        )
    proc = subprocess.run([exe, "-layout", str(path), "-"], capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise InputError(f"pdftotext could not read {path}: {proc.stderr.strip()}")
    return proc.stdout


def read_text(path: str | Path) -> str:
    """Plain text of a resume, job post or letter: .md, .txt, .docx or .pdf."""
    p = Path(path)
    if not p.exists():
        raise InputError(f"file not found: {p}")
    suffix = p.suffix.lower()
    if suffix == ".docx":
        parts = docx_xml(p)
        body = parts.get("word/document.xml")
        if body is None:
            raise InputError(f"{p} has no word/document.xml; is it really a Word file?")
        return "\n".join(docx_paragraphs(body))
    if suffix == ".pdf":
        return pdf_text(p)
    if suffix in (".doc", ".pages", ".odt", ".rtf"):
        raise InputError(f"{suffix} is not supported; save the file as .docx, .pdf, .md or .txt")
    return p.read_text(encoding="utf-8", errors="replace")


def read_many(paths: list[str]) -> str:
    return "\n".join(read_text(p) for p in paths)


# ---------------------------------------------------------------- text normalisation

_DASHES = re.compile("[‐-―−]")
_QUOTES = {"‘": "'", "’": "'", "“": '"', "”": '"'}


def normalize(text: str) -> str:
    text = _DASHES.sub("-", text)
    for k, v in _QUOTES.items():
        text = text.replace(k, v)
    text = text.replace(" ", " ").replace("ﬁ", "fi").replace("ﬂ", "fl")
    return text


def strip_markdown(line: str) -> str:
    line = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", line)          # images
    line = re.sub(r"\[([^\]]*)\]\(([^)]*)\)", r"\1 \2", line)   # links keep text + url
    line = re.sub(r"[*_`]+", "", line)
    line = re.sub(r"^\s{0,3}#{1,6}\s*", "", line)
    line = re.sub(r"^\s*[-*+]\s+", "", line)
    return line.strip()


_SUFFIXES = ("ations", "ation", "ments", "ment", "ings", "ing", "ers", "er", "ed", "es", "s", "ly")


def stem(word: str) -> str:
    w = word.lower()
    if len(w) > 4:
        for suf in _SUFFIXES:
            if w.endswith(suf) and len(w) - len(suf) >= 3:
                w = w[: -len(suf)]
                break
    if len(w) > 4 and w.endswith("e"):
        w = w[:-1]
    return w


STOPWORDS = set(
    """a an and are as at be but by for from has have in into is it its of on or our so that the their them
    they this to was we were will with you your who what when where which while within across over under
    using use used via per etc able strong excellent good great new more most other such than then also
    work working experience years year team teams role skills skill ability knowledge including include""".split()
)


def content_words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9][a-z0-9+#.]*", text.lower()) if w not in STOPWORDS and len(w) > 1]


# ---------------------------------------------------------------- taxonomy and matching

class Term:
    __slots__ = ("name", "aliases", "cs_aliases", "category", "implies", "_patterns")

    def __init__(self, name: str, aliases=(), cs_aliases=(), category: str = "other", implies=()):
        self.name = name
        self.aliases = [name, *aliases] if name not in cs_aliases else list(aliases)
        self.cs_aliases = list(cs_aliases)
        self.category = category
        self.implies = list(implies)
        self._patterns = None

    @property
    def patterns(self) -> list[re.Pattern]:
        if self._patterns is None:
            pats = [term_pattern(a, case_sensitive=False) for a in self.aliases]
            pats += [term_pattern(a, case_sensitive=True) for a in self.cs_aliases]
            self._patterns = pats
        return self._patterns

    def search(self, text: str):
        for pat in self.patterns:
            m = pat.search(text)
            if m:
                return m
        return None


def term_pattern(alias: str, case_sensitive: bool = False) -> re.Pattern:
    """A regex for a term that respects symbols: 'C' must not match 'C++', 'Java' not 'JavaScript'."""
    body = r"[\s\-/]+".join(re.escape(part) for part in alias.split(" "))
    plural = r"(?:s|es)?" if alias[-1:].isalpha() and len(alias) > 2 and not case_sensitive else ""
    # one- and two-letter names (C, R, Go) also must not be the start of "C-suite" or "Go-to-market"
    tail = r"_+#&\-'" if len(alias) <= 2 else r"_+#&"
    pat = rf"(?<![A-Za-z0-9_+#]){body}{plural}(?![A-Za-z0-9{tail}]|\.[A-Za-z0-9])"
    return re.compile(pat, 0 if case_sensitive else re.IGNORECASE)


def load_taxonomy(path: str | Path | None = None) -> list[Term]:
    p = Path(path) if path else TAXONOMY_PATH
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise InputError(f"taxonomy not found: {p}") from exc
    terms = []
    for t in data["terms"]:
        terms.append(Term(t["name"], t.get("aliases", ()), t.get("cs_aliases", ()),
                          t.get("category", "other"), t.get("implies", ())))
    return terms


def taxonomy_index(terms: list[Term]) -> dict[str, Term]:
    return {t.name.lower(): t for t in terms}


def find_lines(term: Term, lines: list[str]) -> list[tuple[int, str]]:
    """(1-based line number, line) for each line that names the term."""
    return [(i, ln) for i, ln in enumerate(lines, 1) if term.search(ln)]


# ---------------------------------------------------------------- numbers

_NUM_RE = re.compile(
    r"(?P<cur>[$€£₹])?\s?(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s?"
    r"(?P<unit>%|percent\b|pct\b|[kK]\b|[mM]{1,2}\b|million\b|[bB]n?\b|billion\b|thousand\b|x\b|X\b|\+|"
    r"cr\b|crore\b|lakh\b|L\b)?"
)

_SCALE = {"k": 1e3, "thousand": 1e3, "m": 1e6, "mm": 1e6, "million": 1e6, "b": 1e9, "bn": 1e9,
          "billion": 1e9, "cr": 1e7, "crore": 1e7, "lakh": 1e5, "l": 1e5}


def numbers_in(text: str) -> list[dict]:
    """Numbers with their unit class: percent, multiple, money/scaled or plain. Years are kept as plain."""
    out = []
    for m in _NUM_RE.finditer(text):
        raw_num = m.group("num")
        start = m.start("num")
        prev = text[start - 1] if start else ""
        # skip parts of identifiers, versions and phone numbers: "v2", "ISO 27001" stays (it is a claim)
        if prev.isalpha() or prev in "-./" and start >= 2 and text[start - 2].isdigit():
            continue
        unit = (m.group("unit") or "").lower()
        value = float(raw_num.replace(",", ""))
        kind = "plain"
        if unit in ("%", "percent", "pct"):
            kind = "percent"
        elif unit == "x":
            kind = "multiple"
        elif unit in _SCALE:
            value *= _SCALE[unit]
            kind = "scaled"
        if m.group("cur"):
            kind = "money" if kind in ("plain", "scaled") else kind
        out.append({"raw": m.group(0).strip(), "value": value, "kind": kind})
    return out


def words_to_digits(text: str) -> str:
    def repl(m):
        return NUMBER_WORDS[m.group(0).lower()]
    return re.sub(r"\b(" + "|".join(NUMBER_WORDS) + r")\b", repl, text, flags=re.IGNORECASE)


# ---------------------------------------------------------------- dates

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_MONTH_RE = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_POINT = rf"(?:{_MONTH_RE}\.?\s+\d{{4}}|\d{{1,2}}/\d{{4}}|\d{{4}}-\d{{2}}|\d{{4}})"
DATE_RANGE_RE = re.compile(
    rf"(?P<start>{_POINT})\s*(?:-|to|until|–|—)\s*(?P<end>{_POINT}|present|current|now|today)",
    re.IGNORECASE,
)


def norm_date_point(s: str) -> str:
    s = s.strip().lower().rstrip(".")
    if s in ("present", "current", "now", "today"):
        return "present"
    m = re.match(rf"({_MONTH_RE})\.?\s+(\d{{4}})", s)
    if m:
        return f"{m.group(2)}-{MONTHS[m.group(1)[:3]]:02d}"
    m = re.match(r"(\d{1,2})/(\d{4})", s)
    if m:
        return f"{m.group(2)}-{int(m.group(1)):02d}"
    m = re.match(r"(\d{4})-(\d{2})", s)
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    return s


def date_ranges(text: str) -> list[tuple[str, str, str]]:
    """(raw, start, end) for every date range, normalised to YYYY or YYYY-MM."""
    return [(m.group(0), norm_date_point(m.group("start")), norm_date_point(m.group("end")))
            for m in DATE_RANGE_RE.finditer(normalize(text))]


def emit(obj, as_json: bool, render) -> None:
    if as_json:
        print(json.dumps(obj, indent=2, ensure_ascii=False))
    else:
        print(render(obj))
