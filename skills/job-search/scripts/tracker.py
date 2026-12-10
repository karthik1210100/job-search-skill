#!/usr/bin/env python3
"""Application tracker: one JSON file holds every job, its status history, contacts and next step.

The tracker is what turns a pile of tabs into a pipeline. Every write goes through this script,
which validates status changes, keeps a full event history (so the funnel can be measured),
schedules follow-ups, and writes atomically under a lock with a .bak of the previous version.

Statuses (in pipeline order):
  discovered -> evaluating -> ready -> applied -> screening -> interviewing -> offer -> accepted
  closed:  rejected | withdrawn | ghosted | skipped | declined

Commands:
  init                      create tracker.json and the workspace folders (never overwrites)
  add                       add a job            (--company --role [--url --source --status ...])
  update ID                 change status/fields (--status applied --date 2026-12-10 --note ...)
  log ID                    record an event      (--type interview|followup|thank-you|contact|note)
  contact ID                add a person         (--name --role --channel)
  list | board | show ID    look at the pipeline
  due                       follow-ups, thank-yous, interview prep and stale items due now
  stats                     funnel, response rates by source and by fit tier
  digest                    due + upcoming + stats in one markdown page (for a daily run)
  export | import           CSV/markdown out, CSV from another tracker in (dry run by default)
  remove ID --yes           delete a row

Global options: --file PATH (default: tracker.json here or in a parent folder), --today YYYY-MM-DD,
--json. Run any command with -h for its options.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import shutil
import statistics
import sys
import time
from datetime import date, timedelta
from pathlib import Path

ORDER = ["discovered", "evaluating", "ready", "applied", "screening", "interviewing", "offer", "accepted"]
CLOSED = ["rejected", "withdrawn", "ghosted", "skipped", "declined"]
STATUSES = ORDER + CLOSED
ACTIVE = ORDER[:-1]
PRE_APPLY = ["discovered", "evaluating", "ready"]
POST_APPLY = ["applied", "screening", "interviewing", "offer", "accepted", "rejected", "ghosted", "declined"]
EVENT_TYPES = ["note", "interview", "followup", "thank-you", "contact"]
SCHEMA = 1
FOLLOW_UP_DAYS = 7
GHOST_DAYS = 21
STALE_DAYS = 7

DEFAULT_NEXT = {
    "discovered": ("Evaluate fit", 3),
    "evaluating": ("Decide: pursue, hold or skip", 2),
    "ready": ("Submit the application", 2),
    "applied": ("Follow up if there is no reply", FOLLOW_UP_DAYS),
    "screening": ("Prepare for the screen; thank-you within 24h after", None),
    "interviewing": ("Prepare; send thank-you notes within 24h of each round", None),
    "offer": ("Review the offer, negotiate, decide before the deadline", None),
}

STATUS_ALIASES = {
    "wishlist": "discovered", "saved": "discovered", "bookmarked": "discovered", "interested": "discovered",
    "to apply": "ready", "applying": "ready", "submitted": "applied", "applied": "applied",
    "phone screen": "screening", "recruiter screen": "screening", "screen": "screening", "assessment": "screening",
    "interview": "interviewing", "interviews": "interviewing", "onsite": "interviewing", "final round": "interviewing",
    "offer": "offer", "offered": "offer", "accepted": "accepted", "hired": "accepted",
    "rejected": "rejected", "declined by company": "rejected", "not selected": "rejected",
    "no response": "ghosted", "ghosted": "ghosted", "withdrew": "withdrawn", "withdrawn": "withdrawn",
    "not interested": "skipped", "skip": "skipped", "skipped": "skipped", "declined": "declined",
}


class TrackerError(Exception):
    pass


# ---------------------------------------------------------------- file handling

def find_tracker(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit)
    env = os.environ.get("JOB_TRACKER")
    if env:
        return Path(env)
    here = Path.cwd()
    for folder in [here, *here.parents]:
        if (folder / "tracker.json").exists():
            return folder / "tracker.json"
    return here / "tracker.json"


def load(path: Path) -> dict:
    if not path.exists():
        raise TrackerError(f"no tracker at {path}. Run `tracker.py init` in the workspace folder, or pass --file.")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        bak = path.with_suffix(".json.bak")
        hint = f" A backup of the previous version is at {bak}." if bak.exists() else ""
        raise TrackerError(f"{path} is not valid JSON ({exc}).{hint}") from exc
    validate(data, path)
    return data


def validate(data: dict, path: Path) -> None:
    if not isinstance(data, dict) or not isinstance(data.get("applications"), list):
        raise TrackerError(f"{path}: expected an object with an 'applications' list")
    seen = set()
    for i, app in enumerate(data["applications"]):
        for key in ("id", "company", "role", "status"):
            if not app.get(key):
                raise TrackerError(f"{path}: application #{i + 1} has no '{key}'")
        if app["status"] not in STATUSES:
            raise TrackerError(f"{path}: {app['id']} has unknown status '{app['status']}' (allowed: {', '.join(STATUSES)})")
        if app["id"] in seen:
            raise TrackerError(f"{path}: duplicate id '{app['id']}'")
        seen.add(app["id"])


class Lock:
    def __init__(self, path: Path, timeout: float = 10.0):
        self.lock = path.with_suffix(path.suffix + ".lock")
        self.timeout = timeout

    def __enter__(self):
        deadline = time.time() + self.timeout
        while True:
            try:
                fd = os.open(self.lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
                return self
            except FileExistsError:
                try:
                    if time.time() - self.lock.stat().st_mtime > 60:
                        self.lock.unlink()
                        continue
                except FileNotFoundError:
                    continue
                if time.time() > deadline:
                    raise TrackerError(f"tracker is locked by another process ({self.lock}); try again")
                time.sleep(0.1)

    def __exit__(self, *exc):
        try:
            self.lock.unlink()
        except FileNotFoundError:
            pass


def save(path: Path, data: dict) -> None:
    validate(data, path)
    if path.exists():
        shutil.copy2(path, path.with_suffix(".json.bak"))
    tmp = path.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


# ---------------------------------------------------------------- helpers

def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:40].rstrip("-") or "job"


def norm_url(url: str | None) -> str:
    if not url:
        return ""
    u = re.sub(r"[?#].*$", "", url.strip()).rstrip("/").lower()
    return re.sub(r"^https?://(www\.)?", "", u)


def parse_date(s: str | None, today: date) -> str:
    if not s:
        return today.isoformat()
    try:
        return date.fromisoformat(s).isoformat()
    except ValueError as exc:
        raise TrackerError(f"dates are YYYY-MM-DD, got '{s}'") from exc


def days_between(a: str, b: date) -> int:
    return (b - date.fromisoformat(a)).days


def get(data: dict, app_id: str) -> dict:
    for app in data["applications"]:
        if app["id"] == app_id:
            return app
    matches = [a for a in data["applications"] if app_id.lower() in a["id"]]
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise TrackerError(f"'{app_id}' matches several: {', '.join(a['id'] for a in matches)}")
    raise TrackerError(f"no application '{app_id}'. `tracker.py list` shows the ids.")


def check_transition(old: str, new: str, force: bool) -> None:
    if old == new or force:
        return
    ok = False
    if new in ("rejected", "withdrawn", "ghosted"):
        ok = old in ACTIVE
    elif new == "skipped":
        ok = old in PRE_APPLY
    elif new == "declined":
        ok = old == "offer"
    elif new == "accepted":
        ok = old == "offer"
    elif old in ORDER and new in ORDER:
        ok = ORDER.index(new) > ORDER.index(old)
    elif old == "ghosted":
        ok = new in ("screening", "interviewing", "offer")
    if not ok:
        raise TrackerError(f"can't move from '{old}' to '{new}'. If that is really what happened, add --force.")


def reached(app: dict) -> set[str]:
    stages = {app["status"]}
    for e in app.get("events", []):
        if e.get("type") == "status" and e.get("to"):
            stages.add(e["to"])
    return stages


def status_date(app: dict, status: str) -> str | None:
    for e in app.get("events", []):
        if e.get("type") == "status" and e.get("to") == status:
            return e["date"]
    return None


def set_next(app: dict, status: str, today: date, next_action: str | None, due: str | None) -> None:
    if next_action is not None or due is not None:
        if next_action is not None:
            app["next_action"] = next_action
        if due is not None:
            app["next_action_due"] = parse_date(due, today)
        return
    if status in CLOSED or status == "accepted":
        app["next_action"], app["next_action_due"] = "", None
        return
    action, days = DEFAULT_NEXT.get(status, ("", None))
    app["next_action"] = action
    app["next_action_due"] = (today + timedelta(days=days)).isoformat() if days else None


# ---------------------------------------------------------------- commands

TEMPLATES = {
    "profile/evidence.md": "evidence-bank-template.md",
    "profile/stories.md": "story-bank-template.md",
    "profile/preferences.json": "preferences-template.json",
    "profile/retracted.md": "retracted-template.md",
    "targets.json": "targets-example.json",
}


def cmd_init(args, path: Path, today: date) -> dict:
    root = path.parent
    created = []
    for folder in ("profile", "applications"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    assets = Path(__file__).resolve().parent.parent / "assets"
    for rel, tpl in TEMPLATES.items():
        dest = root / rel
        if not dest.exists() and (assets / tpl).exists():
            shutil.copy2(assets / tpl, dest)
            created.append(rel)
    if not path.exists():
        save(path, {"schema": SCHEMA, "created": today.isoformat(), "applications": []})
        created.append(path.name)
    gi = root / ".gitignore"
    if not gi.exists():
        gi.write_text("# personal job-search data: keep it out of public repos\n*\n!.gitignore\n", encoding="utf-8")
        created.append(".gitignore")
    return {"workspace": str(root), "created": created,
            "next": "Put your current resume at profile/resume.md (or .docx/.pdf), then fill profile/preferences.json."}


def cmd_add(args, path: Path, today: date) -> dict:
    data = load(path)
    status = args.status or "discovered"
    if status not in STATUSES:
        raise TrackerError(f"unknown status '{status}'")
    if not args.allow_duplicate:
        u = norm_url(args.url)
        for a in data["applications"]:
            if u and norm_url(a.get("url")) == u:
                raise TrackerError(f"already tracked as '{a['id']}' (same URL). Use update, or --allow-duplicate.")
            if a["company"].lower() == args.company.lower() and a["role"].lower() == args.role.lower() and a["status"] not in CLOSED:
                raise TrackerError(f"'{args.role}' at {args.company} is already tracked as '{a['id']}' "
                                   f"({a['status']}). Use update, or --allow-duplicate for a second requisition.")
    base = slug(f"{args.company} {args.role}")
    ids = {a["id"] for a in data["applications"]}
    app_id, n = base, 2
    while app_id in ids:
        app_id, n = f"{base}-{n}", n + 1
    when = parse_date(args.date, today)
    app = {
        "id": app_id, "company": args.company, "role": args.role, "url": args.url or "",
        "source": args.source or "", "location": args.location or "", "salary": args.salary or "",
        "status": status, "fit": {"score": args.fit_score, "tier": args.tier} if args.fit_score is not None or args.tier else None,
        "created": when, "updated": when, "applied_on": when if status in POST_APPLY else None,
        "next_action": "", "next_action_due": None, "contacts": [], "folder": f"applications/{app_id}",
        "notes": args.note or "",
        "events": [{"date": when, "type": "status", "from": None, "to": status, "note": args.note or ""}],
    }
    set_next(app, status, date.fromisoformat(when), args.next, args.due)
    with Lock(path):
        data = load(path)
        data["applications"].append(app)
        save(path, data)
    return {"added": app}


def cmd_update(args, path: Path, today: date) -> dict:
    with Lock(path):
        data = load(path)
        app = get(data, args.id)
        when = parse_date(args.date, today)
        changed = []
        if args.status:
            new = STATUS_ALIASES.get(args.status.lower(), args.status.lower())
            if new not in STATUSES:
                raise TrackerError(f"unknown status '{args.status}' (allowed: {', '.join(STATUSES)})")
            old = app["status"]
            check_transition(old, new, args.force)
            if new != old:
                app["status"] = new
                app["events"].append({"date": when, "type": "status", "from": old, "to": new, "note": args.note or ""})
                if new == "applied" and not app.get("applied_on"):
                    app["applied_on"] = when
                set_next(app, new, date.fromisoformat(when), args.next, args.due)
                changed.append(f"status {old} -> {new}")
        elif args.note:
            app["events"].append({"date": when, "type": "note", "note": args.note})
            changed.append("note")
        if not args.status and (args.next is not None or args.due is not None):
            set_next(app, app["status"], today, args.next, args.due)
            changed.append("next action")
        for field in ("url", "salary", "location", "source"):
            val = getattr(args, field)
            if val is not None:
                app[field] = val
                changed.append(field)
        if args.fit_score is not None or args.tier:
            fit = app.get("fit") or {}
            if args.fit_score is not None:
                fit["score"] = args.fit_score
            if args.tier:
                fit["tier"] = args.tier.upper()
            app["fit"] = fit
            changed.append("fit")
        if not changed:
            raise TrackerError("nothing to change: give --status, --note, --next/--due or a field")
        app["updated"] = when
        save(path, data)
    return {"updated": app["id"], "changes": changed, "status": app["status"],
            "next_action": app.get("next_action"), "next_action_due": app.get("next_action_due")}


def cmd_log(args, path: Path, today: date) -> dict:
    with Lock(path):
        data = load(path)
        app = get(data, args.id)
        when = parse_date(args.date, today)
        event = {"date": when, "type": args.type, "note": args.detail or ""}
        app["events"].append(event)
        app["updated"] = max(app.get("updated", when), today.isoformat())
        save(path, data)
    return {"logged": app["id"], "event": event}


def cmd_contact(args, path: Path, today: date) -> dict:
    with Lock(path):
        data = load(path)
        app = get(data, args.id)
        person = {"name": args.name, "role": args.role or "", "channel": args.channel or "",
                  "note": args.note or "", "last_contact": parse_date(args.date, today) if args.date else None}
        app.setdefault("contacts", []).append(person)
        app["updated"] = today.isoformat()
        save(path, data)
    return {"contact_added": app["id"], "contact": person}


def select(data: dict, args) -> list[dict]:
    apps = data["applications"]
    if getattr(args, "status", None):
        wanted = {s.strip() for s in args.status.split(",")}
        apps = [a for a in apps if a["status"] in wanted]
    if getattr(args, "active", False):
        apps = [a for a in apps if a["status"] in ACTIVE]
    if getattr(args, "closed", False):
        apps = [a for a in apps if a["status"] in CLOSED]
    if getattr(args, "tier", None):
        apps = [a for a in apps if (a.get("fit") or {}).get("tier") == args.tier.upper()]
    if getattr(args, "source", None):
        apps = [a for a in apps if a.get("source", "").lower() == args.source.lower()]
    return sorted(apps, key=lambda a: (STATUSES.index(a["status"]), a.get("next_action_due") or "9999", a["id"]))


def table(apps: list[dict]) -> str:
    if not apps:
        return "No applications match."
    rows = ["| ID | Company | Role | Status | Fit | Next | Due |", "|---|---|---|---|---|---|---|"]
    for a in apps:
        fit = a.get("fit") or {}
        fit_s = f"{fit.get('score', '')}{(' ' + fit['tier']) if fit.get('tier') else ''}".strip() or "-"
        rows.append(f"| {a['id']} | {a['company']} | {a['role']} | {a['status']} | {fit_s} | "
                    f"{a.get('next_action') or '-'} | {a.get('next_action_due') or '-'} |")
    return "\n".join(rows)


def cmd_list(args, path, today):
    return {"applications": select(load(path), args)}


def cmd_show(args, path, today):
    return {"application": get(load(path), args.id)}


def cmd_board(args, path, today):
    data = load(path)
    return {"board": {s: [f"{a['company']} - {a['role']}" for a in data["applications"] if a["status"] == s] for s in ACTIVE}}


def compute_due(data: dict, today: date, horizon: int = 0) -> list[dict]:
    items = []
    limit = today + timedelta(days=horizon)

    def add(app, kind, text, when=None, urgency="due"):
        items.append({"id": app["id"], "company": app["company"], "role": app["role"], "kind": kind,
                      "action": text, "date": when, "urgency": urgency})

    for a in data["applications"]:
        st = a["status"]
        events = a.get("events", [])
        if a.get("next_action_due") and st not in CLOSED:
            d = date.fromisoformat(a["next_action_due"])
            if d <= limit:
                add(a, "next-action", a.get("next_action") or "next step", a["next_action_due"],
                    "overdue" if d < today else "due")
        for e in events:
            if e.get("type") != "interview":
                continue
            d = date.fromisoformat(e["date"])
            if today <= d <= today + timedelta(days=max(horizon, 1)):
                add(a, "interview-prep", f"Prepare: {e.get('note') or 'interview'} on {e['date']}", e["date"])
            elif today - timedelta(days=3) <= d < today:
                later = [x for x in events if x.get("type") in ("thank-you", "followup") and x["date"] >= e["date"]]
                if not later:
                    add(a, "thank-you", f"Send a thank-you for: {e.get('note') or 'interview'} ({e['date']})", e["date"],
                        "overdue" if (today - d).days >= 1 else "due")
        if st == "applied":
            applied = a.get("applied_on") or status_date(a, "applied")
            if applied:
                followups = [x for x in events if x.get("type") == "followup" and x["date"] >= applied]
                last = max([x["date"] for x in events] + [applied])
                if not followups and days_between(applied, today) >= FOLLOW_UP_DAYS and a.get("next_action_due") is None:
                    add(a, "follow-up", f"No reply {days_between(applied, today)} days after applying: send one short follow-up")
                if followups and days_between(last, today) >= GHOST_DAYS - FOLLOW_UP_DAYS:
                    add(a, "ghosted?", f"Silent since {last}: mark ghosted, or send a final note and move on", last)
        if st in PRE_APPLY and days_between(a.get("updated", a["created"]), today) >= STALE_DAYS:
            add(a, "stale", f"Idle {days_between(a.get('updated', a['created']), today)} days at '{st}': apply or drop it")
        if st == "offer":
            add(a, "offer", a.get("next_action") or "Offer pending: review, negotiate, decide", a.get("next_action_due"))
    rank = {"overdue": 0, "due": 1}
    seen, unique = set(), []
    for it in sorted(items, key=lambda x: (rank[x["urgency"]], x["date"] or "", x["id"])):
        key = (it["id"], it["kind"], it["action"])
        if key not in seen:
            seen.add(key)
            unique.append(it)
    return unique


def cmd_due(args, path, today):
    return {"today": today.isoformat(), "due": compute_due(load(path), today, args.days)}


def rate(n: int, d: int) -> str:
    return f"{100 * n / d:.0f}% ({n}/{d})" if d else "n/a"


def compute_stats(data: dict, today: date) -> dict:
    apps = data["applications"]
    counts = {s: sum(a["status"] == s for a in apps) for s in STATUSES}
    applied = [a for a in apps if reached(a) & set(POST_APPLY)]
    responded = [a for a in applied if reached(a) & {"screening", "interviewing", "offer", "accepted", "rejected", "declined"}]
    interviewed = [a for a in applied if reached(a) & {"interviewing", "offer", "accepted", "declined"}]
    offers = [a for a in applied if reached(a) & {"offer", "accepted", "declined"}]
    waits = []
    for a in applied:
        start = a.get("applied_on") or status_date(a, "applied")
        firsts = [e["date"] for e in a.get("events", []) if e.get("type") == "status"
                  and e.get("to") in ("screening", "interviewing", "rejected") and start and e["date"] >= start]
        if start and firsts:
            waits.append(days_between(start, date.fromisoformat(min(firsts))))

    def group(key):
        out = {}
        for a in applied:
            k = (a.get(key) if key != "tier" else (a.get("fit") or {}).get("tier")) or "unknown"
            g = out.setdefault(k, {"applied": 0, "responded": 0, "interviews": 0})
            g["applied"] += 1
            g["responded"] += a in responded
            g["interviews"] += a in interviewed
        return {k: {**v, "response_rate": rate(v["responded"], v["applied"])} for k, v in sorted(out.items())}

    week_ago = (today - timedelta(days=7)).isoformat()
    return {
        "total": len(apps), "by_status": {k: v for k, v in counts.items() if v},
        "applied": len(applied), "response_rate": rate(len(responded), len(applied)),
        "interview_rate": rate(len(interviewed), len(applied)), "offer_rate": rate(len(offers), len(applied)),
        "median_days_to_first_response": statistics.median(waits) if waits else None,
        "by_source": group("source"), "by_tier": group("tier"),
        "last_7_days": {
            "applied": sum(1 for a in apps for e in a.get("events", []) if e.get("to") == "applied" and e["date"] >= week_ago),
            "followups": sum(1 for a in apps for e in a.get("events", []) if e.get("type") in ("followup", "thank-you") and e["date"] >= week_ago),
            "interviews": sum(1 for a in apps for e in a.get("events", []) if e.get("type") == "interview" and e["date"] >= week_ago),
        },
    }


def cmd_stats(args, path, today):
    return {"stats": compute_stats(load(path), today)}


def cmd_digest(args, path, today):
    data = load(path)
    return {"today": today.isoformat(), "due": compute_due(data, today, args.days),
            "active": [a for a in select(data, argparse.Namespace(active=True))], "stats": compute_stats(data, today)}


EXPORT_FIELDS = ["id", "company", "role", "status", "fit_score", "tier", "source", "location", "salary",
                 "applied_on", "next_action", "next_action_due", "url", "updated"]


def flat(a: dict) -> dict:
    fit = a.get("fit") or {}
    return {**{k: a.get(k, "") or "" for k in EXPORT_FIELDS}, "fit_score": fit.get("score") or "", "tier": fit.get("tier") or ""}


def cmd_export(args, path, today):
    apps = select(load(path), args)
    if args.format == "csv":
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=EXPORT_FIELDS)
        w.writeheader()
        for a in apps:
            w.writerow(flat(a))
        text = buf.getvalue()
    else:
        text = table(apps)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        return {"exported": len(apps), "file": args.out}
    return {"text": text}


HEADER_MAP = {
    "company": ["company", "employer", "organization", "organisation", "company name"],
    "role": ["role", "title", "job title", "position", "job"],
    "url": ["url", "link", "job url", "posting", "job link"],
    "status": ["status", "stage", "state"],
    "applied_on": ["applied", "applied on", "date applied", "application date", "date"],
    "source": ["source", "channel", "via"],
    "location": ["location", "city"],
    "salary": ["salary", "compensation", "pay"],
    "notes": ["notes", "note", "comments"],
}


def cmd_import(args, path, today):
    data = load(path)
    text = Path(args.csv).read_text(encoding="utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    cols = {}
    for field, names in HEADER_MAP.items():
        for h in reader.fieldnames or []:
            if h and h.strip().lower() in names:
                cols[field] = h
                break
    if "company" not in cols or "role" not in cols:
        raise TrackerError(f"the CSV needs company and role columns; found: {', '.join(reader.fieldnames or [])}")
    existing = {(a["company"].lower(), a["role"].lower()) for a in data["applications"]}
    existing_urls = {norm_url(a.get("url")) for a in data["applications"] if a.get("url")}
    ids = {a["id"] for a in data["applications"]}
    plan, skipped = [], []
    for row in reader:
        company = (row.get(cols["company"]) or "").strip()
        role = (row.get(cols["role"]) or "").strip()
        if not company or not role:
            continue
        url = (row.get(cols.get("url", ""), "") or "").strip()
        if (company.lower(), role.lower()) in existing or (url and norm_url(url) in existing_urls):
            skipped.append(f"{company} - {role}")
            continue
        raw_status = (row.get(cols.get("status", ""), "") or "").strip().lower()
        status = STATUS_ALIASES.get(raw_status, raw_status if raw_status in STATUSES else "discovered")
        applied = (row.get(cols.get("applied_on", ""), "") or "").strip()
        try:
            applied = date.fromisoformat(applied[:10]).isoformat() if applied else None
        except ValueError:
            applied = None
        base = slug(f"{company} {role}")
        app_id, n = base, 2
        while app_id in ids:
            app_id, n = f"{base}-{n}", n + 1
        ids.add(app_id)
        when = applied or today.isoformat()
        plan.append({"id": app_id, "company": company, "role": role, "url": url,
                     "source": (row.get(cols.get("source", ""), "") or "").strip(),
                     "location": (row.get(cols.get("location", ""), "") or "").strip(),
                     "salary": (row.get(cols.get("salary", ""), "") or "").strip(), "status": status, "fit": None,
                     "created": when, "updated": when, "applied_on": applied if status in POST_APPLY else None,
                     "next_action": "", "next_action_due": None, "contacts": [], "folder": f"applications/{app_id}",
                     "notes": (row.get(cols.get("notes", ""), "") or "").strip(),
                     "events": [{"date": when, "type": "status", "from": None, "to": status, "note": "imported"}]})
        existing.add((company.lower(), role.lower()))
    if args.commit and plan:
        with Lock(path):
            data = load(path)
            data["applications"].extend(plan)
            save(path, data)
    return {"would_add" if not args.commit else "added": [f"{p['id']} ({p['status']})" for p in plan],
            "skipped_duplicates": skipped, "committed": bool(args.commit)}


def cmd_remove(args, path, today):
    if not args.yes:
        raise TrackerError("removing deletes the row and its history; repeat with --yes once the user has confirmed")
    with Lock(path):
        data = load(path)
        app = get(data, args.id)
        data["applications"] = [a for a in data["applications"] if a["id"] != app["id"]]
        save(path, data)
    return {"removed": app["id"]}


# ---------------------------------------------------------------- rendering

def render(cmd: str, res: dict) -> str:
    if cmd == "list":
        return table(res["applications"])
    if cmd == "board":
        return "\n".join(f"{s.upper()} ({len(v)})" + "".join(f"\n  - {x}" for x in v) for s, v in res["board"].items())
    if cmd == "show":
        a = res["application"]
        lines = [f"# {a['role']} at {a['company']} ({a['id']})", f"Status: {a['status']}  |  Fit: {a.get('fit') or '-'}",
                 f"URL: {a.get('url') or '-'}  |  Source: {a.get('source') or '-'}  |  Location: {a.get('location') or '-'}",
                 f"Next: {a.get('next_action') or '-'} (due {a.get('next_action_due') or '-'})", f"Folder: {a.get('folder')}"]
        if a.get("contacts"):
            lines.append("Contacts: " + "; ".join(f"{c['name']} ({c.get('role') or c.get('channel') or '-'})" for c in a["contacts"]))
        lines.append("History:")
        for e in a.get("events", []):
            what = f"{e.get('from') or 'new'} -> {e['to']}" if e["type"] == "status" else e["type"]
            lines.append(f"  {e['date']}  {what}  {e.get('note') or ''}".rstrip())
        return "\n".join(lines)
    if cmd in ("due", "digest"):
        out = [f"# Due as of {res['today']}"] if cmd == "due" else [f"# Job search digest, {res['today']}", "", "## Due"]
        if not res["due"]:
            out.append("Nothing due.")
        for it in res["due"]:
            mark = "OVERDUE" if it["urgency"] == "overdue" else "due"
            out.append(f"- [{mark}] **{it['company']} - {it['role']}** ({it['id']}): {it['action']}"
                       + (f" [{it['date']}]" if it.get("date") else ""))
        if cmd == "digest":
            out += ["", "## Active pipeline", table(res["active"]), "", "## Funnel", render("stats", {"stats": res["stats"]})]
        return "\n".join(out)
    if cmd == "stats":
        s = res["stats"]
        out = [f"- Applications: {s['total']} tracked, {s['applied']} applied",
               f"- Response rate: {s['response_rate']} | interview rate: {s['interview_rate']} | offer rate: {s['offer_rate']}",
               f"- Median days to first response: {s['median_days_to_first_response'] if s['median_days_to_first_response'] is not None else 'n/a'}",
               f"- Last 7 days: {s['last_7_days']['applied']} applied, {s['last_7_days']['followups']} follow-ups, "
               f"{s['last_7_days']['interviews']} interviews",
               "- By status: " + (", ".join(f"{k} {v}" for k, v in s["by_status"].items()) or "none")]
        for key, label in (("by_source", "source"), ("by_tier", "fit tier")):
            if s[key]:
                out.append(f"- Response by {label}: " + ", ".join(f"{k} {v['response_rate']}" for k, v in s[key].items()))
        return "\n".join(out)
    if cmd == "export" and "text" in res:
        return res["text"]
    if cmd == "add":
        a = res["added"]
        return f"Added {a['id']} ({a['status']}). Next: {a['next_action'] or '-'} (due {a['next_action_due'] or '-'})"
    if cmd == "update":
        return (f"Updated {res['updated']}: {', '.join(res['changes'])}. Status {res['status']}. "
                f"Next: {res['next_action'] or '-'} (due {res['next_action_due'] or '-'})")
    if cmd == "log":
        e = res["event"]
        return f"Logged {e['type']} for {res['logged']} on {e['date']}: {e['note']}"
    if cmd == "contact":
        return f"Added contact {res['contact']['name']} to {res['contact_added']}"
    if cmd == "init":
        made = ", ".join(res["created"]) or "nothing (everything already existed)"
        return f"Workspace {res['workspace']}: created {made}.\n{res['next']}"
    if cmd == "import":
        key = "added" if res["committed"] else "would_add"
        head = "Imported" if res["committed"] else "Dry run, would import"
        lines = [f"{head} {len(res[key])} row(s):"] + [f"  {x}" for x in res[key]]
        if res["skipped_duplicates"]:
            lines.append(f"Skipped {len(res['skipped_duplicates'])} already tracked: " + ", ".join(res["skipped_duplicates"]))
        if not res["committed"] and res[key]:
            lines.append("Run again with --commit to write them.")
        return "\n".join(lines)
    if cmd == "remove":
        return f"Removed {res['removed']}"
    return json.dumps(res, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------- CLI

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog="\n\n".join(__doc__.split("\n\n")[2:]))
    ap.add_argument("--file", help="tracker.json path (default: here or a parent folder; or $JOB_TRACKER)")
    ap.add_argument("--today", help="treat this date as today (YYYY-MM-DD)")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="create tracker.json and workspace folders")

    p = sub.add_parser("add", help="add a job")
    p.add_argument("--company", required=True)
    p.add_argument("--role", required=True)
    for opt in ("--url", "--source", "--location", "--salary", "--note", "--next", "--due", "--date", "--tier"):
        p.add_argument(opt)
    p.add_argument("--status", choices=STATUSES)
    p.add_argument("--fit-score", type=int)
    p.add_argument("--allow-duplicate", action="store_true")

    p = sub.add_parser("update", help="change status or fields")
    p.add_argument("id")
    for opt in ("--status", "--date", "--note", "--next", "--due", "--url", "--salary", "--location", "--source", "--tier"):
        p.add_argument(opt)
    p.add_argument("--fit-score", type=int)
    p.add_argument("--force", action="store_true", help="allow an unusual status move")

    p = sub.add_parser("log", help="record an event")
    p.add_argument("id")
    p.add_argument("--type", required=True, choices=EVENT_TYPES)
    p.add_argument("--detail")
    p.add_argument("--date", help="when it happens or happened (interviews: the interview date)")

    p = sub.add_parser("contact", help="add a contact to an application")
    p.add_argument("id")
    p.add_argument("--name", required=True)
    for opt in ("--role", "--channel", "--note", "--date"):
        p.add_argument(opt)

    for name in ("list", "export"):
        p = sub.add_parser(name)
        p.add_argument("--status", help="comma-separated statuses")
        p.add_argument("--active", action="store_true")
        p.add_argument("--closed", action="store_true")
        p.add_argument("--tier")
        p.add_argument("--source")
        if name == "export":
            p.add_argument("--format", choices=["csv", "md"], default="csv")
            p.add_argument("--out")
    sub.add_parser("board")
    p = sub.add_parser("show")
    p.add_argument("id")
    for name in ("due", "digest"):
        p = sub.add_parser(name)
        p.add_argument("--days", type=int, default=0, help="also include what falls due in the next N days")
    sub.add_parser("stats")
    p = sub.add_parser("import", help="import a CSV from a spreadsheet or another tracker")
    p.add_argument("csv")
    p.add_argument("--commit", action="store_true", help="write the rows (default is a dry run)")
    p = sub.add_parser("remove")
    p.add_argument("id")
    p.add_argument("--yes", action="store_true")
    return ap


COMMANDS = {"init": cmd_init, "add": cmd_add, "update": cmd_update, "log": cmd_log, "contact": cmd_contact,
            "list": cmd_list, "show": cmd_show, "board": cmd_board, "due": cmd_due, "stats": cmd_stats,
            "digest": cmd_digest, "export": cmd_export, "import": cmd_import, "remove": cmd_remove}


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        today = date.fromisoformat(args.today) if args.today else date.today()
        path = find_tracker(args.file)
        res = COMMANDS[args.cmd](args, path, today)
    except (TrackerError, ValueError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False, default=str))
    else:
        print(render(args.cmd, res))
    return 0


if __name__ == "__main__":
    sys.exit(main())
