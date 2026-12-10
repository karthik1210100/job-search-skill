# Setup: workspace, master resume, evidence bank, preferences

Everything later stands on two files: the master resume and the evidence bank. A tailored
resume can only be as strong and as honest as the facts behind it. Ten minutes here saves
an hour per application and keeps every claim defensible in an interview.

## 1. Create the workspace

Ask where to keep the search (suggest `./job-search`). Then, from that folder:

```bash
python3 <skill>/scripts/tracker.py init
```

It creates `tracker.json`, `profile/` (evidence, stories, preferences and retracted-claim
templates), `applications/`, `targets.json`, and a `.gitignore` that ignores everything. It
never overwrites a file that exists.

## 2. The master resume (`profile/resume.md`)

Take whatever the user has: a .docx, a PDF, a LinkedIn export, or pasted text.

- Read .docx and .pdf with the scripts (`common.read_text`, or `ats_check.py`, which also reports
  layout problems). For a PDF, `pdftotext -layout` output is roughly what an ATS sees.
- Write it to `profile/resume.md` as plain markdown: `# Name`, a contact line, then `## Summary`,
  `## Skills`, `## Experience`, `## Education`, and so on. Each role is a line like
  `**Title** · Company · City · Mon YYYY – Mon YYYY`, with bullets under it.
- Copy facts **exactly**: employers, titles, dates, numbers, tools. Fix only typos and layout.
  This file is the user's record, not a draft, and tailoring never edits it.
- Run `ats_check.py profile/resume.md` and tell the user about anything critical.

## 3. The evidence bank (`profile/evidence.md`)

The resume holds what fits on two pages; the evidence bank holds everything true that might
matter for some job. Build it by interviewing the user one role at a time, starting with the
most recent. Ask a few questions per message, not twenty at once:

- What did you own, and what did the team do? (scope: *I*, *I led*, or *we*)
- What changed because of your work? Is there a number, and where does it come from?
- Which tools did you **build or configure** yourself, and which did you only **use**?
- What would a manager or a performance review say you were best at?
- Anything missing from the resume: side projects, open source, talks, certifications, awards,
  volunteer work, freelance work?

Write one entry per fact: claim, role and dates, scope, proof, confidence (verified, recalled,
or estimate) and tags. Keep the user's numbers exactly as given. An estimate is stored with
"about" and stays one in every document. If the user can't stand behind a figure, leave it out
and keep the qualitative claim.

Seed `profile/stories.md` as you go: when an answer has a situation, an action and a result,
it is a story. Note which evidence IDs it uses.

## 4. Preferences (`profile/preferences.json`)

These are the hard and soft constraints `fit_score.py` gates on. Ask for:

- target roles and seniority, locations, work model (remote, hybrid, on-site), time zone
- work authorization and whether sponsorship is needed
- pay floor (amount, currency, period); "prefer not to say" is fine, and leaves compensation unknown
- dealbreakers (the hard no's) versus preferences (nice to have)
- industries or company types to favour or avoid
- weights, if the user cares more about growth than pay, for example. Defaults are in the template.

## 5. Retracted claims (`profile/retracted.md`)

Whenever the user says a line is wrong ("I didn't lead that, I was on the team"), add the
claim to `retracted.md`, one claim per bullet. `claim_check.py --retracted` blocks it from
coming back in any wording, in any later document.

## 6. Hand-off

End setup with a short status: what exists, what is still thin (for example, "no numbers for
the 2021–2023 role yet"), and the next step the user asked for: a resume check, a job search,
or a tailored application.
