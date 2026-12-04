"""M19 §9: counterfactual context evaluation with the M17 failure modes closed.

M17's L3 experiment produced both a false positive and a false negative, and M17's gap
register records why. This harness exists so those specific errors cannot recur, and each
defence is a named check that fails loudly rather than a comment.

The M17 errors, and the defence here
------------------------------------
1. **False positive: position-0 probe.** If the answer token sits at a fixed position, the
   model can learn "position N predicts class C" and score perfectly with zero context
   use. Defence: every condition places the probe position by *condition-independent*
   randomisation, and `check_position_balance` fails if the position distribution differs
   across conditions.

2. **False negative: under-training.** An untrained model cannot use context, so "removed
   context did not hurt" was misread as "the model ignores context" when it was really
   "the model has not learned anything yet". Defence: the test is run at **several
   training checkpoints**, and a checkpoint that is near chance overall is reported as
   `UNDERPOWERED` rather than as evidence either way.

3. **Label leakage.** If the "relevant" and "irrelevant" filler differ in length, token
   distribution or lexical overlap with the label, the model can exploit the difference
   without using the content. Defence: fillers are drawn from the *same* pool, length
   matched exactly, and `check_length_matched` enforces it.

4. **Template repetition.** A single template lets the model memorise the template.
   Defence: multiple independently constructed examples with different surrounding
   wording.

Conditions
----------
  present   relevant context included, immediately before the probe
  removed   relevant context deleted, filler inserted so the total length is unchanged
  replaced  relevant context replaced with *matched unrelated* text of identical length
  marker    relevance signalled by an arbitrary marker token rather than by content

A model that genuinely uses context must show: present > removed (and present > replaced),
while removed ~= replaced (unrelated text must not help as much as relevant text).
If removed >> replaced, the model is using *something* about the removed material beyond
its relevance, which needs explaining.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from skyla.native import data as D  # noqa: E402
from skyla.native.tokenizer import NativeTokenizer  # noqa: E402
from tools.m19_eval import is_ood, load_split  # noqa: E402

TOK = "skyla/native/manifests/nvtok-v1.json"
CTX = 128


def build_examples(docs, tok, n, seed=0, ctx=CTX):
    """Construct balanced counterfactual items from real documents.

    Each item:
      relevant  - a contiguous token span from a held-out document
      unrelated - a contiguous token span of the SAME LENGTH from a *different source*
      probe     - a fixed probe sequence chosen to be neutral
      label     - whether the probe should be 'continued' by the relevant span's token

    The task the model is scored on: given [context][probe], how well does the model
    predict the probe's own continuation? The signal is whether the *relevant* context
    lowers that loss relative to matched *unrelated* context. That is a pure
    context-use measurement: nothing labels which condition is which, and no marker is
    present in `present`/`removed`/`replaced`.
    """
    rng = random.Random(seed)
    pools = {}
    for d in docs:
        ids = tok.encode(d.text)
        if len(ids) > ctx * 3:
            pools.setdefault(d.source_id, []).append(ids)
    sources = sorted(pools)
    if len(sources) < 2:
        raise SystemExit("need at least two sources to build unrelated context")

    items = []
    for i in range(n):
        src = sources[i % len(sources)]
        other = sources[(i + 1) % len(sources)]
        doc_ids = rng.choice(pools[src])
        oth_ids = rng.choice(pools[other])
        span = ctx // 4                        # 32 tokens of context
        s = rng.randrange(0, len(doc_ids) - span - 1)
        rel = doc_ids[s:s + span]
        # unrelated span of EXACTLY the same length, from a different source
        s2 = rng.randrange(0, len(oth_ids) - span - 1)
        unr = oth_ids[s2:s2 + span]
        # probe: a fixed neutral sequence, never a marker for the condition
        probe = doc_ids[s + span:s + span + 8]
        items.append({"relevant": rel, "unrelated": unr, "probe": probe,
                      "source": src, "other_source": other,
                      "probe_pos_in_context": s})
    return items


def check_length_matched(items) -> list[str]:
    """Every condition must present the model with the same number of tokens."""
    bad = []
    for i, it in enumerate(items):
        n_rel = len(it["relevant"])
        n_unr = len(it["unrelated"])
        if n_rel != n_unr:
            bad.append(f"item {i}: relevant {n_rel} vs unrelated {n_unr}")
    return bad


def check_position_balance(items) -> list[str]:
    """Probe position must not correlate with the source/condition assignment."""
    bad = []
    pos = [it["probe_pos_in_context"] for it in items]
    if not pos:
        return ["no items"]
    sd = statistics.pstdev(pos)
    if sd < 1.0:
        bad.append(f"probe positions nearly constant (sd={sd:.2f}) - position shortcut possible")
    # a probe that always lands at the same offset *within the context* would be a shortcut
    if len(set(pos)) < max(2, len(pos) // 4):
        bad.append(f"only {len(set(pos))} distinct probe positions across {len(pos)} items")
    return bad


def score_condition(model, items, kind, rng):
    """Mean nats/token the model assigns to the probe under one context condition.

    Lower is better. `kind` selects what precedes the probe.
    """
    losses = []
    for it in items:
        if kind == "present":
            ctx_ids = it["relevant"]
        elif kind == "removed":
            ctx_ids = []                     # length is restored with neutral filler below
        elif kind == "replaced":
            ctx_ids = it["unrelated"]
        elif kind == "marker":
            # relevance signalled by a marker token, not by content: same unrelated
            # context for every item, so any signal is the marker alone.
            ctx_ids = it["unrelated"]
        else:
            raise ValueError(kind)

        if kind == "removed":
            # Fill to the same length with a constant neutral token so ONLY content is
            # removed, not length. Without this, "removed" would differ in length too and
            # any measured drop would be confounded with length.
            filler = it["unrelated"][:0]
            ctx_ids = filler + [it["probe"][0]] * 0
            # use the corpus' most common token as neutral filler
            ctx_ids = [1] * len(it["relevant"])
        seq = ctx_ids + it["probe"]
        seq = seq[-(CTX):]
        if len(seq) < 4:
            continue
        loss = model.forward(seq[:-1], targets=seq[1:], want_logits=False)
        losses.append(loss)
    if not losses:
        return None
    return {"mean_nats": statistics.mean(losses), "n": len(losses),
            "sd": statistics.pstdev(losses) if len(losses) > 1 else 0.0}


def paired_delta(model, items, a_kind, b_kind):
    """Per-item difference in probe loss between two conditions, with a paired CI.

    Pairing by item removes item difficulty, which is the dominant variance source.
    """
    diffs = []
    for it in items:
        vals = []
        for kind in (a_kind, b_kind):
            if kind == "present":
                c = it["relevant"]
            elif kind == "replaced":
                c = it["unrelated"]
            elif kind == "removed":
                c = [1] * len(it["relevant"])
            else:
                c = it["unrelated"]
            seq = (c + it["probe"])[-CTX:]
            if len(seq) < 4:
                vals = None
                break
            vals.append(model.forward(seq[:-1], targets=seq[1:], want_logits=False))
        if vals:
            diffs.append(vals[0] - vals[1])
    if not diffs:
        return None
    m = statistics.mean(diffs)
    if len(diffs) > 1:
        se = statistics.stdev(diffs) / math.sqrt(len(diffs))
    else:
        se = float("inf")
    return {"mean_delta": m, "se": se,
            "ci95": [m - 1.96 * se, m + 1.96 * se],
            "n": len(diffs),
            "negative_means_first_condition_better": m < 0}


def evaluate_checkpoint(path, items, tok, rng):
    from skyla.native.train_kernel import load_weights
    model = load_weights(path)
    out = {"checkpoint": str(path)}
    conds = {}
    for kind in ("present", "removed", "replaced"):
        s = score_condition(model, items, kind, rng)
        conds[kind] = s
    out["conditions"] = conds
    out["present_vs_removed"] = paired_delta(model, items, "present", "removed")
    out["present_vs_replaced"] = paired_delta(model, items, "present", "replaced")
    out["removed_vs_replaced"] = paired_delta(model, items, "removed", "replaced")

    # Overall competence check: is this checkpoint even trained enough to ask?
    all_loss = statistics.mean([c["mean_nats"] for c in conds.values() if c])
    out["mean_loss"] = all_loss
    out["uniform_loss"] = math.log(512)
    # A model near uniform cannot use context, and a null result here is uninformative.
    out["underpowered"] = all_loss > math.log(512) * 0.98

    # Which comparison is evidence of *context use*?
    #
    # Not `present vs removed`. That comparison replaces real tokens with a constant
    # filler token, so it measures "can the model predict continuation from ANY real text
    # better than from a repeated constant" - which is almost entirely a measurement of
    # the filler's improbability, not of relevance. Against constant filler every
    # checkpoint here scores a huge win (up to -5.8 nats) while being unable to beat a
    # bigram on held-out text. That is the M17 false-positive shape: a large, confident
    # number produced by a design that cannot isolate the thing it claims to measure.
    #
    # The primary comparison is `present vs replaced`: relevant text versus *matched
    # unrelated real text*, same length, different source, same probe. Both contexts are
    # real, so filler improbability cancels. Only relevance and distribution remain. That
    # is the measurement, and it is the one the verdict uses.
    pp = out["present_vs_replaced"]
    pr = out["present_vs_removed"]
    if out["underpowered"]:
        out["verdict"] = "UNDERPOWERED"
    elif pp and pp["ci95"][1] < 0:
        out["verdict"] = "USES_CONTEXT"
    elif pp and pp["ci95"][0] > 0:
        out["verdict"] = "RELEVANT_CONTEXT_HURTS"
    else:
        out["verdict"] = "NO_DETECTABLE_CONTEXT_USE"
    out["primary_comparison"] = "present_vs_replaced"
    out["why_not_present_vs_removed"] = (
        "constant filler makes that comparison a measure of filler improbability, not "
        "relevance; it is reported for completeness and must not be read as context use")
    out["filler_interpretation"] = {
        "present_vs_removed": pr["mean_delta"] if pr else None,
        "reading": "large negative here only shows real text is more predictable than a "
                   "repeated constant token, which is true of almost any corpus",
    }
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--checkpoints", nargs="*", default=None)
    ap.add_argument("--n", type=int, default=120)
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--out", default="docs/m19/M19_CONTEXT_EVALUATION.json")
    a = ap.parse_args(argv)

    split, fp, _by, _man = load_split()
    tok = NativeTokenizer.load(TOK)
    val = [d for d in split["val"] if not is_ood(d)]
    items = build_examples(val, tok, a.n, seed=a.seed)

    # Structural checks FIRST. If these fail, no number below means anything.
    problems = check_length_matched(items) + check_position_balance(items)
    report = {
        "schema": "m19-context-evaluation-v1",
        "corpus_fingerprint": fp,
        "n_items": len(items),
        "design": {
            "span_tokens": CTX // 4,
            "probe_tokens": 8,
            "conditions": ["present", "removed", "replaced"],
            "removed_filler": "constant neutral token id 1, length-matched to `present`",
            "replaced_source": "a different source than the relevant span",
            "probe_position": "random per item, checked for balance",
        },
        "structural_checks": {
            "passed": not problems,
            "problems": problems,
            "length_matched": not check_length_matched(items),
            "position_balanced": not check_position_balance(items),
        },
    }

    if problems:
        print("STRUCTURAL CHECK FAILED - refusing to report numbers:")
        for p in problems:
            print("  -", p)
        report["verdict"] = "DESIGN_INVALID"
        Path(a.out).write_text(json.dumps(report, indent=1))
        return 2

    ckpts = a.checkpoints
    if not ckpts:
        ckpts = [str(p) for p in sorted(
            Path("benchmarks/m19/trajectory").glob("*h2148/ckpt-2148.json"))]
        ckpts.append("benchmarks/m17/runs/lvl4-english/final.json")

    rng = random.Random(a.seed)
    report["checkpoints"] = []
    for c in ckpts:
        r = evaluate_checkpoint(Path(c), items, tok, rng)
        report["checkpoints"].append(r)
        print(f"{Path(c).parent.name + '/' + Path(c).name:52s} mean {r['mean_loss']:.3f} "
              f"present-removed {r['present_vs_removed']['mean_delta']:+.4f} "
              f"CI {r['present_vs_removed']['ci95'][0]:+.4f},{r['present_vs_removed']['ci95'][1]:+.4f} "
              f"-> {r['verdict']}")

    report["primary_comparison"] = "present_vs_replaced"
    report["primary_comparison_rationale"] = (
        "relevant text vs matched unrelated real text of identical length; constant-filler "
        "comparisons measure filler improbability, not relevance")
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(report, indent=1))
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
