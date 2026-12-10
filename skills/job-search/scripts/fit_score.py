#!/usr/bin/env python3
"""Weighted, evidence-gated fit score for one job, so every posting is judged on the same scale.

You (the agent) read the posting and the user's evidence and fill a fit.json: each requirement
with its status and the evidence for it, a 0-5 rating per dimension, and the user's constraints.
This script does the arithmetic and enforces the rules, so the result does not drift from one
job to the next or bend toward what the user hopes to hear:

  * a requirement marked met or partial with no evidence counts as unknown, not as a match;
  * unknowns lower the confidence, never raise the score;
  * a hard constraint that conflicts (location, work authorization, pay floor) means skip,
    however good the rest looks; one unclear hard constraint means hold;
  * one missing must-have caps the tier at B, two or more cap it at C.

Tiers: A >= 80 apply first | B >= 65 apply, tailored | C >= 50 stretch: only with a referral or
a strong angle | D < 50 skip.

Usage:
  fit_score.py FIT_JSON [--prefs preferences.json] [--json]
  fit_score.py --template            print an empty fit.json to fill in
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from common import InputError, emit, fail

STATUS_VALUE = {"met": 1.0, "partial": 0.5, "missing": 0.0, "unknown": 0.0}
IMPORTANCE_WEIGHT = {"must": 2.0, "nice": 1.0}
DEFAULT_WEIGHTS = {"requirements": 0.55, "role_match": 0.15, "level": 0.10, "compensation": 0.10,
                   "location": 0.05, "growth": 0.05, "company": 0.0}
TIERS = [(80, "A", "apply first"), (65, "B", "apply, tailored"),
         (50, "C", "stretch: apply only with a referral or a strong angle"), (0, "D", "skip")]

TEMPLATE = {
    "job": {"company": "", "role": "", "url": "", "id": ""},
    "requirements": [
        {"requirement": "5+ years of backend development", "importance": "must",
         "status": "met | partial | missing | unknown", "evidence": "resume.md L12: Software Engineer, Mar 2020 - Present"}
    ],
    "dimensions": {
        "role_match": {"score": None, "note": "0-5: how close is the work to what the user wants next"},
        "level": {"score": None, "note": "0-5: seniority and scope versus the user's level"},
        "compensation": {"score": None, "note": "0-5 versus the user's floor; null when the posting gives no pay"},
        "location": {"score": None, "note": "0-5: work model, commute, time zone"},
        "growth": {"score": None, "note": "0-5: skills, domain or title the user wants to grow into"},
        "company": {"score": None, "note": "0-5: stage, stability, values signals from research"},
    },
    "constraints": [
        {"name": "work authorization", "status": "meets | conflicts | unclear", "hard": True, "note": ""}
    ],
}


def load_json(path: str) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise InputError(f"file not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise InputError(f"{path} is not valid JSON: {exc}") from exc


def score(fit: dict, prefs: dict | None = None) -> dict:
    weights = dict(DEFAULT_WEIGHTS)
    weights.update((prefs or {}).get("weights", {}))
    notes: list[str] = []

    reqs = fit.get("requirements", [])
    if not reqs:
        raise InputError("fit.json has no requirements; list what the posting asks for, one per row")
    total_w = earned = unknown_w = 0.0
    must_missing, req_rows = [], []
    for r in reqs:
        imp = str(r.get("importance", "must")).lower()
        status = str(r.get("status", "unknown")).lower()
        if imp not in IMPORTANCE_WEIGHT:
            raise InputError(f"requirement '{r.get('requirement')}': importance must be must or nice, not '{imp}'")
        if status not in STATUS_VALUE:
            raise InputError(f"requirement '{r.get('requirement')}': status must be met, partial, missing or unknown")
        evidence = str(r.get("evidence") or "").strip()
        effective = status
        if status in ("met", "partial") and not evidence:
            effective = "unknown"
            notes.append(f"'{r.get('requirement')}' was marked {status} with no evidence: counted as unknown")
        w = IMPORTANCE_WEIGHT[imp]
        total_w += w
        earned += w * STATUS_VALUE[effective]
        if effective == "unknown":
            unknown_w += w
        if imp == "must" and effective == "missing":
            must_missing.append(r.get("requirement", "?"))
        req_rows.append({"requirement": r.get("requirement", ""), "importance": imp, "status": effective,
                         "evidence": evidence})
    req_pct = 100 * earned / total_w

    parts = {"requirements": req_pct}
    dims = fit.get("dimensions", {})
    unknown_dims = []
    for name, d in dims.items():
        val = d.get("score") if isinstance(d, dict) else d
        if val is None:
            unknown_dims.append(name)
            continue
        if not isinstance(val, (int, float)) or not 0 <= val <= 5:
            raise InputError(f"dimension '{name}': score must be a number from 0 to 5 or null")
        parts[name] = 20.0 * val
    used = {k: weights.get(k, 0.0) for k in parts if weights.get(k, 0.0) > 0}
    wsum = sum(used.values())
    overall = sum(parts[k] * w for k, w in used.items()) / wsum if wsum else req_pct

    unknown_share = (unknown_w / total_w) * weights["requirements"] + sum(weights.get(n, 0.0) for n in unknown_dims)
    unknown_share /= max(sum(w for w in weights.values() if w > 0), 1e-9)
    confidence = "high" if unknown_share < 0.15 else "medium" if unknown_share < 0.35 else "low"

    tier, action = next((t, a) for floor, t, a in TIERS if overall >= floor)
    cap = None
    if len(must_missing) >= 2:
        cap = "C"
    elif len(must_missing) == 1:
        cap = "B"
    if cap and "ABCD".index(tier) < "ABCD".index(cap):
        notes.append(f"tier capped at {cap}: missing must-have(s): {', '.join(must_missing)}")
        tier = cap
        action = next(a for _, t, a in TIERS if t == cap)

    decision = {"A": "pursue", "B": "pursue", "C": "stretch", "D": "skip"}[tier]
    conflicts = [c for c in fit.get("constraints", []) if c.get("status") == "conflicts" and c.get("hard", True)]
    unclear = [c for c in fit.get("constraints", []) if c.get("status") == "unclear" and c.get("hard", True)]
    if conflicts:
        decision = "skip"
        action = "skip: " + "; ".join(f"{c.get('name')} conflicts ({c.get('note', '')})".rstrip(" ()") for c in conflicts)
    elif unclear and decision != "skip":
        decision = "hold"
        action = "hold: first find out " + "; ".join(c.get("name", "?") for c in unclear)

    return {
        "job": fit.get("job", {}),
        "score": round(overall),
        "tier": tier,
        "decision": decision,
        "action": action,
        "confidence": confidence,
        "parts": {k: round(v) for k, v in parts.items()},
        "weights_used": {k: round(w / wsum, 3) for k, w in used.items()} if wsum else {},
        "requirements": req_rows,
        "must_missing": must_missing,
        "unknown_dimensions": unknown_dims,
        "constraints": fit.get("constraints", []),
        "notes": notes,
    }


def render(res: dict) -> str:
    job = res["job"]
    title = " at ".join(x for x in (job.get("role"), job.get("company")) if x) or "this job"
    out = [f"# Fit: {title}", "",
           f"**{res['score']}/100 · tier {res['tier']} · {res['decision'].upper()}** ({res['action']}); "
           f"confidence {res['confidence']}", "",
           "| Part | Score | Weight |", "|---|---|---|"]
    for k, v in res["parts"].items():
        out.append(f"| {k} | {v} | {res['weights_used'].get(k, 0):.0%} |")
    out += ["", "| Requirement | Importance | Status | Evidence |", "|---|---|---|---|"]
    for r in res["requirements"]:
        out.append(f"| {r['requirement']} | {r['importance']} | {r['status']} | {r['evidence'] or '-'} |")
    if res["constraints"]:
        out += ["", "| Constraint | Status | Hard | Note |", "|---|---|---|---|"]
        for c in res["constraints"]:
            out.append(f"| {c.get('name')} | {c.get('status')} | {'yes' if c.get('hard', True) else 'no'} | {c.get('note', '')} |")
    if res["unknown_dimensions"]:
        out += ["", f"Unknown (left out of the score, lowers confidence): {', '.join(res['unknown_dimensions'])}"]
    if res["notes"]:
        out += ["", "Notes:"] + [f"- {n}" for n in res["notes"]]
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("fit", nargs="?", help="fit.json for one job")
    ap.add_argument("--prefs", help="preferences.json (its 'weights' override the defaults)")
    ap.add_argument("--template", action="store_true", help="print an empty fit.json")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if args.template:
        print(json.dumps(TEMPLATE, indent=2))
        return 0
    if not args.fit:
        ap.error("give a fit.json, or --template")
    try:
        res = score(load_json(args.fit), load_json(args.prefs) if args.prefs else None)
    except InputError as exc:
        fail(str(exc))
    emit(res, args.json, render)
    return 0


if __name__ == "__main__":
    sys.exit(main())
