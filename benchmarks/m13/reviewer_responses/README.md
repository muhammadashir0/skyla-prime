# M13 reviewer responses — EMPTY

**Status: no independent reviewer has submitted responses.**

This directory is intentionally empty. M13 prepared the review process, the
booklet, the validator and the comparison tooling, but could not obtain a
reviewer: the agent has no messaging capability, no contact list, and no
authorization to contact anyone on the project owner's behalf.

## How responses arrive

1. The project owner sends `docs/m13/M13_REVIEWER_INVITATION.md` to someone
   they know, with the package from `benchmarks/m13/review_package/`.
2. The reviewer works through `core_review.html` (15 questions, ~40 min) and
   clicks **Export responses**.
3. The returned `R-XXXX_responses.json` is placed here.
4. `python tools/m13_compare.py benchmarks/m13/reviewer_responses/*.json`

## Why it stays empty

An invented response file would make `INDEPENDENT_REVIEW_STATUS` read as
VERIFIED. That is the single most damaging thing this milestone could do, so a
deterministic test (`test_no_fabricated_reviewer_responses`) fails if any file
appears here that does not validate against the schema.
