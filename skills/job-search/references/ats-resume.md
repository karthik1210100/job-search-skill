# ATS-friendly resume

## What an ATS actually does

An applicant tracking system (Workday, Greenhouse, Lever, iCIMS, Ashby, SmartRecruiters and
others) **parses** the file into fields (name, contact, jobs, dates, education, skills),
**stores** them, lets recruiters **search and filter** by keyword, title, location and answers,
and moves candidates through stages. Three things follow, and they are the whole of "ATS
optimization":

1. **Parsing breaks on layout, not on wording.** Tables, text boxes, columns, headers and
   footers, images, icons and odd fonts scramble or drop text. A recruiter then sees garbage or
   an empty field, or never finds the candidate in a search.
2. **Recruiters search the posting's own words.** A true skill written differently ("Postgres"
   for "PostgreSQL", "K8s" for "Kubernetes", "PM" for "product management") can miss a search.
   Use the posting's term where the user really has the skill. Write an acronym out once, with
   the acronym after it.
3. **Knockout questions really auto-reject.** Work authorization, location, years of
   experience, degree, clearance and salary range can be configured as automatic rejections.
   These deserve more care than keyword density. `keyword_match.py` lists the knockout lines it
   finds in a posting.

What is **not** true: that a hidden "ATS score" rejects most resumes for their wording, or that
a "match %" from a resume-scanner site is what employers see. Tell users this plainly. It
saves them from keyword stuffing and white-text tricks, which show up in the parsed text a
recruiter reads and look like gaming. Some systems do rank applicants, which is one more
reason the honest version should be clear and complete. Gaming the ranking doesn't help.

## The format that parses everywhere

- One column. Real paragraphs and real bullet lists. No tables, text boxes, columns, sidebars,
  graphics, skill bars, icons or photos (photos only where local norms expect them, as in parts
  of Europe; ask the user's target market).
- Name alone on the first line. Email, phone, city and country, and one or two plain-text links
  (LinkedIn, portfolio, GitHub) go in the **body**, not in the page header or footer.
- Standard headings: Summary, Skills, Experience (or Work Experience), Projects, Education,
  Certifications. Creative headings ("My Journey") misfile sections.
- One date format everywhere: `Mar 2022 – Present` is safest. Every role has start and end.
- Each role as `Title · Company · City · Dates`, with 3 to 6 bullets.
- File: .docx is the most reliably parsed. A text-based PDF is fine where PDF is asked for; never
  a scanned or image PDF. Name it `Firstname-Lastname-Resume.docx`.
- Length: one page for early career, two for most experienced people. More only for academic CVs
  or where the market expects it.

Use `export_docx.py` to produce the file from markdown. It writes exactly this format, and
`ats_check.py` should then pass it.

## The content standard

- **Bullets: action + what + result.** "Cut p95 latency of the rates API from 900 ms to 240 ms by
  adding Redis caching" beats "Responsible for performance." Put the result first when it is the
  strongest part.
- **Numbers only if they are real.** Volume, time, money, size, percentage, ranking: only from
  the evidence bank or the user. When there is no number, give scope or a concrete outcome
  ("adopted by all four regional teams"). Never estimate a number into a resume.
- **Scope words are claims too.** *Led*, *owned*, *built*, *architected* versus *contributed*,
  *helped*, *used*: keep the one the evidence supports. "We" work stays team work.
- **Summary:** two or three lines: who the user is for this kind of role, their strongest
  evidence, and the domain. No "results-driven team player".
- **Skills section:** grouped (Languages, Frameworks, Data, Cloud, Tools), listing only what the
  user can discuss in an interview, in the posting's spelling where it is the same thing.
- **Cut** duties without outcomes, school projects once there is professional evidence, skills
  nobody would hire the user for, "References available on request", and personal data like date
  of birth, marital status or national ID unless the target market requires it.

## Workflow: check, fix, verify

1. `ats_check.py <resume>`: fix every **critical** finding, then the cheap warnings. Each
   finding carries its fix.
2. Against a target posting, `keyword_match.py <resume> <posting>`: for each **missing** required
   term, ask the user whether they have it. For each **partial** term, use the posting's word at
   the line that proves it, if accurate. Leave soft skills to bullets and stories, not the skills
   list.
3. Rewrite in markdown, following the format and content standards above.
4. `claim_check.py <new> --source profile/resume.md --source profile/evidence.md --retracted profile/retracted.md`:
   resolve every error.
5. `export_docx.py <new>`, then `ats_check.py` on the .docx. It should report `parse-ready`.
6. Report: the critical issues fixed, coverage before and after (with the formula), the
   questions about missing terms, and the file path.

## Regional notes

Ask where the user is applying. US and Canada: no photo, age, or marital status; a resume is
1–2 pages. UK and Ireland: "CV", usually 2 pages, a personal statement is common, no photo.
Germany, Austria and Switzerland: a photo and more personal detail are still common, though not
required. India: 1–2 pages for most roles; date of birth and marital status are unnecessary.
Academic CVs follow different rules (publications, grants, teaching) and can run long. When
unsure, ask the user, or point them to a current official or university careers source for
that country. Don't state local law from memory.
