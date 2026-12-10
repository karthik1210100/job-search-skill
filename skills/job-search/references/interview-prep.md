# Interview preparation, mock interviews, debriefs and offers

Interviews test the same evidence the resume claims. Preparation turns that evidence into
stories the user can tell under pressure, plus answers for the gaps that are honest without
being self-defeating.

## Prep pack (`applications/<id>/interview-prep.md`)

Inputs: `posting.md`, `fit.md`, the tailored `resume.md` and `claims.md`, `profile/stories.md`,
`evidence.md`, and what the user knows about the stages and interviewers.

1. **Logistics:** date and time with time zone, format, length, interviewer names and roles,
   and what the invite asks them to prepare. Log it if it isn't in the tracker yet:
   `tracker.py log <id> --type interview --date <date> --detail "<stage, who>"`.
2. **Company brief (half a page, sourced):** what they sell and to whom, how they make money,
   stage and size, recent news (last 6 months), the team's likely problems from the posting,
   and their stated values. Give every fact a source and date. Mark anything inferred as
   inferred. Without a web tool, say the brief is from the posting only and list what to look up.
3. **Likely questions, mapped to the posting:** for each top requirement, the behavioural
   question it implies ("Tell me about a time you owned an incident") and the craft or
   technical questions of the field (system design, case study, portfolio review, SQL,
   role-play). Add the standards: tell me about yourself, why this company, why leaving,
   strengths and growth areas, a failure, a conflict, questions for us.
4. **Answers from the story bank:** for each question, the story ID that answers it best and a
   bullet outline (Situation, Task, Action, Result, and what they'd do differently). If no story
   fits, say so and help the user build one from evidence, or mark the question as a gap. Never
   invent a story or a result.
5. **Gap answers:** for each missing requirement, a three-part honest bridge: the closest real
   experience, how they would ramp up (concrete), and enthusiasm. For example: "I haven't run
   Kubernetes in production. I've deployed Dockerised services on ECS, and I'd start by taking
   on-call shadow shifts on your clusters."
6. **"Tell me about yourself" (60–90 seconds):** present, then past, then why this role, built
   from the tailored resume.
7. **Questions to ask (5–8):** specific to the role and team: what success looks like at 90
   days, the hardest current problem, how decisions get made, team composition, the interview
   steps after this. Avoid anything a quick search answers.
8. **Salary talk:** the user's floor and target range with sources, and a one-line deferral if it
   comes up early.

## Mock interview mode

When the user wants practice:

- Ask **one question at a time** and wait for the answer. Don't give model answers first.
- After each answer, give a short score from 1 to 4 on: **structure** (clear STAR or a clear
  frame), **evidence** (specific actions and real results), **relevance** (answers this role's
  need), **ownership** (their part is distinct from the team's), and **concision** (about 2
  minutes, no wandering). Then the one change that would most improve it, and a realistic
  follow-up probe.
- If an answer includes a claim that isn't in the evidence bank, ask whether it is accurate
  and whether to add it. Don't coach the user into overstating.
- Every 4–5 questions, summarise patterns ("results are vague in 3 of 4 answers: name the
  outcome").
- For technical, case and design rounds, play the interviewer: clarify the requirements, push on
  trade-offs, and give hints only when asked.

## Debrief (right after each interview)

Capture it while it is fresh, in `interview-prep.md` under a dated heading: the questions asked,
what landed, what they would redo, anything learned about the team or role, next steps and the
timeline given. Then:

- `tracker.py update <id> --status interviewing` (if not already) and log the round.
- Draft the thank-you note within 24 hours into `outreach.md`: one specific moment from the
  conversation, plus anything they wish they had said. Log it once sent
  (`--type thank-you`).
- Add any new, true evidence the user mentions to `evidence.md` or `stories.md`.

## Offers and negotiation

- Lay out the full offer: base, bonus, equity (type, vesting, cliff, strike price, latest
  valuation if known), benefits, leave, location and work model, start date, title and level,
  and the deadline.
- Compare it against `preferences.json` (floor, dealbreakers, weights) and against other live
  processes in the tracker.
- Market data only with sources (the posted range for the role, levels data, recruiter
  statements). Label estimates as estimates.
- Write a short, warm counter: enthusiasm, the specific ask (one or two items), the reason
  grounded in evidence or market data, and an open question. The user decides the numbers and
  sends it. **Never fabricate a competing offer** or a number the user doesn't have.
- Record the outcome: `tracker.py update <id> --status accepted` (or `declined`, with a note).
  When the user accepts, offer to withdraw their other active applications, with drafts.

This is not legal, tax or immigration advice. For contract terms, non-competes, visas or equity
taxes, point the user to a qualified professional or the official source for their country.
