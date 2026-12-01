# M13 — Reviewer Invitation (DRAFT — NOT SENT)

> **Status: draft only. Nothing in this file has been sent to anyone.**
>
> I have no address book, no mailing list, and no authorization to contact
> anyone on your behalf. Sending this is your decision and your action. See
> §5 for exactly what that requires and §6 for what I will not do.

---

## 1. Why this is hard, stated plainly

The milestone asks me to find "genuine independent reviewers" through academic
contacts, research groups, expert communities and collaborators.

I have none of those. I have no email client, no institutional affiliation, no
professional network, and no way to reach a human being other than through you.
Any claim that I "sought reviewers" beyond writing this draft would be false.

**What I can do** is make the ask as small and as respectable as possible, so
that when *you* send it, it is easy to say yes to. That is what this document
is for.

---

## 2. Short version — for a personal contact

> Subject: Would you review 15 questions for a research project? (~40 min)
>
> Hi [name],
>
> I'm building an AI system that answers questions by retrieving and quoting
> from a fixed library of textbooks — no model guessing, just evidence with
> citations. It's designed to refuse when the evidence is thin.
>
> I've hit a wall that I can't climb alone: I wrote the questions and the
> answer key, so I can't tell whether my system is too cautious or my questions
> are badly written. I need someone who isn't me to look at 15 questions and
> say, for each one, "yes, these passages answer it" or "no, they don't."
>
> It's about **40 minutes**, done in your browser. No installs, no accounts.
> You'd be anonymous in the write-up (a reviewer code, no name).
>
> There's no money in it and no obligation. If you do it, it genuinely changes
> what I can claim, because right now I can't claim anything — an author
> grading their own homework isn't evidence.
>
> If you're up for it, I'll send the file and a one-page briefing.
>
> Thanks for considering it,
> [your name]

---

## 3. Longer version — for a lecturer, tutor or research group

> Subject: Request for independent review — 15-question evidence assessment
> (~40 min, no preparation needed)
>
> Dear [Dr/Prof/name],
>
> I am developing SKYLA PRIME, a retrieval-based knowledge system that answers
> questions **only** from a fixed corpus of openly-licensed textbooks and
> documents, with verifiable citations, and that abstains when the corpus lacks
> evidence.
>
> **The problem I am writing about is methodological, not promotional.** The
> system's evaluation is not independent: I selected the corpus, wrote all 41
> benchmark questions, and assigned every answerability label. My evaluation
> reports that the system declines 64% of questions it should answer. That is
> either an over-cautious system or a badly-phrased question set, and I cannot
> distinguish the two from the inside.
>
> I am looking for one or more people with subject knowledge in mathematics,
> science, or programming to independently classify **15 questions** as:
> directly answerable / answerable by synthesis / partially answerable / not
> answerable / ambiguous — reading only the passages provided.
>
> - **Time:** approximately 40 minutes, self-paced.
> - **Format:** a single HTML file opening in any browser. Read, click, export
>   a JSON file. No installation, account, or personal data.
> - **Anonymity:** reviewers appear in any write-up only as opaque codes
>   (e.g. `R-A7X2`). No names, emails or affiliations are recorded.
> - **Content:** elementary geometry, introductory biology, basic programming,
>   plus a few deliberately unanswerable items. No specialist knowledge beyond
>   first-year undergraduate level is required.
> - **Honesty commitment:** I will publish your judgements *including where they
>   contradict mine*. Disagreements are the result I am looking for, not a
>   problem I will smooth over. I will not describe a single reviewer's opinion
>   as consensus.
>
> If this is of interest, I can send the review booklet and a one-page briefing
> immediately. If it is not, or if it is not appropriate to ask, I completely
> understand — and I would be grateful for a pointer to anyone who might be
> better placed.
>
> Kind regards,
> [your name]
> [affiliation, if you have one]

---

## 4. What the reviewer receives

If someone says yes, send exactly this and nothing else:

| File | What it is |
|---|---|
| `core_review.html` | 15 questions with passages; opens in a browser; exports a response file |
| `M13_REVIEWER_BRIEFING.md` | one page (or paste it into the email body) |
| `M12_BLIND_REVIEW_INSTRUCTIONS.md` | the full rubric and field definitions |
| `reviewer_response_template.json` | only if they prefer a text editor to the browser |

**Do not send** `key.json`, `queries_blind.json` (it contains the same content as
the booklet plus structure that reveals nothing useful but adds clutter),
`M12_FINAL_REPORT.md`, `M12_BASELINE_EVALUATION.md`, or anything under
`docs/m12/` other than the instructions. Those contain the author's labels,
failure analysis and expected answers.

---

## 5. What *you* need to do

1. Decide whether to invite anyone. **I cannot and will not decide this for you.**
2. Choose recipients you have a genuine relationship with. **Do not cold-email.**
3. Send the invitation yourself, from your own address.
4. Send the package to anyone who agrees.
5. Put their returned `R-XXXX_responses.json` into
   `benchmarks/m13/reviewer_responses/`
6. Tell me, and I will run the comparison, agreement analysis and adjudication —
   with your reviewers' originals preserved and reported verbatim.

---

## 6. What I will not do

- I will not send this, or any message, to anyone.
- I will not invent a reviewer, a reviewer identity, an expertise profile, or a
  response — not even as placeholder data in a test that might later be
  mistaken for real. (The tests use synthetic data clearly labelled as
  simulated, generated at test time and never written to disk.)
- I will not contact anyone on your behalf, for any reason.
- I will not describe my own reading of the package as independent review.

---

## 7. If nobody is available

That is a legitimate outcome and M13 is designed to finish cleanly in that case.

The engineering work completes, the package is ready, and the status stays:

```
INDEPENDENT_REVIEW_STATUS:        NOT VERIFIED
NUMBER OF INDEPENDENT REVIEWERS:  0
INVITATIONS SENT:                 0
```

The report will say that no reviewers were obtained, why (no contact channel, no
authorization), and what is ready for the moment someone is. A milestone that
says "not verified" honestly is worth more than one that manufactures agreement.

---

## 8. Where to look, realistically

Honest assessment of each approach the milestone lists:

| Approach | Feasible here? | Why |
|---|---|---|
| Academic contacts | Only via you | I have none, and no email access |
| University research groups | Only via you | Cold contact is prohibited and ineffective |
| Subject-matter experts | Only via you | Same |
| Knowledge-engineering communities | Only via you | Posting = publishing the benchmark, needs authorization |
| Research collaborators | None exist | This project has one contributor |
| Professional communities | Only via you | Same as forums |

The realistic path is: **you know someone who teaches, or who studied maths,
biology or computer science.** Fifteen minutes of their time is a normal favour
between colleagues. That is the whole recruitment strategy, and it is the only
honest one available.
