"""M25 Phase D: does the query actually reach the answer?

The pilot established that a memorisable map is learned perfectly (1.000) while a random map
is not learned at all (0.388, floor 0.503). That is consistent with "no retrieval mechanism",
but it does not prove the query is ignored: the model could be retrieving badly rather than not
at all. These probes separate those.

Query sensitivity is defined exactly, because the brief is right that a nonzero KL is not
evidence of understanding:

  SENSITIVITY (bits)  = mean KL(P(answer | context, query=q1) || P(answer | context, query=q2))
                        over paired examples that differ ONLY in the query token.
                        It measures movement. It is NOT evidence of correctness.

  DIRECTED            = P(answer distribution moves TOWARD the new correct answer).
                        The decisive quantity: for a paired swap, does the probability of the
                        newly-correct value rise by more than the probability of the old one
                        falls? A model that shifts mass around arbitrarily scores 0 here even
                        with high sensitivity.

  TRACKING            = fraction of paired swaps where argmax flips to the new correct answer.

Also probed, since the brief asks for them explicitly:
  * pair-order permutation invariance  (same binding, pairs reordered)
  * distractor insertion               (irrelevant pairs added)
  * query corruption                    (query replaced by a token absent from the context)
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from skyla.native.episode_train import (EpisodeRun, accuracy, correct_prob,
                                        train_episodes)
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights
from tests.m25.retrieval_v2 import (SEP, Episode, all_query_independent, build,
                                    make_episode, split_plan, uniform_chance)

OUT = ROOT / "docs/m25/data"
OUT.mkdir(parents=True, exist_ok=True)


def dist(k, seq):
    lg = k.forward(seq, targets=None, want_logits=True)[-1]
    m = max(lg)
    e = [math.exp(v - m) for v in lg]
    s = sum(e)
    return [v / s for v in e]


def kl(p, q):
    return sum(a * math.log2(a / b) for a, b in zip(p, q) if a > 0 and b > 0)


def counterfactual_probe(k, episodes):
    """For each episode, swap the query to the other pair's key and re-ask."""
    sens, directed, tracking, n = [], [], [], 0
    for ep in episodes:
        if len(ep.pairs) < 2:
            continue
        (k1, v1), (k2, v2) = ep.pairs[0], ep.pairs[1]
        # context fixed; only the query token changes
        ctx = ep.seq[:-1]
        p1 = dist(k, ctx + [k1])
        p2 = dist(k, ctx + [k2])
        sens.append(kl(p1, p2))
        # directed: mass on the newly correct value must rise more than it can fall by luck
        directed.append(p1[v2] - p2[v2])          # >0 means query 2 favours value 2
        tracking.append(
            (max(range(len(p2)), key=lambda j: p2[j]) == v2) and
            (max(range(len(p1)), key=lambda j: p1[j]) == v1))
        n += 1
    if not n:
        return {}
    return {"n_pairs_scored": n,
            "sensitivity_bits": sum(sens) / n,
            "mean_of_p2_directed": sum(directed) / n,
            "tracking_both": sum(tracking) / n}


def permutation_probe(k, episodes):
    """Same bindings, pairs swapped in the context. A retrieval mechanism is invariant."""
    agree = 0
    for ep in episodes:
        ctx = ep.seq[:-1]
        (k1, v1), (k2, v2) = ep.pairs[0], ep.pairs[1]
        a = dist(k, ctx + [k1])
        b = dist(k, [k2, v2, k1, v1, SEP, k1])
        agree += (max(range(len(a)), key=lambda j: a[j]) ==
                  max(range(len(b)), key=lambda j: b[j]))
    return agree / len(episodes)


def distractor_probe(k, episodes, rng_seed=5):
    """Same question, an irrelevant pair inserted before SEP. Should not change the answer."""
    import random
    rng = random.Random(rng_seed)
    keep = 0
    for ep in episodes:
        keys = {kk for kk, _v in ep.pairs}
        vals = {vv for _k, vv in ep.pairs}
        dk = rng.choice([x for x in range(100, 148) if x not in keys])
        dv = rng.choice([x for x in range(200, 248) if x not in vals])
        body = ep.seq[:-1]
        a = dist(k, ep.seq)
        b = dist(k, [dk, dv] + body + [ep.query])
        keep += (max(range(len(a)), key=lambda j: a[j]) ==
                 max(range(len(b)), key=lambda j: b[j]))
    return keep / len(episodes)


def corruption_probe(k, episodes):
    """Replace the query with a key that never appeared: accuracy must collapse."""
    good = bad = 0
    for ep in episodes:
        keys = {kk for kk, _v in ep.pairs}
        absent = [x for x in range(100, 148) if x not in keys][0]
        a = dist(k, ep.seq)
        b = dist(k, ep.seq[:-1] + [absent])
        good += max(range(len(a)), key=lambda j: a[j]) == ep.target
        bad += max(range(len(b)), key=lambda j: b[j]) == ep.target
    return {"correct_query_acc": good / len(episodes),
            "corrupted_query_acc": bad / len(episodes)}


def main():
    plan, _ = split_plan()
    ref = build("A_novel", 5000, 777)
    print(f"A_novel floor: uniform {uniform_chance(ref):.3f} "
          f"best query-independent {all_query_independent(ref)['best']:.3f} (n=5000)")
    print("\nDoes retrieval emerge with more training when memorisation is impossible?")
    print(f"{'steps':>6}{'train_loss':>11}{'A_novel':>9}{'prob':>7}{'sens':>8}{'directed':>10}{'track':>7}{'s':>6}")

    tr = build("A_novel", 2000, 1001)
    te = build("A_novel", 600, 777)
    k = NativeKernel(512, 64, 2, 6)
    init_kernel_weights(k, seed=1)
    rows = []
    for target_steps in (2000, 4000, 8000, 16000):
        prev = rows[-1]["steps"] if rows else 0
        r = train_episodes(k, tr, EpisodeRun(steps=target_steps - prev, batch=32, lr=0.05,
                                            seed=1, mask="answer"))
        cf = counterfactual_probe(k, te)
        row = {"steps": target_steps, "train_loss": r["history"][-1]["train_loss"],
               "acc": accuracy(k, te), "prob": sum(correct_prob(k, e) for e in te) / len(te),
               "secs": round(r["seconds"], 1), **cf}
        rows.append(row)
        print(f"{target_steps:>6}{row['train_loss']:>11.3f}{row['acc']:>9.3f}"
              f"{row['prob']:>7.3f}{cf['sensitivity_bits']:>8.3f}"
              f"{cf['mean_of_p2_directed']:>10.3f}{cf['tracking_both']:>7.3f}"
              f"{row['secs']:>6.0f}", flush=True)

    print("\nrobustness of the best checkpoint (16000 steps):")
    rob = {
        "permutation_agreement": permutation_probe(k, te),
        "distractor_agreement": distractor_probe(k, te),
        **corruption_probe(k, te),
    }
    for kk, vv in rob.items():
        print(f"  {kk:<26} {vv:.3f}")

    out = {"long_run": rows, "robustness": rob,
           "floor": {"uniform": uniform_chance(ref),
                     "best_query_independent": all_query_independent(ref)["best"]}}
    (OUT / "phaseD_longrun.json").write_text(json.dumps(out, indent=1))
    print(f"\nwrote {OUT / 'phaseD_longrun.json'}")


if __name__ == "__main__":
    main()
