# Networking, referrals and LinkedIn

A referral usually gets a resume read by a person. Good networking is specific, brief and
easy to say yes to. It is never spammy, and it never sends anything for the user. Drafts go in
`applications/<id>/outreach.md` (or `profile/outreach.md` for general networking). Every
contact made is logged so follow-ups don't slip.

## Map the network to the target list

For each tier-1 and tier-2 company in the tracker or `targets.json`, ask the user who they know
there or one step away: former colleagues and managers, classmates and alumni, community and
open-source contacts, clients and vendors, and people they have met at events. Record each
person on the job's row (`tracker.py contact <id> --name ... --role ... --channel linkedin`).
Rank by warmth: worked together, then know each other, then shared community, then cold.

## Messages (draft, then the user sends)

**Referral ask (a warm contact):** make it easy to say yes.

> Hi Priya, hope the new team is treating you well. I'm applying for the Senior Backend Engineer
> role at Northwind (link). It lines up with the shipment-tracking API I built at Shipwise
> (1.2M requests a day). Would you be comfortable referring me? I've attached my resume and a
> three-line blurb you can paste. No worries at all if it's not a fit.

Include the role link, a 2–3 line blurb with the strongest evidence, and the tailored resume.
Thank them whatever happens, and tell them the outcome later.

**Connection request (cold, under 300 characters):** a specific reason plus a light ask, and no
attachment.

> Hi Dana, I read your post on Northwind's move to event-driven routing. I've built high-volume
> logistics APIs and would value 15 minutes to hear how your team approaches it.

**Message to a hiring manager (under 120 words):** the role, one proof point that matches their
problem, and one ask (a short call, or to pass the resume along). Never criticise their product
or pitch a full plan unasked.

**Informational interview ask:** curiosity, not a job request. Ask for 15–20 minutes and offer
times. Bring 4–5 questions: how the team works, what good looks like, what they wish
candidates knew, and who else to talk to.

**Follow-up:** one gentle nudge after 5–7 business days, then stop. Silence is an answer. Log
each touch (`tracker.py log <id> --type contact --detail "referral ask to Priya"`) so `due` and
the weekly review show what needs a reply.

Every factual claim in a message follows the evidence rule; run `claim_check.py` on long
messages. Never claim a mutual connection, a shared employer or a conversation that didn't
happen.

## LinkedIn profile alignment

Recruiters search LinkedIn the way they search an ATS. Align the profile with the master
resume, never ahead of it:

- **Headline (up to 220 characters):** target role, core stack or domain, and one proof point.
  "Backend Engineer · Python, Django, PostgreSQL, AWS · Built logistics APIs serving 1.2M req/day".
- **About (3 short paragraphs):** what they do and for whom, their two or three strongest
  results (from evidence), and what they are looking for. First person, plain words.
- **Experience:** titles, employers and dates **identical** to the resume (recruiters compare
  them), with 2–4 result bullets per role.
- **Skills:** pin the three that match the target roles. List the posting vocabulary the user
  really has.
- **Open to work:** visible to recruiters only, or public. It is the user's call, so explain the
  trade-off.
- Featured: a portfolio piece, a write-up or a talk, if real.

Draft changes as a before/after for the user to paste in. Don't log in or edit their profile.

## Sustainable cadence

Suggest a weekly rhythm the user can keep: for example, 5 targeted applications, 5 networking
touches, 1–2 informational chats, and one portfolio or learning block for the most common gap
in the tracker. Adjust from `tracker.py stats`: if referrals answer far more than cold
applications, shift effort toward networking.
