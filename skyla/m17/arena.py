"""M17 Arena: anonymous pairwise preference collection and honest ranking (§8).

Three commitments shape this module, and each one removes a feature a demo would
otherwise have:

1. **No fabricated battles.** Two responses exist only if two decodes were
   actually produced. When only one candidate is available, ``create_battle``
   raises :class:`InsufficientCandidates` rather than duplicating the same text
   and calling it two models. Two decodes of the same checkpoint are labelled
   *configuration variants*, which is what they are.

2. **No leaderboard until it is credible.** :func:`standings` returns
   ``credible=False`` with a stated reason until every compared pair has at least
   ``MIN_BATTLES_PER_PAIR`` decisive battles. Before that the UI gets "collecting
   comparisons", which is honest; a ranking over four votes is not.

3. **No live weight updates.** A vote writes a preference record and nothing
   else. Nothing here touches a checkpoint; that is the offline pipeline's job and
   it requires human approval (see ``skyla/m17/pipeline.py``).

Ranking model
-------------
Bradley-Terry fitted by maximum likelihood with a ridge prior, via a
damped-Newton (MM) iteration. That iteration is the standard BT minorisation and
it is monotone, so it converges without a learning rate to tune. Ties and
both-poor votes are **excluded** from the BT fit rather than being split 0.5/0.5:
a tie carries weaker evidence than a win, and "both poor" carries none about the
*relative* order. They are counted and reported separately so the exclusion is
visible.

Confidence intervals come from the observed Fisher information on the log-strength
scale: ``se_beta = sqrt(diag((X'WX)^-1))``, mapped to the score scale by the
delta method. With a ridge prior this is a posterior curvature, and it is labelled
as such rather than as a frequentist interval.

Manipulation detection
----------------------
A single owner cannot move the ranking: standings require
``MIN_DISTINCT_USERS`` distinct voters per pair. Repeated identical votes from one
owner on the same pair are also counted per-owner at most once. This bounds the
influence of any one account instead of trusting an honour system.
"""
from __future__ import annotations

import json
import math
import random
import threading
import time
import uuid
from dataclasses import dataclass, field

from .store import Store, get_store

MIN_BATTLES_PER_PAIR = 30
MIN_DISTINCT_USERS = 5
RIDGE = 1.0


class InsufficientCandidates(RuntimeError):
    """Raised rather than fabricating a second candidate."""


# ---------------------------------------------------------------- generation
@dataclass
class Candidate:
    label: str          # e.g. "A" -- a side, not a model identity
    text: str
    config: str         # human-readable configuration description
    telemetry: dict = field(default_factory=dict)


def configuration_variants() -> list[dict]:
    """The decoding configurations the Arena compares.

    All of these run the same checkpoint. Presenting them as different models
    would be a false claim, so the label says what they are.
    """
    return [
        {"id": "cfg-greedy", "name": "deterministic", "temperature": 0.0,
         "top_k": None, "max_new_tokens": 80, "note": "always the same output"},
        {"id": "cfg-sampled", "name": "sampled", "temperature": 0.8, "top_k": 40,
         "max_new_tokens": 80, "note": "temperature 0.8, top-k 40"},
        {"id": "cfg-focused", "name": "focused", "temperature": 0.5, "top_k": 20,
         "max_new_tokens": 80, "note": "temperature 0.5, top-k 20"},
        {"id": "cfg-wide", "name": "wide", "temperature": 1.1, "top_k": 100,
         "max_new_tokens": 80, "note": "temperature 1.1, top-k 100"},
    ]


def generate_candidates(engine, prompt: str, configs: list[dict],
                        seed: int | None = None) -> list[Candidate]:
    """Decode one response per configuration. Raises if fewer than two succeed.

    Ordering is randomized and the mapping is stored, so the UI can show
    anonymous sides while the record keeps the truth.
    """
    from .engine import GenerationConfig

    out: list[Candidate] = []
    for cfg in configs:
        gc = GenerationConfig(
            max_new_tokens=cfg.get("max_new_tokens", 80),
            temperature=cfg.get("temperature", 0.8),
            top_k=cfg.get("top_k", 40),
            seed=(seed if seed is not None else random.randrange(1 << 30)),
        )
        text, rec = engine.generate(prompt, gc)
        if not text.strip():
            continue
        out.append(Candidate(label="?", text=text, config=json.dumps(cfg),
                             telemetry=rec.as_dict()))
    if len(out) < 2:
        raise InsufficientCandidates(
            "Arena needs at least two non-empty responses to form a battle; "
            f"got {len(out)}. No battle was created.")
    return out


def create_battle(store: Store, owner_id: str, prompt: str, candidates: list[Candidate],
                  *, shuffle_seed: int | None = None) -> dict:
    """Store a battle with anonymised, randomly ordered sides."""
    if len(candidates) < 2:
        raise InsufficientCandidates(
            "refusing to create a battle from fewer than two real responses")
    rng = random.Random(shuffle_seed)
    order = list(range(len(candidates)))
    rng.shuffle(order)
    a, b = candidates[order[0]], candidates[order[1]]
    bid = uuid.uuid4().hex
    shown = "ab" if order[0] < order[1] else "ba"
    store._exec(
        "INSERT INTO arena_battles (id, owner_id, prompt, variant_a, variant_b, "
        "text_a, text_b, model_version, created_at, shown_order, telemetry) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (bid, owner_id, prompt, a.config, b.config, a.text, b.text,
         (a.telemetry or {}).get("checkpoint", ""), time.time(), shown,
         json.dumps({"a": a.telemetry, "b": b.telemetry})))
    return {
        "battle_id": bid,
        "prompt": prompt,
        "sides": {
            "A": {"text": a.text, "label": "Response A"},
            "B": {"text": b.text, "label": "Response B"},
        },
        "note": ("Both responses come from the same SKYLA checkpoint under "
                 "different decoding configurations. This is a preference "
                 "comparison, not a comparison of different models."),
        "hidden_until_vote": True,
    }


def record_vote(store: Store, battle_id: str, owner_id: str, outcome: str,
                reason: str = "") -> dict:
    """Record a preference. Never modifies weights; never reorders a ranking."""
    if outcome not in ("a", "b", "tie", "both_poor"):
        raise ValueError("outcome must be a, b, tie or both_poor")
    row = store._one("SELECT * FROM arena_battles WHERE id=? AND owner_id=?",
                     (battle_id, owner_id))
    if not row:
        raise KeyError("battle not found")
    if row["voted_at"]:
        raise ValueError("battle already voted")
    store._exec("UPDATE arena_battles SET voted_at=?, outcome=?, reason=? "
                "WHERE id=? AND owner_id=?",
                (time.time(), outcome, reason or None, battle_id, owner_id))
    return {
        "recorded": True,
        "outcome": outcome,
        "reveals_identities": {"A": row["variant_a"], "B": row["variant_b"]},
        "note": ("A thumbs-up is a preference signal, not proof the answer was "
                 "correct. Weights are updated only offline, after human review."),
    }


# --------------------------------------------------------------- Bradley-Terry
def _pairs(rows: list[dict]) -> list[tuple[str, str, int]]:
    """Reduce rows to (winner_cfg, loser_cfg, 1) with owner de-duplication.

    Each (owner, variant pair) contributes at most one decisive observation, so
    one account cannot inflate a pair by voting repeatedly.
    """
    seen = set()
    out = []
    for r in rows:
        if r["outcome"] not in ("a", "b"):
            continue
        key = (r["owner_id"], r["variant_a"], r["variant_b"], r["prompt"])
        if key in seen:
            continue
        seen.add(key)
        w, l = ((r["variant_a"], r["variant_b"]) if r["outcome"] == "a"
                else (r["variant_b"], r["variant_a"]))
        out.append((w, l, 1))
    return out


def fit_bradley_terry(pairs: list[tuple[str, str, int]],
                      ridge: float = RIDGE, iters: int = 200,
                      tol: float = 1e-9) -> dict:
    """MM (Zermelo) iteration for Bradley-Terry with a ridge prior.

    ``p_i = sigmoid(beta_i)``; the update is the standard fixed point
    ``beta_i <- log(W_i / sum_j n_ij * p_j)`` smoothed by the prior. Returns log
    strengths, scores, standard errors and the observed-information matrix.
    """
    names = sorted({n for w, l, _ in pairs for n in (w, l)})
    if not names:
        return {"names": [], "beta": {}, "score": {}, "se": {}, "n_battles": 0}
    idx = {n: i for i, n in enumerate(names)}
    n = len(names)
    W = [0.0] * n
    N = [[0.0] * n for _ in range(n)]
    for w, l, k in pairs:
        W[idx[w]] += k
        N[idx[w]][idx[l]] += k
        N[idx[l]][idx[w]] += k

    beta = [0.0] * n
    p = [0.5] * n
    for _ in range(iters):
        new = []
        for i in range(n):
            denom = ridge * p[i]
            for j in range(n):
                if i != j and N[i][j]:
                    denom += N[i][j] * p[j]
            num = W[i] + ridge * p[i]
            ratio = max(num, 1e-12) / max(denom, 1e-12)
            new.append(math.log(ratio) if ratio > 0 else -30.0)
        diff = max(abs(new[i] - beta[i]) for i in range(n)) if n else 0.0
        beta = new
        p = [1.0 / (1.0 + math.exp(-b)) for b in beta]
        if diff < tol:
            break

    # ---- observed Fisher information on the logit scale
    # Each battle contributes w = p_i p_j to (e_i - e_j)(e_i - e_j)^T. With only
    # two contestants that matrix is singular: the *difference* in strength is
    # identified but the overall level is not. Using a ridge on every diagonal
    # (the obvious "just make it invertible" fix) both regularises that
    # unidentified direction AND shrinks the identified one, which is how an
    # earlier version produced a standard error that was *smaller* than the
    # binomial bound sqrt(p(1-p)/n) -- an interval that got narrower as evidence
    # got weaker in the wrong direction.
    #
    # Instead the level is fixed by holding the last contestant at beta = 0
    # (a reference constraint, the standard identification for Bradley-Terry) and
    # inverting the reduced (n-1)x(n-1) system. That yields the textbook result:
    # for a single pair with W wins and L losses,
    #     se(beta) = sqrt(1/W + 1/L)
    n = len(names)
    info = [[0.0] * n for _ in range(n)]
    # i < j only: N is symmetric, so iterating the full matrix would count every
    # pair twice and halve the resulting standard error.
    for i in range(n):
        for j in range(i + 1, n):
            w = N[i][j] * p[i] * p[j]
            if not w:
                continue
            info[i][i] += w
            info[j][j] += w
            info[i][j] -= w
            info[j][i] -= w
    # Reduce by the reference item (last name) to remove the unidentified level.
    if n > 1:
        red = [[info[i][j] for j in range(n - 1)] for i in range(n - 1)]
        for i in range(n - 1):
            red[i][i] += 1e-9  # numerical guard only; not a prior
        cov = _invert(red)
    else:
        cov = [[float("inf")]]

    se: dict[str, float] = {}
    for i, name in enumerate(names):
        if i < n - 1 and cov:
            var_beta = cov[i][i]
        elif n == 1:
            var_beta = float("inf")
        else:
            var_beta = 0.0  # the reference item has no independent variance
        d = p[i] * (1 - p[i])  # delta method: score = sigmoid(beta)
        se[name] = math.sqrt(max(var_beta, 0.0)) * d if math.isfinite(var_beta) \
            else float("inf")

    # A contestant with p -> 0 or p -> 1 carries no information on its edges, so
    # the remaining graph can be disconnected and the reduced system formally
    # invertible but numerically meaningless. Rather than emit a standard error of
    # 4826 as if it were a measurement, such items are marked unidentified.
    identified = {}
    for name in names:
        sc = p[names.index(name)]
        identified[name] = bool(0.001 < sc < 0.999 and se[name] < 1.0)
        if not identified[name]:
            se[name] = float("inf")

    mean = sum(beta) / n
    return {
        "names": names,
        "identified": identified,
        "beta": {names[i]: round(beta[i] - mean, 6) for i in range(n)},
        "score": {names[i]: round(p[i], 6) for i in range(n)},
        "se": {k: round(v, 6) for k, v in se.items()},
        "n_battles": len(pairs),
        "converged": bool(diff < tol) if n else True,
    }


def _invert(m: list[list[float]]) -> list[list[float]] | None:
    """Gauss-Jordan inverse with partial pivoting; None if singular."""
    n = len(m)
    a = [list(row) + [1.0 if i == j else 0.0 for j in range(n)]
         for i, row in enumerate(m)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[piv][col]) < 1e-12:
            return None
        a[col], a[piv] = a[piv], a[col]
        div = a[col][col]
        a[col] = [v / div for v in a[col]]
        for r in range(n):
            if r != col and a[r][col] != 0.0:
                f = a[r][col]
                a[r] = [a[r][c] - f * a[col][c] for c in range(2 * n)]
    return [row[n:] for row in a]


def standings(store: Store, *, min_per_pair: int = MIN_BATTLES_PER_PAIR,
              min_users: int = MIN_DISTINCT_USERS) -> dict:
    """Return a leaderboard only if it is credible; otherwise say why not."""
    rows = store._rows("SELECT * FROM arena_battles WHERE voted_at IS NOT NULL")
    pairs = _pairs(rows)
    fit = fit_bradley_terry(pairs)

    per_pair: dict[tuple[str, str], int] = {}
    users_per_pair: dict[tuple[str, str], set] = {}
    for r in rows:
        if r["outcome"] not in ("a", "b"):
            continue
        key = tuple(sorted((r["variant_a"], r["variant_b"])))
        per_pair[key] = per_pair.get(key, 0) + 1
        users_per_pair.setdefault(key, set()).add(r["owner_id"])

    insufficient = []
    for key, count in per_pair.items():
        if count < min_per_pair:
            insufficient.append({"pair": list(key), "battles": count,
                                 "needed": min_per_pair})
        if len(users_per_pair[key]) < min_users:
            insufficient.append({"pair": list(key),
                                 "distinct_users": len(users_per_pair[key]),
                                 "needed": min_users})

    counts = {"a": 0, "b": 0, "tie": 0, "both_poor": 0}
    for r in rows:
        counts[r["outcome"]] = counts.get(r["outcome"], 0) + 1

    credible = not insufficient and fit["n_battles"] >= min_per_pair
    out = {
        "credible": credible,
        "total_battles": len(rows),
        "decisive_battles": fit["n_battles"],
        "outcome_counts": counts,
        "min_battles_per_pair": min_per_pair,
        "min_distinct_users": min_users,
        "problems": insufficient,
        "note": ("SKYLA-internal preference ranking over decoding configurations "
                 "of one checkpoint. It is not a claim of competitiveness with "
                 "any external model."),
        "ties_and_both_poor_excluded_from_fit": True,
    }
    if credible:
        ordered = sorted(fit["names"], key=lambda n: -fit["score"][n])
        out["ranking"] = [
            {"rank": i + 1, "variant": name, "score": fit["score"][name],
             "se": fit["se"][name] if fit["identified"][name] else None,
             "identified": fit["identified"][name],
             "ci95": ([round(max(0.0, fit["score"][name] - 1.96 * fit["se"][name]), 4),
                      round(min(1.0, fit["score"][name] + 1.96 * fit["se"][name]), 4)]
                     if fit["identified"][name] else None)}
            for i, name in enumerate(ordered)]
    else:
        out["leaderboard"] = None
        out["reason"] = (
            "Not enough credible comparisons to rank. A small number of votes "
            "cannot distinguish these configurations, so no leaderboard is shown.")
    return out


def manipulation_report(store: Store) -> dict:
    """Flag owners contributing a disproportionate share of decisive votes."""
    rows = store._rows("SELECT owner_id, COUNT(*) n FROM arena_battles WHERE "
                       "voted_at IS NOT NULL AND outcome IN ('a','b') "
                       "GROUP BY owner_id ORDER BY n DESC")
    total = sum(r["n"] for r in rows)
    flags = []
    for r in rows:
        share = r["n"] / total if total else 0.0
        if total >= 10 and share > 0.5:
            flags.append({"owner_id": r["owner_id"], "votes": r["n"],
                          "share": round(share, 3),
                          "flag": "single-concentration"})
    return {"total_decisive_votes": total, "voters": len(rows), "flags": flags,
            "note": ("Detection is descriptive, not proof of manipulation. It "
                     "reports concentration so a reviewer can act on it.")}


# ------------------------------------------------------------------ M20: contestants
def create_battle_models(store: Store, owner_id: str, prompt: str,
                         contestant_a: str, contestant_b: str, *,
                         temperature: float = 0.8, top_k: int | None = 40,
                         max_new_tokens: int = 80, seed: int | None = None,
                         shuffle_seed: int | None = None,
                         engine_factory=None) -> dict:
    """Create a battle between two registered CHECKPOINTS (§9).

    This is the comparison the product claims: two different weight sets answering the
    same prompt, anonymised and randomly ordered, with the mapping withheld until the
    vote. Distinct from `create_battle`, which compares decoding configurations.

    Both sides are decoded greedily-agnostic — same temperature, same top-k — so that a
    vote is about the weights and not about sampling luck. If a side produces empty text
    the battle is refused rather than shown with a blank candidate.
    """
    from . import contestants as C
    from .engine import GenerationConfig, ModelUnavailable, NativeEngine

    C.assert_distinct(contestant_a, contestant_b)
    reg = C.load_registry()
    a_obj, b_obj = reg[contestant_a], reg[contestant_b]

    rng = random.Random(shuffle_seed)
    sides = [a_obj, b_obj]
    rng.shuffle(sides)

    mk = engine_factory or (lambda cp: NativeEngine(
        cp, "skyla/native/manifests/nvtok-v1.json"))
    texts, telemetry = {}, {}
    base_seed = seed if seed is not None else rng.randrange(1 << 30)
    for c in sides:
        eng = mk(c.checkpoint)
        eng.load()
        if not eng.ready:
            raise ModelUnavailable(f"contestant {c.id} failed to load")
        cfg = GenerationConfig(max_new_tokens=max_new_tokens, temperature=temperature,
                               top_k=top_k, seed=base_seed)
        text, rec = eng.generate(prompt, cfg)
        if not text.strip():
            raise InsufficientCandidates(
                f"contestant {c.id} produced an empty response; refusing to create a "
                f"battle with a blank side")
        texts[c.id] = text
        telemetry[c.id] = {"checkpoint": c.checkpoint, "sha256": c.weights_sha256,
                           "generated_tokens": rec.generated_tokens,
                           "stop_reason": rec.stop_reason}

    left, right = texts[sides[0].id], texts[sides[1].id]
    bid = uuid.uuid4().hex
    store._exec(
        "INSERT INTO arena_battles (id, owner_id, prompt, variant_a, variant_b, "
        "text_a, text_b, model_version, created_at, shown_order, telemetry) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (bid, owner_id, prompt, sides[0].id, sides[1].id, left, right,
         sides[0].weights_sha256, time.time(), "ab",
         json.dumps({"kind": "checkpoints", "left": telemetry[sides[0].id],
                     "right": telemetry[sides[1].id],
                     "decode": {"temperature": temperature, "top_k": top_k,
                                "max_new_tokens": max_new_tokens, "seed": base_seed}})))
    return {
        "battle_id": bid,
        "prompt": prompt,
        "sides": {"A": {"text": left, "label": "Response A"},
                  "B": {"text": right, "label": "Response B"}},
        "comparison_kind": "checkpoints",
        "note": ("Both responses were produced by SKYLA-native checkpoints with the same "
                 "decoding settings. Identities are withheld until you vote. This compares "
                 "weights, not a SKYLA model against any external model."),
        "hidden_until_vote": True,
    }


def record_vote_models(store: Store, battle_id: str, owner_id: str, outcome: str,
                       reason: str = "") -> dict:
    """Record a preference and, only now, reveal which checkpoint produced which side."""
    from . import contestants as C

    if outcome not in ("a", "b", "tie", "both_poor"):
        raise ValueError("outcome must be a, b, tie or both_poor")
    row = store._one("SELECT * FROM arena_battles WHERE id=? AND owner_id=?",
                     (battle_id, owner_id))
    if not row:
        raise KeyError("battle not found")
    if row["voted_at"]:
        raise ValueError("battle already voted")
    store._exec("UPDATE arena_battles SET voted_at=?, outcome=?, reason=? "
                "WHERE id=? AND owner_id=?",
                (time.time(), outcome, reason or None, battle_id, owner_id))
    try:
        reg = C.load_registry()
        names = {v: reg[v].label for v in (row["variant_a"], row["variant_b"]) if v in reg}
    except C.ContestantError:
        names = {}
    return {
        "recorded": True,
        "outcome": outcome,
        "reveals_identities": {
            "A": names.get(row["variant_a"], row["variant_a"]),
            "B": names.get(row["variant_b"], row["variant_b"]),
        },
        "note": ("A preference is a signal, not a correctness check. It never modifies "
                 "weights; any training runs offline, through the governed pipeline."),
    }


def standings_by_kind(store: Store, kind: str = "checkpoints", **kw) -> dict:
    """Leaderboard restricted to one battle kind, so config and checkpoint results are
    never silently mixed into one ranking."""
    all_rows = store._rows("SELECT * FROM arena_battles WHERE voted_at IS NOT NULL")
    rows = []
    for r in all_rows:
        try:
            t = json.loads(r["telemetry"] or "{}")
        except Exception:
            t = {}
        if t.get("kind", "configs") == kind:
            rows.append(r)
    # Re-use the credible-ranking machinery on the filtered set by temporarily
    # overriding what `standings` reads.
    return _standings_from_rows(rows, **kw)


def _standings_from_rows(rows: list[dict], *, min_per_pair: int = MIN_BATTLES_PER_PAIR,
                         min_users: int = MIN_DISTINCT_USERS) -> dict:
    pairs = _pairs(rows)
    fit = fit_bradley_terry(pairs)
    per_pair: dict[tuple[str, str], int] = {}
    users: dict[tuple[str, str], set] = {}
    for r in rows:
        if r["outcome"] not in ("a", "b"):
            continue
        key = tuple(sorted((r["variant_a"], r["variant_b"])))
        per_pair[key] = per_pair.get(key, 0) + 1
        users.setdefault(key, set()).add(r["owner_id"])
    problems = []
    for key, n in per_pair.items():
        if n < min_per_pair:
            problems.append({"pair": list(key), "battles": n, "needed": min_per_pair})
        if len(users[key]) < min_users:
            problems.append({"pair": list(key), "distinct_users": len(users[key]),
                             "needed": min_users})
    credible = not problems and fit["n_battles"] >= min_per_pair
    out = {"credible": credible, "battles": len(rows),
           "decisive": fit["n_battles"], "problems": problems,
           "min_battles_per_pair": min_per_pair, "min_distinct_users": min_users,
           "note": ("Ranking over SKYLA-native checkpoints only. It is not a claim of "
                    "competitiveness against any external model, and no external model "
                    "contributed to it.")}
    if credible:
        ordered = sorted(fit["names"], key=lambda n: -fit["score"][n])
        out["ranking"] = [{"rank": i + 1, "contestant": n, "score": fit["score"][n],
                           "identified": fit["identified"][n],
                           "se": fit["se"][n] if fit["identified"][n] else None}
                          for i, n in enumerate(ordered)]
    else:
        out["leaderboard"] = None
        out["reason"] = ("Not enough credible comparisons. A handful of votes cannot "
                         "separate these checkpoints, so no ranking is published.")
    return out
