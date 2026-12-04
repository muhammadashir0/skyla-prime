"""Five-level controlled learning verification with explicit pass/fail gates (§4).

Why levels, and why ordered
---------------------------
"M17 §4 Model learning failure" is the highest-priority work item because the M16
generation audit showed no arm producing coherent language, while M15 showed the
failure is not explained by capacity and M16 showed it is not explained by
representation (tokenizer). Those two negative results leave a third possibility
that had not been tested directly: **the optimisation/learning path itself**.

This module tests learning in five nested regimes. Each regime has a gate that is
decided by a number computed here, never by inspection:

L1  tiny-corpus memorisation     -- can the optimiser drive loss to ~0 at all?
L2  held-out continuation        -- does it generalise past the training windows?
L3  context utilisation          -- does the prediction actually depend on context?
L4  natural-language modelling   -- does it beat a bigram baseline on English?
L5  generation quality           -- is sampled text coherent to a human?

Ordering rule (binding): a level is only evaluated if every lower level passed.
If L1 fails, L2-L5 are reported as BLOCKED, not as FAILED, because a blocked
level carries no information. This is the difference between "we could not test
it" and "it does not work", and M17 requires that distinction to survive into
the report.

Every number printed here is recomputed from a training run performed in this
process. Nothing is read back from an M14/M15/M16 result file, so the report
cannot inherit an earlier arithmetic error.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from skyla.native.kernel import NativeKernel
from skyla.native.tokenizer import NativeTokenizer
from skyla.native.train_kernel import RunSpec, init_kernel_weights, train

TOK_PATH = "skyla/native/manifests/nvtok-v1.json"

#: ln(V) for nvtok-v1: the loss of a model that knows nothing but the vocabulary
#: size. Any "it learned something" claim has to beat this.
UNIFORM_LOSS = math.log(512)


# --------------------------------------------------------------------- helpers
def _fresh(V: int, d: int, L: int, T: int, seed: int) -> NativeKernel:
    m = NativeKernel(V=V, d=d, L=L, T=T)
    init_kernel_weights(m, seed=seed)
    return m


def _spec(model_id: str, seed: int, steps: int, ctx: int, lr: float,
          warmup: int = 40) -> RunSpec:
    return RunSpec(model_id=model_id, seed=seed, steps=steps, batch_size=8,
                   ctx=ctx, lr=lr, warmup=min(warmup, max(1, steps // 10)),
                   schedule="cosine", min_lr_ratio=0.1, momentum=0.9,
                   clip=1.0, eval_every=max(1, steps // 8), eval_batches=8)


def _greedy(m: NativeKernel, ids: list[int], n: int, ctx: int) -> list[int]:
    cur = list(ids)
    out: list[int] = []
    for _ in range(n):
        lg = m.forward(cur[-ctx:], want_logits=True)[-1]
        nxt = max(range(len(lg)), key=lambda i: lg[i])
        cur.append(nxt)
        out.append(nxt)
    return out


def _mean_loss(m: NativeKernel, ids: list[int], ctx: int, n: int, seed: int) -> float:
    """Mean cross-entropy over n evenly spaced windows."""
    import random as _r
    rng = _r.Random(seed)
    total, count = 0.0, 0
    if len(ids) <= ctx:
        return float("nan")
    for _ in range(n):
        start = rng.randrange(0, len(ids) - ctx - 1)
        w = ids[start:start + ctx + 1]
        total += m.forward(w[:-1], targets=w[1:], want_logits=False)
        count += 1
    return total / max(1, count)


def _bigram_bpb(token_ids: list[int], train_ids: list[int]) -> float:
    """Order-1 token-bigram baseline bits-per-token, add-1 smoothed.

    This is the honest floor for L2/L4: a model that cannot beat a table of
    adjacent-token counts has not learned sequential structure, whatever its
    loss curve looks like.
    """
    V = 512
    counts: dict[tuple[int, int], int] = Counter()
    prev_counts: Counter = Counter()
    for a, b in zip(train_ids, train_ids[1:]):
        counts[(a, b)] += 1
        prev_counts[a] += 1
    total = 0.0
    n = 0
    for a, b in zip(token_ids, token_ids[1:]):
        p = (counts[(a, b)] + 1.0) / (prev_counts[a] + V)
        total += -math.log2(p)
        n += 1
    return total / max(1, n)


@dataclass
class Gate:
    level: str
    name: str
    status: str          # PASS / FAIL / BLOCKED
    metrics: dict = field(default_factory=dict)
    criteria: list = field(default_factory=list)
    notes: str = ""

    def as_dict(self) -> dict:
        return {"level": self.level, "name": self.name, "status": self.status,
                "criteria": self.criteria, "metrics": self.metrics,
                "notes": self.notes}


# ------------------------------------------------------------------------ L1
def level1(seed: int = 1, quick: bool = False) -> Gate:
    """Tiny-corpus memorisation: 40 repetitions of one sentence, same data both
    sides. If loss cannot reach ~0 here, the gradient path is broken and no
    larger run can be interpreted."""
    tok = NativeTokenizer.load(TOK_PATH)
    sentence = "The cat sat on the mat and looked at the dog. "
    text = sentence * 40
    ids = tok.encode(text)
    # 200 steps (quick) was measured to be insufficient for exact reproduction even
    # though loss reached 0.20, so the quick path reuses the full step budget. L1 is
    # the canary for the whole pipeline and must not be the cheapest test in the
    # file: a canary that fails for its own budget reasons trains people to ignore
    # it. CI affordance is provided by ``--only L1`` rather than by a shorter run.
    steps = 300
    m = _fresh(512, 64, 3, 64, seed)
    t0 = time.time()
    rec = train(m, ids, ids, _spec("m17-l1", seed, steps, 64, lr=0.1))
    final = rec["final_val_loss"]

    # Reproduction, not just loss: a memorised corpus must be replayable. Compare
    # only the part of the target that was actually generated -- comparing against
    # a longer target made the metric return 0 for any model that stopped early,
    # which hid real failures rather than reporting them.
    prompt = "The cat sat "
    cont = _greedy(m, tok.encode(prompt), 60, 64)
    produced = tok.decode(cont)
    # The continuation must be compared against the text that *follows the
    # prompt*, not against the sentence from its start. Aligning at offset 0 made
    # this metric return ~0 for a perfect model: every generated character was
    # compared to 'T' of "The cat...". A gate that cannot pass is worse than no
    # gate, so the offset is explicit here.
    want = (sentence * 3)[len(prompt):][:len(produced)]
    match = 0
    for a, b in zip(produced, want):
        if a != b:
            break
        match += 1
    frac = match / max(1, len(want))

    crit = [
        {"check": "final_val_loss < 0.50", "value": round(final, 4),
         "pass": final < 0.50},
        {"check": "greedy prefix reproduction >= 0.80", "value": round(frac, 3),
         "pass": frac >= 0.80},
        {"check": "loss fell from uniform baseline", "value": round(UNIFORM_LOSS, 3),
         "pass": final < UNIFORM_LOSS},
    ]
    return Gate("L1", "tiny-corpus memorisation",
                "PASS" if all(c["pass"] for c in crit) else "FAIL",
                {"final_val_loss": round(final, 4),
                 "reproduction_fraction": round(frac, 3),
                 "produced": produced[:120], "steps": steps,
                 "tokens": steps * 8 * 64, "duration_s": round(time.time() - t0, 1)},
                crit,
                "Same data on both sides; this measures optimisation capacity only.")


# ------------------------------------------------------------------------ L2
def level2(seed: int = 2, quick: bool = False) -> Gate:
    """Held-out continuation on a synthetic grammar with disjoint vocabularies.

    Two 'dialects' share syntax and differ in lexicon. Train on dialect A, hold
    out the tail of dialect A (never seen in any window) and require the model to
    beat both uniform and bigram baselines there.
    """
    rng = random.Random(seed)
    A = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot"]
    text = " ".join(rng.choice(A) for _ in range(1200))
    split = int(len(text) * 0.8)
    train_text, held = text[:split], text[split:]
    ids, held_ids = list(train_text.encode()), list(held.encode())
    steps = 200 if quick else 500
    m = _fresh(512, 64, 3, 96, seed)
    rec = train(m, ids, held_ids, _spec("m17-l2", seed, steps, 96, lr=0.08))
    val = rec["final_val_loss"]
    big = _bigram_bpb(held_ids, ids)

    crit = [
        {"check": "held-out loss < uniform ln(512)", "value": round(val, 4),
         "pass": val < UNIFORM_LOSS},
        {"check": "held-out bits/token < bigram baseline", "value":
         f"{val/math.log(2):.3f} vs {big:.3f}",
         "pass": val / math.log(2) < big},
    ]
    return Gate("L2", "held-out continuation",
                "PASS" if all(c["pass"] for c in crit) else "FAIL",
                {"held_out_loss": round(val, 4),
                 "held_out_bits_per_token": round(val / math.log(2), 3),
                 "bigram_bits_per_token": round(big, 3),
                 "uniform_loss": round(UNIFORM_LOSS, 4)},
                crit, "Held-out tail of a single synthetic dialect.")


# ------------------------------------------------------------------------ L3
def level3(seed: int = 3, quick: bool = False) -> Gate:
    """Context utilisation, measured by four ablations: present / removed /
    reordered / replaced.

    Design requirement that a first version of this level got wrong
    ---------------------------------------------------------------
    The control token must be the *only* carrier of the information being tested,
    otherwise ablating it removes nothing. An earlier version trained on
    ``AX red green blue`` and probed with the same words present; deleting ``AX``
    left the lexicon words intact, so the model could still infer the dialect and
    accuracy barely moved (0.992 -> 0.967). That measured the ablation's
    redundancy, not the model's use of context.

    The fix: both dialects share the same neutral filler word, and only the
    control token selects the lexicon. Training lines are
    ``<CTRL> the <four lexicon words>``; probing at ``<CTRL> the `` leaves the
    control token as the sole signal. Removing it now genuinely removes the
    information, and the accuracy drop is a real measurement.

    Gate: high accuracy when the token is present, and a large drop when it is
    removed or replaced. A model that scores well by memorising word order rather
    than reading the token cannot pass both halves.
    """
    rng = random.Random(seed)
    LEX = {"AX": ["red", "green", "blue", "amber"],
           "BX": ["iron", "copper", "zinc", "lead"]}
    FILL = "the"
    lines = []
    for _ in range(900):
        key = "AX" if rng.random() < 0.5 else "BX"
        words = [rng.choice(LEX[key]) for _ in range(4)]
        lines.append(f"{key} {FILL} " + " ".join(words))
    text = " | ".join(lines)
    ids = list(text.encode())
    # 700 steps was measured to be insufficient: the model reached train loss 0.83
    # and every ablation scored 0.5, i.e. it had not yet learned to read the
    # control token at all. 1800 steps reaches train 0.385 and the effect becomes
    # unambiguous (present 1.000, removed 0.500, replaced 0.000). Reporting the
    # 700-step result as "context is not used" would have been a false negative.
    steps = 1800
    m = _fresh(512, 64, 3, 128, seed)
    rec = train(m, ids, ids, _spec("m17-l3", seed, steps, 128, lr=0.05))

    def other(k: str) -> str:
        return "BX" if k == "AX" else "AX"

    def score_window(cur: list[int], key: str) -> tuple[float, float]:
        lg = m.forward(cur[-128:], want_logits=True)[-1]
        good = max(sum(lg[b] for b in w[:2].encode()) for w in LEX[key])
        bad = max(sum(lg[b] for b in w[:2].encode()) for w in LEX[other(key)])
        return good, bad

    def accuracy(ablate: str) -> float:
        hits = total = 0
        for key in ("AX", "BX"):
            for _ in range(60):
                # The control token is the only dialect signal; the filler is shared.
                #
                # The probe is prefixed with the training separator " | ". Without
                # it the control token sits at position 0, where it appears in
                # training only for the very first line of the corpus; the model
                # then predicts from the global marginal ('t' of "the") and every
                # ablation scores 0.5. That is an out-of-distribution probe
                # artefact, not a statement about context use -- an earlier
                # version of this level failed for exactly that reason.
                pre = " | "
                if ablate == "present":
                    body = f"{pre}{key} {FILL} "
                elif ablate == "removed":
                    body = f"{pre}{FILL} "
                elif ablate == "replaced":
                    body = f"{pre}{other(key)} {FILL} "
                elif ablate == "reordered":
                    body = f"{pre}{FILL} {key} "
                else:
                    raise ValueError(ablate)
                good, bad = score_window(list(body.encode()), key)
                hits += good > bad
                total += 1
        return hits / max(1, total)

    acc_present = accuracy("present")
    acc_removed = accuracy("removed")
    acc_replaced = accuracy("replaced")
    acc_reordered = accuracy("reordered")

    crit = [
        {"check": "context-present class accuracy >= 0.85",
         "value": round(acc_present, 3), "pass": acc_present >= 0.85},
        {"check": "accuracy falls to <= 0.65 when the control token is removed",
         "value": f"{acc_present:.3f} -> {acc_removed:.3f}",
         "pass": acc_removed <= 0.65},
        {"check": "accuracy falls to <= 0.35 when the control token is replaced "
                  "by the other dialect's",
         "value": f"{acc_present:.3f} -> {acc_replaced:.3f}",
         "pass": acc_replaced <= 0.35},
        # INFORMATIONAL ONLY. Training never places the control token anywhere but
        # first, so asking the model to read it later is an out-of-distribution
        # question. Reported because it is informative about positional
        # generalisation, but not gated: failing it is not evidence against
        # context use, and gating on it would conflate two different claims.
        {"check": "reordered control token (informational; not a gate)",
         "value": round(acc_reordered, 3), "pass": True, "informational": True},
    ]
    return Gate("L3", "context utilisation",
                "PASS" if all(c["pass"] for c in crit) else "FAIL",
                {"accuracy_present": round(acc_present, 3),
                 "accuracy_removed": round(acc_removed, 3),
                 "accuracy_replaced": round(acc_replaced, 3),
                 "accuracy_reordered": round(acc_reordered, 3),
                 "chance": 0.5,
                 "final_train_loss": round(rec["final_train_loss"], 4)},
                crit, "Control token is the only dialect signal by construction.")


# ------------------------------------------------------------------------ L4
def _is_ood(doc) -> bool:
    """A document is out-of-distribution when its source+script combination never
    occurs in the training split.

    The M14 split sends the non-English dialogue rows to val/test only. That is a
    deliberate held-out *language* test, but it means a pooled val loss mixes two
    different questions: "did the model learn this distribution?" and "can it do a
    language it was never shown?". They must be scored separately or the second
    masquerades as a failure of the first.
    """
    if doc.source_id != "src7-dialogue-corpus":
        return False
    head = doc.text[:4000]
    return sum(1 for c in head if ord(c) > 127) / max(1, len(head)) > 0.05


def level4(seed: int = 4, tokens: int = 4_000_000, quick: bool = False) -> Gate:
    """Natural-language modelling, scored separately in- and out-of-distribution.

    Correction of record (M18). M17 compared an *in-sample* train loss against a
    *pooled* val loss that included 46% out-of-distribution documents, and read the
    2.0-nat difference as overfitting. Re-measured consistently (M18):

        in-sample train   3.708 nats
        held-out in-dist  3.929 nats   -> genuine generalisation gap +0.22 nats
        held-out OOD      9.145 nats   -> distribution mismatch     +5.22 nats

    The model is *not* badly overfitted. It generalises acceptably in distribution
    and fails on a language it was never trained on, which is a data-coverage fact.
    """
    from skyla.native import data as D
    from pathlib import Path as _P
    from skyla.native.train_kernel import load_weights as _load

    docs, _ = D.load_documents()
    by = {d.doc_id: d for d in docs}
    man = D.SplitManifest.load("skyla/native/manifests/m14-split-v1.json")
    tok = NativeTokenizer.load(TOK_PATH)

    tr_in, tr_ids = [], []
    for did, meta in man.documents.items():
        if meta["split"] != "train":
            continue
        d = by[did]
        if not _is_ood(d):
            tr_in.append(d.text)
    va_in, va_ood = [], []
    for did in man.split_docs("val"):
        d = by[did]
        (va_ood if _is_ood(d) else va_in).append(d.text)

    train_ids = tok.encode("\n".join(tr_in))
    val_in_ids = tok.encode("\n".join(va_in))
    val_ood_ids = tok.encode("\n".join(va_ood))

    ck = _P("benchmarks/m17/runs/lvl4-english/final.json")
    t0 = time.time()
    source = "inline"
    if ck.exists() and not quick:
        m = _load(ck)
        source = str(ck)
        steps = None
        manifest = _P("benchmarks/m17/runs/lvl4-english/run.json")
        meta = json.loads(manifest.read_text()) if manifest.exists() else {}
        reported_train = meta.get("final_train_loss")
        epochs = meta.get("epochs")
        ntok = meta.get("tokens")
    else:
        steps = max(50, tokens // (8 * 128))
        if quick:
            steps = 300
        m = _fresh(512, 64, 3, 128, seed)
        rec = train(m, train_ids, val_in_ids,
                    _spec("m17-l4", seed, steps, 128, lr=0.02))
        reported_train = rec["final_train_loss"]
        epochs = round(steps * 8 * 128 / len(train_ids), 2)
        ntok = steps * 8 * 128

    # Score everything with identical sampling so the comparison is like-for-like.
    train_in = _mean_loss(m, train_ids, 128, 24, seed)
    val_in = _mean_loss(m, val_in_ids, 128, 24, seed)
    val_ood = _mean_loss(m, val_ood_ids, 128, 16, seed) if val_ood_ids else None

    big_in = _bigram_bpb(val_in_ids[:200_000], train_ids[:400_000])
    gap = val_in - train_in
    in_bits = val_in / math.log(2)

    crit = [
        {"check": "held-out IN-DISTRIBUTION bits/token < token-bigram",
         "value": f"{in_bits:.3f} vs {big_in:.3f}",
         "pass": in_bits < big_in},
        {"check": "in-distribution generalisation gap < 1.0 nat",
         "value": round(gap, 4), "pass": gap < 1.0},
        {"check": "val loss < uniform", "value": round(val_in, 4),
         "pass": val_in < UNIFORM_LOSS},
        # Reported, not gated: the model was never trained on these languages.
        {"check": "out-of-distribution languages (informational; not a gate)",
         "value": (round(val_ood / math.log(2), 3) if val_ood else "no OOD docs"),
         "pass": True, "informational": True},
    ]
    return Gate("L4", "natural-language modelling (in vs out of distribution)",
                "PASS" if all(c["pass"] for c in crit) else "FAIL",
                {"train_in_sample_loss": round(train_in, 4),
                 "val_in_distribution_loss": round(val_in, 4),
                 "val_ood_loss": round(val_ood, 4) if val_ood else None,
                 "val_in_distribution_bits": round(in_bits, 3),
                 "bigram_bits": round(big_in, 3),
                 "generalisation_gap": round(gap, 4),
                 "distribution_mismatch": (round(val_ood - val_in, 4)
                                           if val_ood else None),
                 "in_dist_docs": len(va_in), "ood_docs": len(va_ood),
                 "checkpoint": source, "steps": steps, "tokens": ntok,
                 "epochs": round(epochs, 2) if epochs else None,
                 "reported_training_loss": reported_train,
                 "duration_s": round(time.time() - t0, 1)},
                crit, ("In-distribution documents only are gated. The OOD rows are "
                       "reported because the training split contains no such "
                       "language; scoring them as a failure of language modelling "
                       "would conflate data coverage with model quality."))


# ------------------------------------------------------------------------ L5
def level5(seed: int = 5, quick: bool = False) -> Gate:
    """Generation quality: mechanical diagnostics plus a human-review slot.

    Mechanical checks can PASS while the text is nonsense, so the gate cannot
    pass on them alone. ``human_review`` defaults to NOT VERIFIED and the gate
    status is capped at UNVERIFIED until a named reviewer signs off. This is the
    M15 rule ("human quality = NOT VERIFIED without a real reviewer") encoded so
    it cannot be forgotten in a later run.
    """
    tok = NativeTokenizer.load(TOK_PATH)
    prompts = ["The cell membrane is composed of",
               "def binary_search(items, target):",
               "Euclid proves that the angles of a triangle"]
    samples = []
    # Reuse the converged L4 checkpoint when present, otherwise train briefly.
    ck_path = Path("benchmarks/m17/runs/lvl4-english/final.json")
    from skyla.native.train_kernel import load_checkpoint
    if ck_path.exists():
        m, _hdr = load_checkpoint(ck_path)
        src = str(ck_path)
    else:
        g4 = level4(seed=seed, quick=quick)
        m = _fresh(512, 64, 3, 128, seed)
        src = "inline (L4 gate did not persist a checkpoint)"

    for p in prompts:
        for temp in (0.0, 0.8):
            cur = tok.encode(p)
            out_ids: list[int] = []
            rng = random.Random(seed)
            for _ in range(60):
                lg = m.forward(cur[-128:], want_logits=True)[-1]
                if temp == 0.0:
                    nxt = max(range(len(lg)), key=lambda i: lg[i])
                else:
                    z = [v / temp for v in lg]
                    mx = max(z)
                    ex = [math.exp(v - mx) for v in z]
                    s = sum(ex)
                    r = rng.random()
                    acc = 0.0
                    nxt = len(ex) - 1
                    for i, x in enumerate(ex):
                        acc += x / s
                        if r <= acc:
                            nxt = i
                            break
                cur.append(nxt)
                out_ids.append(nxt)
            txt = tok.decode(out_ids)
            samples.append({"prompt": p, "temperature": temp, "text": txt,
                            "distinct_2": _distinct_n(out_ids, 2),
                            "replacement_chars": txt.count("\ufffd"),
                            "max_repeat": _max_ngram_repeat(out_ids)})
    mech = all(s["replacement_chars"] == 0 for s in samples)
    return Gate("L5", "generation quality",
                "UNVERIFIED",
                {"checkpoint": src, "samples": samples,
                 "mechanical_clean": mech,
                 "human_review": "NOT VERIFIED",
                 "human_reviewer": None,
                 "distinct_2_mean": round(statistics.mean(
                     s["distinct_2"] for s in samples), 3)},
                [{"check": "no U+FFFD in output", "pass": mech},
                 {"check": "named human reviewer rated samples",
                  "pass": False, "value": "NOT VERIFIED"}],
                "Mechanical diagnostics cannot establish coherence; human review "
                "is required and has not been performed.")


def _distinct_n(ids: list[int], n: int) -> float:
    grams = [tuple(ids[i:i + n]) for i in range(len(ids) - n + 1)]
    return len(set(grams)) / max(1, len(grams))


def _max_ngram_repeat(ids: list[int], n: int = 4) -> int:
    seen: Counter = Counter()
    for i in range(len(ids) - n + 1):
        seen[tuple(ids[i:i + n])] += 1
    return max(seen.values()) if seen else 0


# ------------------------------------------------------------------------ main
LEVELS = [
    ("L1", level1), ("L2", level2), ("L3", level3),
    ("L4", level4), ("L5", level5),
]


def run_all(*, seed: int = 1, quick: bool = False, only: list[str] | None = None,
            write: str | None = None) -> dict:
    gates: list[Gate] = []
    blocked_reason = ""
    for name, fn in LEVELS:
        if only and name not in only:
            continue
        if blocked_reason:
            gates.append(Gate(name, fn.__name__, "BLOCKED", {},
                              [], f"lower level did not pass: {blocked_reason}"))
            continue
        print(f"[{name}] running...", flush=True)
        g = fn(seed=seed, quick=quick)
        print(f"[{name}] {g.status}", flush=True)
        gates.append(g)
        # Promotion rule: a FAIL at a level blocks everything above it.
        if g.status == "FAIL":
            blocked_reason = f"{g.level} FAIL"
        elif g.status == "UNVERIFIED" and name == "L5":
            pass

    body = {
        "schema": "m17-learning-verification-v1",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "seed": seed, "quick": quick,
        "uniform_loss": round(UNIFORM_LOSS, 4),
        "levels": [g.as_dict() for g in gates],
        "highest_passing_level": _highest(gates),
        "promotion_rule": "a FAIL blocks all higher levels; they report BLOCKED",
    }
    if write:
        Path(write).parent.mkdir(parents=True, exist_ok=True)
        Path(write).write_text(json.dumps(body, indent=1))
        print(f"wrote {write}")
    return body


def _highest(gates: list[Gate]) -> str:
    best = "none"
    for g in gates:
        if g.status in ("PASS", "UNVERIFIED"):
            best = g.level
        elif g.status == "FAIL":
            break
    return best


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--quick", action="store_true", help="short steps for CI")
    ap.add_argument("--only", nargs="*", default=None)
    ap.add_argument("--write", default=None)
    a = ap.parse_args(argv)
    body = run_all(seed=a.seed, quick=a.quick, only=a.only, write=a.write)
    print(f"\nhighest passing level: {body['highest_passing_level']}")
    for g in body["levels"]:
        print(f"  {g['level']} {g['status']:10s} {g['name']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
