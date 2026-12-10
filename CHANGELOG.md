# Changelog

## 1.0.0 — 2026-12-10

First release.

### Added
- **`job-search` skill** with one router (`SKILL.md`) and eight module guides: setup, ATS resume,
  discovery and fit, tailoring, applications, tracking, interview prep, networking.
- **Scripts** (Python 3.9+, standard library only): `ats_check.py`, `keyword_match.py`,
  `fit_score.py`, `claim_check.py`, `tracker.py`, `discover.py`, `export_docx.py`, plus a
  414-term skills taxonomy with aliases and "implies" links.
- **`application-tracker` agent** for Claude Code: updates the tracker from reported events and
  pasted emails, lists what is due, drafts follow-ups, runs weekly reviews.
- **Eval cases** in `claude plugin eval` format and a unit-test suite run in CI.
