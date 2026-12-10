#!/usr/bin/env python3
"""Deterministic truth check: does every hard fact in a tailored document trace to the user's sources?

A tailored resume, cover letter or answer may reorder and reword, but it may not invent. This
script compares the draft with the source documents (master resume, evidence bank, story bank)
and reports, line by line:

  ERROR  a number that appears in no source               ("cut costs 35%" when no source says 35%)
  ERROR  a skill or tool from the taxonomy no source names ("Kubernetes" in the draft only)
  ERROR  a date range no source has                       (stretched or invented tenure)
  ERROR  a retracted claim, in any wording                (from retracted.md)
  WARN   a capitalised name no source has                 (a new employer, product or tool)
  WARN   a strong verb on a tool the sources only "used"  (use is not authorship)

It catches the fabrications that do the most damage and are easiest to miss. It cannot judge
meaning, so a clean result still needs the semantic pass described in references/tailoring.md.

Usage:
  claim_check.py DRAFT --source resume.md [--source evidence.md ...] [--retracted retracted.md]
                 [--allow "Northwind Labs,Senior Backend Engineer"] [--json]
Exit status: 1 when any ERROR is found, else 0.
"""
from __future__ import annotations

import argparse
import re
import sys

from common import (InputError, content_words, date_ranges, emit, fail, load_taxonomy, normalize,
                    numbers_in, read_text, stem, strip_markdown, words_to_digits)

STRONG_VERBS = re.compile(r"\b(built|build|architected|designed|implemented|developed|created|engineered|"
                          r"launched|founded|established|spearheaded|owned|led|configured|set up|deployed|"
                          r"migrated|automated|wrote|authored|introduced|rolled out|drove|headed)\b", re.I)
WEAK_CONTEXT = re.compile(r"\b(used|using|familiar|familiarity|exposure|exposed|assisted|supported|helped|"
                          r"worked with|contributed|maintained by|learning|coursework|basic|introductory)\b", re.I)
CAP_STOP = set("""I A An The And Or But For With From Into Over Under This That These Those Our Your My We You
They He She It As At By In Of On To Up Via Per Led Built Cut Ran Drove Owned Shipped Designed Created Managed
Improved Reduced Increased Delivered Launched Developed Wrote Added Mentored Partnered Worked Used Present
Current Summary Skills Experience Education Projects Certifications Languages Interests Profile Objective
Dear Sincerely Regards Thank Thanks Hello Hi Best Kind Yours Senior Junior Lead Principal Staff Remote Hybrid
Jan Feb Mar Apr May Jun Jul Aug Sep Sept Oct Nov Dec January February March April June July August September
October November December Monday Tuesday Wednesday Thursday Friday Mr Ms Mrs Dr Hiring Team Manager
Committee Recruiter Recruiting Talent Acquisition Department Company Role Position Job Application Resume
Cover Letter Re Subject Email Phone Mobile Address Location Portfolio Website References Available Request""".split())


def source_corpus(paths: list[str]) -> tuple[str, list[str]]:
    texts = [normalize(read_text(p)) for p in paths]
    joined = "\n".join(texts)
    return joined, [strip_markdown(ln) for ln in joined.splitlines()]


def number_key(n: dict) -> tuple[str, float]:
    return (n["kind"] if n["kind"] != "plain" else "plain", round(n["value"], 4))


def check_numbers(draft_lines, source_text) -> list[dict]:
    src = words_to_digits(source_text)
    src_keys = {number_key(n) for n in numbers_in(src)}
    src_values = {round(n["value"], 4) for n in numbers_in(src)}
    found = []
    for i, ln in draft_lines:
        for raw, _, _ in date_ranges(ln):  # date ranges have their own check
            ln = normalize(ln).replace(raw, " ")
        for n in numbers_in(words_to_digits(ln)):
            key = number_key(n)
            if key in src_keys:
                continue
            if n["kind"] == "plain" and round(n["value"], 4) in src_values:
                continue  # "3 engineers" when the source says "3+" or "$3M" mentions 3: not an invention
            found.append({"severity": "error", "check": "number", "line": i, "claim": n["raw"], "text": ln,
                          "why": f"{n['raw']} ({n['kind']}) appears in no source document"})
    return found


def check_terms(draft_lines, source_lines, terms, allow) -> list[dict]:
    implied_by: dict[str, list] = {}
    for t in terms:
        for target in t.implies:
            implied_by.setdefault(target, []).append(t)
    found, seen = [], set()
    for t in terms:
        if t.name.lower() in allow:
            continue
        hits = [(i, ln) for i, ln in draft_lines if t.search(ln)]
        if not hits or any(t.search(s) for s in source_lines):
            continue
        # naming the general term for a specific one the sources show (AWS for EC2, CI/CD for Jenkins) is fine
        if any(o.search(s) for o in implied_by.get(t.name, []) for s in source_lines):
            continue
        if t.name in seen:
            continue
        seen.add(t.name)
        i, ln = hits[0]
        found.append({"severity": "error", "check": "skill", "line": i, "claim": t.name, "text": ln,
                      "why": f"'{t.name}' is named in the draft but in no source document"})
    return found


def check_dates(draft_lines, source_text) -> list[dict]:
    src = {(s, e) for _, s, e in date_ranges(source_text)}
    found = []
    for i, ln in draft_lines:
        for raw, s, e in date_ranges(ln):
            ok = (s, e) in src or any(s[:4] == a[:4] and e[:4] == b[:4] and (len(s) == 4 or len(a) == 4) for a, b in src)
            if not ok:
                found.append({"severity": "error", "check": "dates", "line": i, "claim": raw, "text": ln,
                              "why": f"date range '{raw}' does not match any range in the sources"})
    return found


def check_retracted(draft_lines, retracted_path: str | None) -> list[dict]:
    if not retracted_path:
        return []
    claims = []
    for ln in read_text(retracted_path).splitlines():
        c = strip_markdown(ln)
        if c and not c.startswith(("#", ">")) and len(content_words(c)) >= 2:
            claims.append(c)
    found = []
    for claim in claims:
        cw = {stem(w) for w in content_words(claim)}
        nums = {round(n["value"], 4) for n in numbers_in(claim)}
        for i, ln in draft_lines:
            lw = {stem(w) for w in content_words(ln)}
            overlap = len(cw & lw) / max(len(cw), 1)
            num_hit = bool(nums) and nums <= {round(n["value"], 4) for n in numbers_in(ln)}
            if overlap >= 0.7 or (num_hit and overlap >= 0.4):
                found.append({"severity": "error", "check": "retracted", "line": i, "claim": claim, "text": ln,
                              "why": "matches a claim the user retracted"})
                break
    return found


def check_names(draft_lines, source_text, allow, terms) -> list[dict]:
    src_lower = source_text.lower()
    found, seen = [], set()
    for i, ln in draft_lines:
        for m in re.finditer(r"(?<![\w.@/])([A-Z][A-Za-z0-9&+#.\-]*[A-Za-z0-9+#](?:\s+[A-Z][A-Za-z0-9&+#.\-]*[A-Za-z0-9+#]){0,3})", ln):
            phrase = m.group(1)
            words = [w for w in phrase.split() if w not in CAP_STOP]
            if not words:
                continue
            at_start = m.start() == 0 or ln[:m.start()].rstrip().endswith((".", ":", "-", "•", "|", "·"))
            if at_start and len(phrase.split()) == 1:
                continue  # a capitalised first word is grammar, not a name
            unknown = []
            for w in words:
                key = w.lower().strip(".-")
                if len(key) < 2 or key in allow or key in src_lower or any(t.search(w) for t in terms):
                    continue  # skills are the skill check's job
                unknown.append(w)
            if not unknown or phrase.lower() in seen:
                continue
            seen.add(phrase.lower())
            found.append({"severity": "warn", "check": "name", "line": i, "claim": phrase, "text": ln,
                          "why": f"'{phrase}' is not in any source ({', '.join(unknown)} unknown); confirm it is real and the user's"})
    return found


def check_authorship(draft_lines, source_lines, terms) -> list[dict]:
    found = []
    for i, ln in draft_lines:
        if not STRONG_VERBS.search(ln):
            continue
        for t in terms:
            if not t.search(ln):
                continue
            src_hits = [s for s in source_lines if t.search(s)]
            if src_hits and not any(STRONG_VERBS.search(s) for s in src_hits) and any(WEAK_CONTEXT.search(s) for s in src_hits):
                found.append({"severity": "warn", "check": "authorship", "line": i, "claim": t.name, "text": ln,
                              "why": f"sources only show using '{t.name}' (\"{src_hits[0][:80]}\"); the draft claims building or leading it"})
    return found


def run(draft: str, sources: list[str], retracted: str | None = None, allow: str = "",
        taxonomy: str | None = None) -> dict:
    if not sources:
        raise InputError("give at least one --source (the master resume, evidence bank or story bank)")
    terms = load_taxonomy(taxonomy)
    allow_set = {a.strip().lower() for a in re.split(r"[,;]", allow) if a.strip()}
    allow_set |= {w.lower() for a in allow_set for w in a.split()}
    source_text, source_lines = source_corpus(sources)
    draft_text = normalize(read_text(draft))
    draft_lines = [(i, strip_markdown(ln)) for i, ln in enumerate(draft_text.splitlines(), 1) if strip_markdown(ln)]
    findings = (check_numbers(draft_lines, source_text) + check_terms(draft_lines, source_lines, terms, allow_set)
                + check_dates(draft_lines, source_text) + check_retracted(draft_lines, retracted)
                + check_names(draft_lines, source_text, allow_set, terms) + check_authorship(draft_lines, source_lines, terms))
    findings.sort(key=lambda f: (f["severity"] != "error", f["line"]))
    errors = sum(f["severity"] == "error" for f in findings)
    return {"draft": draft, "sources": sources, "errors": errors, "warnings": len(findings) - errors,
            "verdict": "traceable" if not errors else "unsupported claims found", "findings": findings}


def render(res: dict) -> str:
    out = [f"# Claim check: {res['draft']}", f"Sources: {', '.join(res['sources'])}", "",
           f"**{res['verdict']}**: {res['errors']} errors, {res['warnings']} warnings", ""]
    for f in res["findings"]:
        out.append(f"- **{f['severity'].upper()}** [{f['check']}] line {f['line']}: {f['why']}\n  > {f['text'][:140]}")
    if not res["findings"]:
        out.append("Every number, skill, date range and name in the draft appears in a source.")
    out += ["", "_Fix each error by removing the claim or by adding real evidence to the sources (with the user). "
                "A clean result still needs the meaning check: scope, ownership, 'we' vs 'I'._"]
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("draft", help="the tailored resume, cover letter or answers file")
    ap.add_argument("--source", action="append", default=[], help="a source of truth; repeat for several")
    ap.add_argument("--retracted", help="retracted.md: claims the user withdrew")
    ap.add_argument("--allow", default="", help="comma-separated names the draft may use (target company, role title)")
    ap.add_argument("--taxonomy")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        res = run(args.draft, args.source, args.retracted, args.allow, args.taxonomy)
    except InputError as exc:
        fail(str(exc))
    emit(res, args.json, render)
    return 1 if res["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
