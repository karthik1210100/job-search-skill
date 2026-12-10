#!/usr/bin/env python3
"""Parse-risk check of a resume file: will an ATS parser and a six-second human scan read it right?

What an ATS really does is parse the file into fields (name, contact, jobs, dates, education,
skills) so recruiters can search and filter. Parsers break on layout, not on wording: tables,
text boxes, columns, headers/footers, images and icons scramble or drop text. This script checks
for exactly those risks, plus the content basics a recruiter's scan depends on. It gives no
"ATS score": no vendor publishes one, and a made-up number would only invite keyword stuffing.

Severity:  critical = text lost or misfiled by most parsers   (fix before sending)
           warn     = some parsers or most humans stumble       (fix if cheap)
           info     = a judgement call; read it and decide

Usage:
  ats_check.py RESUME [--json] [--strict]
RESUME may be .docx (inspected structurally), .pdf (via pdftotext), .md or .txt.
Exit status: 0 when nothing is critical, 1 when something is (or anything at all with --strict).
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from common import (W_NS, InputError, docx_paragraphs, docx_xml, emit, fail, normalize, pdf_text,
                    read_text, strip_markdown)

STANDARD_HEADINGS = {
    "experience": r"(work |professional |relevant )?experience|employment( history)?|work history|career history",
    "education": r"education|academic (background|qualifications)|qualifications",
    "skills": r"(technical |core |key )?skills|competencies|expertise|tech(nical)? stack|tools",
}
OPTIONAL_HEADINGS = r"summary|profile|professional summary|objective|projects|certifications?|licen[cs]es|" \
                    r"awards|publications|languages|volunteer(ing)?|interests|achievements|personal statement|" \
                    r"courses|training|references|leadership|activities"
WEAK_OPENERS = re.compile(r"^(responsible for|duties included|tasked with|helped( to)?|assisted (with|in)|"
                          r"worked on|involved in|participated in)\b", re.I)
FIRST_PERSON = re.compile(r"\b(I|me|my|myself)\b")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE = re.compile(r"(\+?\d[\d\s().-]{7,}\d)")
URL = re.compile(r"(linkedin\.com/in/[\w-]+|github\.com/[\w-]+|https?://\S+|\b[\w-]+\.(?:dev|io|me|com|net|org)/?\S*)", re.I)
ICONS = re.compile("[☀-➿\U0001f300-\U0001faff⭐⬆⬇■-◿-]")
FANCY_BULLETS = re.compile(r"^\s*[★☆✓✔➤➢►▶➔❖◆◇→⇒‣⁃▪]")
DATE_STYLES = {
    "Mon YYYY": re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+(19|20)\d\d\b", re.I),
    "MM/YYYY": re.compile(r"\b(0?[1-9]|1[0-2])/(19|20)\d\d\b"),
    "YYYY-MM": re.compile(r"\b(19|20)\d\d-(0[1-9]|1[0-2])\b"),
}
METRIC = re.compile(r"\d|%|\bpercent\b", re.I)


def finding(sev: str, check: str, message: str, fix: str, line: int | None = None) -> dict:
    f = {"severity": sev, "check": check, "message": message, "fix": fix}
    if line:
        f["line"] = line
    return f


# ---------------------------------------------------------------- structure, per file type

def docx_structure(path: Path) -> tuple[str, list[dict]]:
    parts = docx_xml(path)
    body = parts.get("word/document.xml", b"")
    out = []
    xml = body.decode("utf-8", "replace")
    if "<w:tbl>" in xml or "<w:tbl " in xml:
        out.append(finding("critical", "tables", "The document uses a table for layout or content.",
                           "Rebuild it as plain paragraphs: many parsers read table cells out of order or drop them."))
    if "txbxContent" in xml:
        out.append(finding("critical", "text-boxes", "The document has text boxes.",
                           "Move their text into the body: most parsers skip text boxes entirely."))
    cols = re.findall(r'<w:cols [^>]*w:num="(\d+)"', xml)
    if any(int(n) > 1 for n in cols):
        out.append(finding("critical", "columns", "The document uses a multi-column layout.",
                           "Use one column: parsers read across columns and interleave the text."))
    if "<w:drawing" in xml or "<w:pict" in xml or "<v:shape" in xml:
        out.append(finding("warn", "images", "The document contains images, shapes or icons.",
                           "Remove them or make sure nothing important (name, contact, skills) lives in a graphic."))
    if re.search(r'<w:color w:val="(FFFFFF|FEFEFE|FDFDFD)"', xml, re.I) or "<w:vanish/>" in xml:
        out.append(finding("critical", "hidden-text", "The document has white or hidden text.",
                           "Delete it. Hidden keywords are visible in the parsed text recruiters see and read as gaming."))
    sizes = [int(s) for s in re.findall(r'<w:sz w:val="(\d+)"', xml)]
    if sizes and min(sizes) < 16:
        out.append(finding("warn", "tiny-font", f"Some text is set below 8 pt ({min(sizes) / 2:g} pt).",
                           "Keep body text at 10 to 12 pt and nothing below 9 pt."))
    hf_text = []
    for name, data in parts.items():
        if re.match(r"word/(header|footer)\d*\.xml", name):
            hf_text += [p for p in docx_paragraphs(data) if p.strip()]
    hf = " ".join(hf_text)
    if EMAIL.search(hf) or PHONE.search(hf):
        out.append(finding("critical", "header-footer", "Contact details sit in the page header or footer.",
                           "Move name, email and phone into the body: many parsers ignore headers and footers."))
    elif hf.strip():
        out.append(finding("info", "header-footer", "The page header or footer has text.",
                           "Fine for page numbers; keep anything a recruiter must see in the body."))
    return docx_text_with_headings(body), out


def docx_text_with_headings(xml: bytes) -> str:
    """Body text with '## ' before paragraphs styled as headings (or short and all bold)."""
    from xml.etree import ElementTree
    root = ElementTree.fromstring(xml)
    lines = []
    for p in root.iter(f"{W_NS}p"):
        style = p.find(f"{W_NS}pPr/{W_NS}pStyle")
        style_val = (style.get(f"{W_NS}val") or "") if style is not None else ""
        runs = p.findall(f"{W_NS}r")
        text = "".join(t.text or "" for t in p.iter(f"{W_NS}t"))
        bold = bool(runs) and all(r.find(f"{W_NS}rPr/{W_NS}b") is not None for r in runs if "".join(t.text or "" for t in r.iter(f"{W_NS}t")).strip())
        if text.strip() and (re.match(r"(heading|title)", style_val, re.I) or (bold and len(text) <= 40 and not re.search(r"\d{4}", text))):
            lines.append("## " + text)
        else:
            lines.append(text)
    return "\n".join(lines)


def pdf_structure(path: Path) -> tuple[str, list[dict]]:
    text = pdf_text(path)
    out = []
    if len(text.strip()) < 200:
        out.append(finding("critical", "no-text-layer", "Almost no text could be extracted from the PDF.",
                           "It is probably a scan or an image export. Export a text PDF from Word or Google Docs, or send .docx."))
        return text, out
    lines = [ln for ln in text.splitlines() if ln.strip()]
    gap_lines = [ln for ln in lines if re.search(r"\S {6,}\S", ln.strip())]
    if lines and len(gap_lines) / len(lines) > 0.25:
        out.append(finding("critical", "columns", f"{len(gap_lines)} of {len(lines)} extracted lines have wide gaps, "
                           "the usual sign of a two-column or table layout.",
                           "Use a single-column layout; check the order of `pdftotext -layout` output against the page."))
    if re.search("[ﬀ-ﬆ]", text):
        out.append(finding("warn", "ligatures", "The PDF text contains ligature characters (fi, fl).",
                           "Some parsers turn them into gibberish ('ofﬁce' -> 'oce'); export with ligatures off or use .docx."))
    if "�" in text or re.search(r"\(cid:\d+\)", text):
        out.append(finding("critical", "broken-glyphs", "Some characters did not extract (font encoding problem).",
                           "Re-export with standard fonts embedded, or send .docx."))
    return text, out


def markdown_structure(text: str) -> list[dict]:
    out = []
    lines = text.splitlines()
    table = [i for i, ln in enumerate(lines, 1) if re.match(r"^\s*\|.*\|\s*$", ln)]
    if len(table) >= 2:
        out.append(finding("critical", "tables", "The resume uses a markdown table.",
                           "Write the content as headings and bullet points; tables export to Word/PDF tables.", table[0]))
    img = [i for i, ln in enumerate(lines, 1) if re.search(r"!\[[^\]]*\]\(|<img\b", ln)]
    if img:
        out.append(finding("warn", "images", "The resume embeds an image.",
                           "Leave photos and graphics out (and photos are discouraged in the US, UK and Canada).", img[0]))
    if re.search(r"<(table|div|span|td)\b", text, re.I):
        out.append(finding("warn", "html", "The resume contains HTML layout tags.",
                           "Use plain markdown so the exported document stays one simple column."))
    return out


# ---------------------------------------------------------------- content checks (all formats)

def content_checks(text: str, path: Path) -> list[dict]:
    out = []
    raw_lines = normalize(text).splitlines()
    lines = [strip_markdown(ln) for ln in raw_lines]
    nonempty = [(i, ln) for i, ln in enumerate(lines, 1) if ln]
    if not nonempty:
        return [finding("critical", "empty", "No text found.", "Check the file.")]
    head = " ".join(ln for _, ln in nonempty[:8])

    first = nonempty[0][1]
    if EMAIL.search(first) or len(first.split()) > 6 or re.search(r"\b(resume|curriculum vitae|cv)\b", first, re.I):
        out.append(finding("warn", "name-first", f"The first line is \"{first[:60]}\", not your name.",
                           "Put your name alone on the first line; parsers take the first line as the candidate name.", nonempty[0][0]))
    if not EMAIL.search(head):
        out.append(finding("critical", "email", "No email address near the top.",
                           "Add a plain-text email under your name (not only in a header, footer or icon link)."))
    if not PHONE.search(head):
        out.append(finding("warn", "phone", "No phone number near the top.", "Add one, with country code if you apply abroad."))
    if not re.search(r"linkedin\.com/in/|github\.com/|https?://|\.(dev|io|me)\b", head, re.I):
        out.append(finding("info", "links", "No LinkedIn, portfolio or GitHub link near the top.",
                           "Add one plain-text URL if you have a profile worth a click (write it out; icons do not parse)."))
    if not re.search(r"\b[A-Z][a-z]+(?:,\s*[A-Z][A-Za-z]+)+|\bremote\b", head):
        out.append(finding("info", "location", "No city/region near the top.",
                           "Add 'City, Country' (or 'Remote'): recruiters filter by location."))

    heading_lines = []
    for i, raw in enumerate(raw_lines, 1):
        clean = strip_markdown(raw).rstrip(":").strip()
        if not clean or len(clean) > 40:
            continue
        is_md = re.match(r"^\s{0,3}#{1,6}\s", raw)
        letters = re.sub(r"[^A-Za-z]", "", clean)
        known = any(re.fullmatch(p, clean, re.I) for p in [*STANDARD_HEADINGS.values(), OPTIONAL_HEADINGS])
        if is_md or known or (letters.isupper() and len(letters) >= 4) or raw.strip().endswith(":"):
            heading_lines.append((i, clean))
    found = {k: False for k in STANDARD_HEADINGS}
    for _, h in heading_lines:
        for k, pat in STANDARD_HEADINGS.items():
            if re.fullmatch(pat, h, re.I):
                found[k] = True
    for k, ok in found.items():
        if not ok:
            sev = "warn" if k != "experience" else "critical"
            out.append(finding(sev, f"heading-{k}", f"No standard '{k.title()}' heading found.",
                               f"Use a plain heading such as '{k.title()}' so the parser files the section correctly."))
    odd = [(i, h) for i, h in heading_lines[1:] if not any(re.fullmatch(p, h, re.I) for p in STANDARD_HEADINGS.values())
           and not re.fullmatch(OPTIONAL_HEADINGS, h, re.I) and len(h.split()) <= 5
           and not re.search(r"\d{4}|·|\||,", h)]
    for i, h in odd[:3]:
        out.append(finding("info", "creative-heading", f"Heading \"{h}\" is not a standard section name.",
                           "Rename to a standard one (Experience, Projects, Skills...) unless it is a job title line.", i))

    styles = {name for name, pat in DATE_STYLES.items() if pat.search(text)}
    if len(styles) > 1:
        out.append(finding("warn", "date-format", f"Dates mix formats: {', '.join(sorted(styles))}.",
                           "Pick one ('Mar 2022 - Present' is the safest) and use it everywhere."))
    if not styles and not re.search(r"\b(19|20)\d\d\b", text):
        out.append(finding("critical", "dates", "No dates found.", "Give every role a start and end date (month and year)."))

    bullets = [(i, strip_markdown(raw)) for i, raw in enumerate(raw_lines, 1) if re.match(r"^\s*([-*+•●◦]|\d+\.)\s+", raw)]
    for i, raw in enumerate(raw_lines, 1):
        if FANCY_BULLETS.match(raw):
            out.append(finding("warn", "bullet-glyphs", "Decorative bullet characters (stars, arrows, checks).",
                               "Use plain round bullets or hyphens; decorative glyphs often parse as garbage.", i))
            break
    icon_lines = [i for i, raw in enumerate(raw_lines, 1) if ICONS.search(raw)]
    if icon_lines:
        out.append(finding("warn", "icons", f"Icons or emoji on {len(icon_lines)} line(s).",
                           "Replace icons with words ('Email:', 'Phone:'); parsers drop or mangle them.", icon_lines[0]))

    long_b = [(i, b) for i, b in bullets if len(b.split()) > 38]
    if long_b:
        out.append(finding("warn", "long-bullets", f"{len(long_b)} bullet(s) run past ~2 lines (38+ words).",
                           "Split or tighten: one achievement per bullet, action + what + result.", long_b[0][0]))
    weak = [(i, b) for i, b in bullets if WEAK_OPENERS.match(b)]
    if weak:
        out.append(finding("info", "weak-openers", f"{len(weak)} bullet(s) open with a duty phrase "
                           f"(e.g. \"{weak[0][1][:50]}\").",
                           "Lead with what you did (Built, Cut, Led, Shipped) and the result, only if it is accurate.", weak[0][0]))
    fp = [(i, b) for i, b in bullets if FIRST_PERSON.search(b)]
    if fp:
        out.append(finding("info", "first-person", f"{len(fp)} bullet(s) use I/my.",
                           "Resume bullets conventionally drop the pronoun ('Built...' not 'I built...').", fp[0][0]))
    if bullets:
        with_metric = sum(bool(METRIC.search(b)) for _, b in bullets)
        share = with_metric / len(bullets)
        if share < 0.3:
            out.append(finding("info", "outcomes", f"{with_metric} of {len(bullets)} bullets state a number or outcome.",
                               "Where you know a real figure (volume, time saved, size, %), add it. Never estimate one into the resume."))
    words = len(re.findall(r"\w+", text))
    if words > 1100:
        out.append(finding("warn", "length", f"About {words} words (~{words / 550:.1f} pages).",
                           "Most resumes read best at 1-2 pages; cut older or less relevant detail first."))
    elif words < 180:
        out.append(finding("warn", "length", f"Only about {words} words.", "Add the evidence a recruiter needs: roles, scope, results."))

    if path.suffix.lower() in (".docx", ".pdf"):
        stem_ = path.stem
        if not re.search(r"[A-Za-z]{2,}[-_ ][A-Za-z]{2,}", stem_) or re.search(r"(final|v\d|copy|new|\(\d\))", stem_, re.I):
            out.append(finding("info", "file-name", f"File name \"{path.name}\" does not read well to a recruiter.",
                               "Name it 'Firstname-Lastname-Resume" + path.suffix + "'."))
    return out


def check(path_str: str) -> dict:
    path = Path(path_str)
    suffix = path.suffix.lower()
    if not path.exists():
        raise InputError(f"file not found: {path}")
    if suffix == ".docx":
        text, findings = docx_structure(path)
    elif suffix == ".pdf":
        text, findings = pdf_structure(path)
        if any(f["check"] == "no-text-layer" for f in findings):
            return summarise(path_str, findings)
    else:
        text = read_text(path)
        findings = markdown_structure(text) if suffix in (".md", ".markdown") else []
    findings += content_checks(text, path)
    return summarise(path_str, findings)


def summarise(path: str, findings: list[dict]) -> dict:
    order = {"critical": 0, "warn": 1, "info": 2}
    findings.sort(key=lambda f: order[f["severity"]])
    counts = {k: sum(f["severity"] == k for f in findings) for k in order}
    verdict = "parse-ready" if counts["critical"] == 0 else "fix before sending"
    return {"file": path, "verdict": verdict, "counts": counts, "findings": findings}


def render(res: dict) -> str:
    c = res["counts"]
    out = [f"# ATS parse check: {res['file']}", "",
           f"**{res['verdict']}**: {c['critical']} critical, {c['warn']} warnings, {c['info']} notes", ""]
    for f in res["findings"]:
        where = f" (line {f['line']})" if f.get("line") else ""
        out.append(f"- **{f['severity'].upper()}** [{f['check']}]{where} {f['message']}\n  Fix: {f['fix']}")
    if not res["findings"]:
        out.append("No parse risks found.")
    out += ["", "_Layout and basics only. Pair with keyword_match.py for the posting's terms; "
                "no tool can tell you a vendor's 'ATS score'._"]
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("resume")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true", help="exit 1 on warnings too")
    args = ap.parse_args(argv)
    try:
        res = check(args.resume)
    except InputError as exc:
        fail(str(exc))
    emit(res, args.json, render)
    if res["counts"]["critical"] or (args.strict and res["counts"]["warn"]):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
