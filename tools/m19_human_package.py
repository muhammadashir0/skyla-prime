"""M19 §11: build the blinded human review package.

Requirements, each of which changes the output:

* **Identities removed.** Checkpoint, seed and config name are stripped from the reviewer's
  file and replaced with an opaque id. The mapping is written to a *separate* file the
  reviewer is not given.
* **Shuffled.** Order is randomised so a reviewer cannot infer progress from position.
* **Prompts cover the seven required categories** - conversation, continuation,
  explanation, short reasoning, summarisation, instruction following, verifiable facts.
* **All samples included, negative outcomes too.** The input is the unfiltered generation
  record; this tool asserts that the count in equals the count out. Nothing is dropped for
  being bad.
* **No fabricated review.** This produces the package only. It writes an explicitly empty
  score template and marks the review as not performed. It cannot auto-pass L5.
"""
from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

RUBRIC = {
    "readability": "Is this readable as English at the sentence level? 1 = noise, 5 = fluent",
    "meaningfulness": "Does it say something a reader could restate? 1 = no content, 5 = clear",
    "grammar": "Are words in grammatical order with plausible endings? 1 = no, 5 = yes",
    "relevance": "Does it respond to the prompt? 1 = unrelated, 5 = directly responsive",
    "continuation": "Does it plausibly continue the prompt's text? 1 = no, 5 = yes",
    "repetition": "Is it free of mechanical repetition? 1 = loops heavily, 5 = no repetition",
    "factual_quality": "If the prompt invites a fact: is it correct? 1 = wrong, 5 = correct, N/A if none",
}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--samples", default="docs/m19/M19_HUMAN_REVIEW_PACKAGE/samples.json")
    ap.add_argument("--outdir", default="docs/m19/M19_HUMAN_REVIEW_PACKAGE")
    ap.add_argument("--seed", type=int, default=2026)
    a = ap.parse_args(argv)

    src = json.loads(Path(a.samples).read_text())
    samples = src["samples"]
    n_in = len(samples)

    rng = random.Random(a.seed)
    order = list(range(n_in))
    rng.shuffle(order)

    blinded, mapping = [], []
    for pos, idx in enumerate(order):
        s = samples[idx]
        sid = f"S{pos + 1:03d}"
        blinded.append({
            "sample_id": sid,
            "prompt_type": s["prompt_type"],
            "prompt": s["prompt"],
            "response": s["response"],
            "sampling": {"temperature": s["config"]["temperature"],
                         "top_k": s["config"]["top_k"],
                         "max_new_tokens": s["config"]["max_new_tokens"]},
            # language: the corpus is English; stated so the reviewer knows what to expect
            "language": "en",
        })
        mapping.append({"sample_id": sid, "checkpoint": s["checkpoint"],
                        "checkpoint_sha256": s["checkpoint_sha256"],
                        "config_name": s["config"], "original_sample_id": s["sample_id"]})

    assert len(blinded) == n_in, "samples were dropped during blinding"
    assert len({b["sample_id"] for b in blinded}) == n_in, "duplicate sample ids"

    scored = [{"sample_id": b["sample_id"],
               "scores": {k: None for k in RUBRIC},
               "comments": ""} for b in blinded]

    out = Path(a.outdir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "REVIEW_PACKAGE.json").write_text(json.dumps({
        "schema": "m19-human-review-package-v1",
        "review_status": "NOT_PERFORMED",
        "reviewer": None,
        "note": "No human reviewer was available. This package is prepared so that review "
                "can be performed; its existence is NOT evidence of quality and must never "
                "be reported as a passed gate.",
        "instructions": (
            "For each sample, score readability, meaningfulness, grammar and relevance "
            "1-5. Score factual_quality only where the prompt invites a fact, else 'N/A'. "
            "Do not attempt to identify which checkpoint produced a sample. "
            "Judge the text as it is; do not mentally repair it."),
        "rubric": RUBRIC,
        "n_samples": n_in,
        "samples": blinded,
    }, indent=1))
    (out / "SCORE_TEMPLATE.json").write_text(json.dumps({
        "schema": "m19-human-review-scores-v1",
        "reviewer": None, "completed_utc": None,
        "rubric": RUBRIC,
        "rows": scored,
        "aggregate_instruction": "Report mean and sd per dimension per checkpoint group "
                                 "after unblinding; report the worst samples explicitly.",
    }, indent=1))
    # Kept out of the reviewer's file on purpose.
    (out / "UNBLIND_MAPPING.json").write_text(json.dumps({
        "schema": "m19-unblind-mapping-v1",
        "warning": "Do not give this file to a reviewer; it defeats blinding.",
        "mapping": mapping}, indent=1))

    print(f"packaged {n_in} samples (in={n_in}, out={len(blinded)}, none dropped)")
    print(f"wrote {out}/REVIEW_PACKAGE.json, SCORE_TEMPLATE.json, UNBLIND_MAPPING.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
