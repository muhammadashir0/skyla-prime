# PRIME Context Assembly

**Turning verified evidence into a bounded prompt — without ever letting
generated text pass as a quotation.**

---

## 1. The two rules

### Rule 1 — never exceed the budget

Not "usually fits". `assemble_context()` measures the exact serialized string,
including every `[n]` label and every separator, and stops before the limit.

A context builder that overshoots truncates the model's own prompt in a way no
caller can see: the evidence silently loses its last citation, and the answer is
built on fewer sources than the trace claims.

Verified at four budgets:

| Budget (chars) | Produced | Citations | Dropped |
|---|---|---|---|
| 8,000 | 3,193 | 8 | 0 |
| 2,000 | 1,843 | 6 | 2 |
| 1,200 | 1,047 | 3 | 5 |
| 400 | 243 | 1 | 7 |

(Measured on `"natural selection"`, 8 citations available. Every row satisfies
`len(ctx.text) <= budget`.)

`assert len(ctx.text) <= budget` holds at every level, and is a test.

### Rule 2 — summaries are never mixed into evidence

A derived summary lives in its own block with `derived=True` and renders as:

```
[DERIVED SUMMARY — not a source quotation] Selection acts on heritable variation.
```

Two enforcement points, both tested:

* `add_summary(ctx, text, supports=[])` raises — an unattributable summary is
  rejected outright;
* `add_summary(ctx, text, supports=[99])` raises — a summary cannot cite a rank
  outside the context.

If a summary and a quote sat adjacent in one text block, nothing downstream could
tell them apart, and a fabricated summary would be indistinguishable from a
verified quotation. That is the failure this design exists to prevent.

---

## 2. Selection order

When `prefer_diversity=True` (default):

1. take the highest-scoring citation;
2. repeatedly take the citation adding the **most new terms per character**;
3. stop when no candidate adds new terms.

This stops four chapters of one 44-chapter textbook from filling the budget. On a
corpus where 73% of bytes are one textbook, rank order alone produces a context
that is effectively single-source.

`prefer_diversity=False` gives plain rank order, which is what a reader comparing
the two in an evaluation is looking at.

---

## 3. Truncation

Each citation is capped at `per_citation_chars` (default 1,200), cut at a **word**
boundary with an explicit marker:

```
[…truncated; full text at the cited range]
```

A silent mid-word cut is the kind of error a reader cannot detect and a citation
verifier would still pass — the quoted prefix genuinely exists at the cited
offset. Marking it means the quote is either whole or visibly incomplete.

**Known cost:** the marker text itself is not part of the source. A consumer
comparing the assembled context against the citation will find the marker's words
absent from `citation.text`. That is intended — the marker is frame, not
evidence — but it is worth knowing before diffing the two.

---

## 4. Token budgets

Characters are a poor proxy for tokens. English averages ~4 chars/token; Thai and
CJK ~1–2. So `assemble_context` accepts a real `tokenizer` and, when given one,
measures with `len(tokenizer.encode(probe))` — re-encoding the whole candidate
context each step, which is O(n²) in citations and affordable at 8 blocks.

Without a tokenizer, `tokens` is reported as `None` rather than estimated. An
invented token count that is 3× wrong on Japanese is worse than an absent one.

---

## 5. What the assembled context looks like

```
[1] Proposition 5

*In isosceles triangles the angles at the base are equal to one another…*

[2] Of trilateral figures, an equilateral triangle is that which has its three
sides equal, an isosceles triangle that which has two of its sides alone equal…

[3] Let the equilateral triangle ABC be constructed on it, [I. 1]
```

The `[n]` markers match `citation.rank` exactly, so every marker in a prompt
resolves to a `Citation` with byte ranges — which is what makes answer validation
possible.

---

## 6. Abstention blocks context assembly

If `ev.abstained`, `assemble_context` returns an **empty** context.

This is a fix, not an original design. The first version checked only
`ev.citations`, so an abstention that had retrieved passages (a partial
vocabulary match) still produced a prompt containing them. A caller that
assembled context and ignored `ev.abstained` would then feed the model exactly
the passages the engine had just decided were not an answer — and nothing
downstream would show that a decision had been made.

Abstaining at this layer makes the decision impossible to skip:

```python
ctx = assemble_context(ev)      # empty when ev.abstained
assert ctx.text == ""
assert ctx.diversity["abstained"] is True
```

---

## 7. The generation contract

`_build_prompt()` states the grounding rules to the model:

```
Answer the question using ONLY the numbered passages below.
Cite every claim as [n]. Quote verbatim, or paraphrase and cite.
If the passages do not answer the question, reply exactly: INSUFFICIENT EVIDENCE
```

`validate_answer()` then checks the output:

| Check | Rejects |
|---|---|
| `has_citation` | an answer with no `[n]` |
| `citation_markers_resolve` | `[9]` when only 3 citations exist |
| `quotes_are_verbatim` | a fabricated quotation |
| `numbers_supported` | an invented number |
| `non_empty` | a blank answer |

**Citation markers are stripped before the number check.** `[1]` is a reference,
not a claim; leaving it in made every correctly-cited answer fail on the digit
"1". That was a real false positive and is now covered by a test.

These checks do not prove an answer is *correct*. They prove it is *traceable*,
which is the only property a retrieval system can actually guarantee.

---

## 8. Capability, reported honestly

```python
>>> capability()
Capability(mode='model', status='UNAVAILABLE',
  detail='no deployable SKYLA checkpoint exists in this workspace. The model
          registry records withdrawn checkpoints (training-split leak) and no
          replacement has been trained...')
```

| Requested mode | Actual mode | Status |
|---|---|---|
| `retrieval_only` | retrieval_only | OK — no text produced |
| `evidence_context` | evidence_context | OK — default |
| `model` | **evidence_context** | **UNAVAILABLE** |

`model` mode runs only when both a usable checkpoint is declared **and** a model
callable is supplied. With a stub model that quotes correctly, `model` mode
returns OK and validates. With a stub that fabricates, it is rejected and falls
back to `evidence_context` with `generation.reason` naming the rejection. With a
model that raises, the answer still returns an evidence context rather than
crashing.

The engine is therefore **independently usable today**, and the model interface
is exercised and proven against stubs — not asserted to work against a model that
does not exist.
