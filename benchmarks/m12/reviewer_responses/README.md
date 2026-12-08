# Reviewer responses — EMPTY

**Status: no independent reviewer has submitted responses.**

This directory is intentionally empty. M12 built the blinded package, the
response schema, the validator and the agreement procedure; it could not obtain
an independent reviewer, and fabricating one is forbidden.

Expected contents once review happens:

    R-XXXX.json      one file per reviewer, validated by
                     tools/m12_validate_responses.py

Check state with:

    python tools/m12_validate_responses.py benchmarks/m12/reviewer_responses/*.json

An empty directory is the honest artifact. A directory containing invented
responses would make `INDEPENDENT_REVIEW_STATUS` look like VERIFIED and would
be the single most damaging thing this milestone could do.
