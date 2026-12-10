#!/usr/bin/env python3
"""Keyword coverage of a resume against a job posting, with the evidence line for every match.

Recruiters search an ATS by keyword, and a hiring manager scans for the posting's own words, so a
true skill the resume names differently ("Postgres" vs "PostgreSQL", "K8s" vs "Kubernetes") can be
invisible. This script lists every skill, tool, method and certification the posting asks for,
marks each required or preferred from the posting's own sections and wording, and grades it
against the resume:

  matched  the resume names it (or an alias)          cite the line
  partial  the resume shows it without naming it       e.g. "EC2, S3" for "AWS": name it, if true
  missing  no evidence                                 a question for the user, never a line to add

Coverage = (matched + 0.5 x partial) / terms, printed with its formula. It is a checklist for
the user, not a score any ATS computes.

Usage:
  keyword_match.py RESUME JOB_POST [--json] [--company NAME] [--taxonomy FILE]
Files may be .md, .txt, .docx or .pdf (PDF needs pdftotext).
"""
from __future__ import annotations

import argparse
import re
import sys

from common import (InputError, content_words, emit, fail, load_taxonomy, normalize, read_text,
                    stem, strip_markdown)

PREF_HEAD = re.compile(r"nice[\s-]to[\s-]have|preferred|bonus|desired|good[\s-]to[\s-]have|\bplus\b|extra credit|"
                       r"ideal(ly)?\b|would be (great|nice)|not required|optional", re.I)
RESP_HEAD = re.compile(r"responsibilit|what you('|’)?ll (do|own|work on)|what you will do|the role|day[\s-]to[\s-]day|"
                       r"in this role|your impact|key duties|duties|you will|the job|the opportunity", re.I)
REQ_HEAD = re.compile(r"requirement|required|qualification|must[\s-]have|what you('|’)?ll (need|bring)|"
                      r"what you need|who you are|you have|you bring|minimum|basic|skills|experience|about you|"
                      r"what we('|’)?re looking for|looking for|competenc|tech stack|our stack", re.I)
IGNORE_HEAD = re.compile(r"benefit|perks|what we offer|compensation|salary|pay range|equal (opportunity|employment)|"
                         r"\beeo\b|diversity|about (us|the company)|who we are|our (mission|values|story)|life at|"
                         r"why join|why work|location|how to apply|privacy|accommodation", re.I)
ABOUT_COMPANY = re.compile(r"^about\s+(?!you|the role|this role|the job|the team)", re.I)

PREF_LINE = re.compile(r"\b(preferred|nice[\s-]to[\s-]have|a plus|is a plus|bonus|ideally|desirable|"
                       r"good[\s-]to[\s-]have|not required)\b", re.I)
REQ_LINE = re.compile(r"\b(must|required|requirement|minimum|at least|\d+\s*\+?\s*(?:-\s*\d+\s*)?years?)\b", re.I)
KNOCKOUT_LINE = re.compile(
    r"authori[sz]ed to work|work authori[sz]ation|visa|sponsor|citizen|clearance|relocat|on[\s-]?site|"
    r"in[\s-]office|hybrid|days? (a|per) week in|travel|bachelor|master'?s|ph\.?d|degree|licen[cs]e|"
    r"background check|drug (test|screen)|\d+\s*\+?\s*(?:-\s*\d+\s*)?years? of|time ?zone|overlap with|shift",
    re.I)

ACRONYM_STOP = set("""US USA UK EU EEA UAE AI IT ID OK OR AND NOT WE OUR YOU CEO CTO CFO COO VP HR EEO EOE LLC INC
LTD FAQ PTO HQ ASAP TBD NA N/A FT PT AM PM EST PST CET IST GMT UTC Q1 Q2 Q3 Q4 FY USD EUR GBP INR K M B""".split())


def is_heading(raw: str, clean: str) -> bool:
    if re.match(r"^\s*([-*\u2022+]|\d+[.)])\s+", raw):  # a list item is content, even "- AWS (EC2, S3)"
        return False
    if re.match(r"^\s{0,3}#{1,6}\s", raw):
        return True
    if re.match(r"^\s*(\*\*|__)[^*_]{2,80}(\*\*|__)\s*:?\s*$", raw):
        return True
    if 2 <= len(clean) <= 70 and clean.endswith(":") and "." not in clean[:-1]:
        return True
    if len(clean) <= 60 and ABOUT_COMPANY.match(clean) and not clean.endswith("."):
        return True
    letters = re.sub(r"[^A-Za-z]", "", clean)
    return 3 <= len(clean) <= 60 and len(letters) >= 3 and letters.isupper()


def heading_kind(clean: str, seen_section: bool) -> str:
    if PREF_HEAD.search(clean):
        return "preferred"
    if RESP_HEAD.search(clean) or REQ_HEAD.search(clean):
        return "required"
    if IGNORE_HEAD.search(clean) or ABOUT_COMPANY.search(clean):
        return "context"
    # an unknown heading: the job title or company intro at the top, a sub-heading further down
    return "required" if seen_section else "context"


def classify_lines(jd_text: str) -> list[dict]:
    """Each posting line with its importance: required, preferred or context (about us, benefits)."""
    raw_lines = normalize(jd_text).splitlines()
    rows, current, saw_heading, seen_section = [], "context", False, False
    for raw in raw_lines:
        clean = strip_markdown(raw)
        if not clean:
            continue
        if is_heading(raw, clean):
            current = heading_kind(clean.rstrip(":"), seen_section)
            seen_section = seen_section or current != "context" or IGNORE_HEAD.search(clean) is not None
            saw_heading = True
            rows.append({"text": clean, "kind": "heading", "importance": current})
            continue
        # judge each sentence on its own wording: "Python required; Go is a plus" holds two importances
        for sentence in (x for x in re.split(r"(?<=[.;!?])\s+", clean) if x.strip()):
            importance = current
            if importance != "context":
                if PREF_LINE.search(sentence):
                    importance = "preferred"
                elif REQ_LINE.search(sentence):
                    importance = "required"
            rows.append({"text": sentence, "kind": "line", "importance": importance, "section": current})
    if not saw_heading:  # a posting with no headings: every line counts, judged by its own wording
        for r in rows:
            r["importance"] = "preferred" if PREF_LINE.search(r["text"]) else "required"
    return rows


RANK = {"required": 2, "preferred": 1, "context": 0}


def extract_terms(rows: list[dict], terms, company: str | None) -> dict:
    found: dict[str, dict] = {}
    company_words = {w.lower() for w in re.findall(r"[A-Za-z0-9]+", company or "")}
    for row in rows:
        if row["kind"] == "heading":
            continue
        text = row["text"]
        covered = []
        for t in terms:
            hits = [m for p in t.patterns for m in p.finditer(text)]
            if not hits:
                continue
            covered += [m.span() for m in hits]
            entry = found.setdefault(t.name, {"term": t.name, "category": t.category, "importance": "context",
                                              "mentions": 0, "jd_line": text, "listed": True})
            entry["mentions"] += len(hits)
            if RANK[row["importance"]] > RANK[entry["importance"]]:
                entry["importance"], entry["jd_line"] = row["importance"], text
        if row["importance"] == "context":
            continue
        # names the taxonomy does not know: acronyms (SOC, HIPAA), CamelCase (HubSpot), symbols (S3, C++)
        for m in re.finditer(r"(?<![\w/])([A-Z][A-Za-z0-9]*[A-Z0-9+#][A-Za-z0-9+#.]*|[A-Z][a-z]+[A-Z][A-Za-z]+)(?![\w])", text):
            word = m.group(1).rstrip(".")
            if word.upper() in ACRONYM_STOP or word.lower() in company_words or len(word) < 2:
                continue
            if any(a <= m.start() < b for a, b in covered):
                continue
            entry = found.setdefault(word, {"term": word, "category": "unlisted", "importance": row["importance"],
                                            "mentions": 0, "jd_line": text, "listed": False})
            entry["mentions"] += 1
            if RANK[row["importance"]] > RANK[entry["importance"]]:
                entry["importance"], entry["jd_line"] = row["importance"], text
    return found


def grade(found: dict, terms, resume_lines: list[str]) -> list[dict]:
    by_name = {t.name: t for t in terms}
    implied_by: dict[str, list] = {}
    for t in terms:
        for target in t.implies:
            implied_by.setdefault(target, []).append(t)
    results = []
    for name, entry in found.items():
        t = by_name.get(name)
        status, evidence, via = "missing", None, None
        if t is not None:
            for i, ln in enumerate(resume_lines, 1):
                if t.search(ln):
                    status, evidence = "matched", (i, ln)
                    break
            if status == "missing":
                for other in implied_by.get(name, []):
                    hit = next(((i, ln) for i, ln in enumerate(resume_lines, 1) if other.search(ln)), None)
                    if hit:
                        status, evidence, via = "partial", hit, other.name
                        break
        else:
            pat = re.compile(rf"(?<![\w]){re.escape(name)}(?![\w])")
            hit = next(((i, ln) for i, ln in enumerate(resume_lines, 1) if pat.search(ln)), None)
            if hit:
                status, evidence = "matched", hit
        if status == "missing" and " " in name:
            stems = {stem(w) for w in content_words(name)}
            if len(stems) >= 2:
                for i, ln in enumerate(resume_lines, 1):
                    if stems <= {stem(w) for w in content_words(ln)}:
                        status, evidence, via = "partial", (i, ln), "same words, different phrasing"
                        break
        row = dict(entry)
        row["status"] = status
        row["evidence"] = None if evidence is None else {"line": evidence[0], "text": evidence[1][:160]}
        row["via"] = via
        results.append(row)
    order = {"required": 0, "preferred": 1, "context": 2}
    results.sort(key=lambda r: (order[r["importance"]], -r["mentions"], r["term"].lower()))
    return results


def coverage(rows: list[dict]) -> dict:
    n = len(rows)
    m = sum(r["status"] == "matched" for r in rows)
    p = sum(r["status"] == "partial" for r in rows)
    pct = round(100 * (m + 0.5 * p) / n, 1) if n else None
    return {"terms": n, "matched": m, "partial": p, "missing": n - m - p, "percent": pct,
            "formula": f"({m} + 0.5 x {p}) / {n}" if n else "no terms"}


def analyse(resume_path: str, job_path: str, company: str | None = None, taxonomy: str | None = None) -> dict:
    terms = load_taxonomy(taxonomy)
    resume_lines = [strip_markdown(ln) for ln in normalize(read_text(resume_path)).splitlines()]
    rows = classify_lines(read_text(job_path))
    graded = grade(extract_terms(rows, terms, company), terms, resume_lines)
    hard = [r for r in graded if r["category"] != "soft" and r["importance"] != "context"]
    listed = [r for r in hard if r["listed"]]
    knockouts = []
    for r in rows:
        if r["kind"] == "line" and KNOCKOUT_LINE.search(r["text"]) and r["text"] not in knockouts:
            knockouts.append(r["text"])
    return {
        "resume": resume_path,
        "job": job_path,
        "coverage_required": coverage([r for r in listed if r["importance"] == "required"]),
        "coverage_all": coverage(listed),
        "terms": [r for r in graded if r["importance"] != "context"],
        "context_terms": [r["term"] for r in graded if r["importance"] == "context"],
        "knockout_lines": knockouts[:15],
        "note": "Coverage counts taxonomy terms only; unlisted terms and soft skills are shown but not scored. "
                "Add a missing term only if it is true, in the line that proves it.",
    }


def render(res: dict) -> str:
    out = [f"# Keyword coverage: {res['resume']} vs {res['job']}", ""]
    for label, key in (("Required terms", "coverage_required"), ("All terms", "coverage_all")):
        c = res[key]
        pct = "n/a" if c["percent"] is None else f"{c['percent']}%"
        out.append(f"- **{label}:** {c['terms']} terms, {c['matched']} matched, {c['partial']} partial, "
                   f"{c['missing']} missing -> **{pct}** = {c['formula']}")
    out += ["", "| Term | Importance | Posting mentions | Status | Resume evidence |", "|---|---|---|---|---|"]
    for r in res["terms"]:
        if r["category"] == "soft" or not r["listed"]:
            continue
        ev = "-" if not r["evidence"] else f"L{r['evidence']['line']}: {r['evidence']['text'][:70]}"
        if r["via"]:
            ev += f" (via {r['via']})"
        out.append(f"| {r['term']} | {r['importance']} | {r['mentions']} | {r['status']} | {ev.replace('|', '/')} |")

    missing = [r for r in res["terms"] if r["listed"] and r["category"] != "soft" and r["status"] == "missing"]
    if missing:
        out += ["", "## Missing (ask the user; add only what is true)"]
        out += [f"- **{r['term']}** ({r['importance']}): \"{r['jd_line'][:110]}\"" for r in missing]
    partial = [r for r in res["terms"] if r["status"] == "partial"]
    if partial:
        out += ["", "## Partial (the resume shows it without naming it: use the posting's word if accurate)"]
        out += [f"- **{r['term']}** <- L{r['evidence']['line']} ({r['via']}): {r['evidence']['text'][:90]}" for r in partial]
    soft = [r for r in res["terms"] if r["category"] == "soft"]
    if soft:
        out += ["", "## Soft skills (prove these with a story or a result, not a keyword)"]
        out += [f"- {r['term']} ({r['status']})" for r in soft]
    unlisted = [r for r in res["terms"] if not r["listed"]]
    if unlisted:
        out += ["", "## Names not in the taxonomy (check by hand; not scored)"]
        out += [f"- {r['term']} ({r['importance']}, {r['status']})" for r in unlisted[:20]]
    if res["knockout_lines"]:
        out += ["", "## Possible knockout questions (eligibility rules an ATS can auto-reject on)"]
        out += [f"- {k[:140]}" for k in res["knockout_lines"]]
    out += ["", f"_{res['note']}_"]
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("resume")
    ap.add_argument("job")
    ap.add_argument("--company", help="employer name, so its own name is not read as a skill")
    ap.add_argument("--taxonomy", help="a different skills-taxonomy.json")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args(argv)
    try:
        res = analyse(args.resume, args.job, args.company, args.taxonomy)
    except InputError as exc:
        fail(str(exc))
    emit(res, args.json, render)
    return 0


if __name__ == "__main__":
    sys.exit(main())
