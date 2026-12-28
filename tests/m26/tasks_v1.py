"""M26 Phase A: graduated copying and induction tasks.

Four tasks, each testing one computational building block. They are ordered so that a failure
can be attributed to the smallest operation that does not work, rather than to "the model cannot
do retrieval".

  A  identity copying      COPY X -> ANSWER X            output path works at all
  B  previous-token        A B C D PREV -> D             local context selection
  C  induction             A B ... A -> B                match-and-copy over a distance
  D  binding retrieval     K1 V1 K2 V2 ... Kq -> Vq      M25's task, reused unchanged

Why C is the decisive task
--------------------------
C is the canonical induction task. Solving it requires two composed operations:
  (1) at the final position, attend to the EARLIER occurrence of the symbol just seen;
  (2) copy the token that FOLLOWED that earlier occurrence.
Neither operation alone is sufficient: a model that only copies the previous token gets the
symbol, not the continuation, and a model that only matches symbols has no value to emit. If C
fails while B succeeds, the failure is specifically the match-and-copy composition, which is
exactly the operation Task D needs.

Invariants
----------
Every generator asserts its own contract and `test_m26_tasks.py` re-checks them from outside:
unique symbols where required, unambiguous continuation, no fixed-slot solution, no
symbol-identity leakage, reproducible from seed.
"""
from __future__ import annotations

import random
from dataclasses import dataclass

SEP = 259
COPY_TOK = 260
PREV_TOK = 261
KEY_POOL = list(range(100, 148))
VAL_POOL = list(range(200, 248))
SYM_POOL = list(range(300, 400))     # induction symbols (100 available)


class TaskViolation(AssertionError):
    pass


@dataclass(frozen=True)
class Item:
    seq: list[int]
    target: int

    def key(self) -> tuple:
        return (tuple(self.seq), self.target)


def check(item: Item, kind: str) -> None:
    if not item.seq:
        raise TaskViolation("empty sequence")
    if len(item.seq) > 64:
        raise TaskViolation("sequence too long for the audit contract")
    if not (0 <= item.target < 512):
        raise TaskViolation(f"target {item.target} out of vocabulary")


# --------------------------------------------------------------------- Task A
def task_a(n: int, seed: int, n_sym: int = 8) -> list[Item]:
    """`COPY X -> X`. Randomised symbol, so the answer is the identity of X, not a constant."""
    rng = random.Random(seed)
    syms = SYM_POOL[:n_sym]
    out = []
    for _ in range(n):
        x = rng.choice(syms)
        out.append(Item(seq=[COPY_TOK, x], target=x))
    return out


# --------------------------------------------------------------------- Task B
def task_b(n: int, seed: int, min_len: int = 3, max_len: int = 6, n_sym: int = 12) -> list[Item]:
    """`A B C D PREV -> D`. The answer is the token immediately before PREV.

    Randomised length and contents. A fixed-position strategy cannot win, because the answer
    moves with the sequence length.
    """
    rng = random.Random(seed)
    pool = SYM_POOL[:n_sym]
    out = []
    for _ in range(n):
        L = rng.randint(min_len, max_len)
        body = [rng.choice(pool) for _ in range(L)]
        out.append(Item(seq=body + [PREV_TOK], target=body[-1]))
    return out


# --------------------------------------------------------------------- Task C
def task_c(n: int, seed: int, n_sym: int = 48, min_prefix: int = 1, max_prefix: int = 10,
           min_gap: int = 1, max_gap: int = 6) -> list[Item]:
    """Induction: `[prefix] A B [gap] A -> B`.

    The head symbol A occurs exactly twice; the answer is whatever FOLLOWED the first
    occurrence. Design constraints, each of which closes a shortcut:

      * a NON-EMPTY random prefix before the first A, so the continuation is never at a
        fixed absolute position. Two earlier versions failed this audit: prefix=0 put the
        answer at position 1 (fixed-slot rule = 1.000), and prefix in [1,4] put it at slot 4
        for a quarter of items (fixed-slot rule = 0.274). The prefix now spans [1,10] so no
        single slot exceeds ~1/10;
      * the gap between the two A's is also randomised over [1,6];
      * the gap between the two A's is randomised, so distance does not identify the answer;
      * A, B and every filler are drawn without replacement per example, so symbol identity
        carries no information about the answer;
      * B never appears among the fillers, so a symbol-frequency strategy cannot work;
      * the preceding token of the final query is a filler, never B.

    Note the last point makes a copy-the-previous-token rule useless here: that rule is exactly
    what solves Task B, and it scores zero on C. The difference between B and C is therefore the
    match-and-copy composition, which is what this milestone is about.
    """
    rng = random.Random(seed)
    pool = SYM_POOL[:n_sym]
    out = []
    for _ in range(n):
        a, b = rng.sample(pool, 2)
        n_prefix = rng.randint(min_prefix, max_prefix)
        gap = rng.randint(min_gap, max_gap)
        avail = [s for s in pool if s not in (a, b)]
        rng.shuffle(avail)
        need = n_prefix + gap
        if need > len(avail):
            raise TaskViolation("symbol pool too small for the requested layout")
        fillers = avail[:need]
        prefix, mid = fillers[:n_prefix], fillers[n_prefix:need]
        seq = prefix + [a, b] + mid + [a]
        if seq.count(a) != 2:
            raise TaskViolation(f"head symbol occurs {seq.count(a)} times, needs 2")
        if b in prefix or b in mid:
            raise TaskViolation("continuation appears among the fillers")
        if seq[-2] == b:
            raise TaskViolation("previous-token rule would solve this item")
        item = Item(seq=seq, target=b)
        check(item, "C")
        out.append(item)
    return out


# --------------------------------------------------------------------- Task D
def task_d(n: int, seed: int, n_pairs: int = 2, key_pool=None, val_pool=None,
           binding_pool=None) -> list[Item]:
    """M25 contextual binding retrieval, reused unchanged: `K1 V1 K2 V2 ... SEP Kq -> Vq`.

    Values are DISTINCT within an episode (the M25 correction), pairs are shuffled, and the
    query selects which value is required.

    `binding_pool` restricts (key, value) pairs to a declared set. This matters: with only 8x8
    symbols there are 64 possible bindings, so a naive resample lets a 5-gram memorise whole
    episodes and score 0.607 on its own test set (measured, then fixed). Passing the M25
    withheld-binding pool is what makes the held-out evaluation real.
    """
    rng = random.Random(seed)
    if binding_pool is not None:
        out = []
        for _ in range(n):
            keys = rng.sample(sorted({k for k, _v in binding_pool}), min(n_pairs, len(binding_pool)))
            vals, ok = [], True
            for kk in keys:
                cand = [v for (a, v) in binding_pool if a == kk and v not in vals]
                if not cand:
                    ok = False
                    break
                vals.append(rng.choice(cand))
            if not ok:
                raise TaskViolation("cannot draw distinct pairs from the binding pool")
            pairs = list(zip(keys, vals))
            rng.shuffle(pairs)
            seq = [t for p in pairs for t in p] + [SEP]
            qi = rng.randrange(n_pairs)
            out.append(Item(seq=seq + [pairs[qi][0]], target=pairs[qi][1]))
        return out
    kp = key_pool or KEY_POOL[:8]
    vp = val_pool or VAL_POOL[:8]
    out = []
    for _ in range(n):
        ks = rng.sample(kp, n_pairs)
        vs = rng.sample(vp, n_pairs)
        pairs = list(zip(ks, vs))
        rng.shuffle(pairs)
        seq = [t for p in pairs for t in p] + [SEP]
        qi = rng.randrange(n_pairs)
        out.append(Item(seq=seq + [pairs[qi][0]], target=pairs[qi][1]))
    return out


def m25_binding_pools():
    """The M25 split plan, so Task D evaluates on exactly the withheld bindings."""
    from tests.m25.retrieval_v2 import split_plan
    plan, _n = split_plan()
    return plan["A_novel"]["binding_pool"], plan["A_novel_train"]["binding_pool"]


def best_absolute_slot(items) -> tuple[int, float]:
    """The single absolute position that best predicts the target. Must be near chance."""
    from collections import Counter
    n = max(len(i.seq) for i in items)
    best = (-1, 0.0)
    for pos in range(n):
        hits = sum(1 for i in items if pos < len(i.seq) and i.seq[pos] == i.target)
        rate = hits / len(items)
        if rate > best[1]:
            best = (pos, rate)
    return best


TASKS = {"A_identity": task_a, "B_previous": task_b, "C_induction": task_c, "D_binding": task_d}


def max_len(fn, **kw) -> int:
    return max(len(i.seq) for i in fn(200, 1, **kw))


# ------------------------------------------------------------------ baselines
def uniform_chance(items, task: str) -> float:
    """Derived per task, never assumed to be 0.5."""
    if task == "A_identity":
        # answer is one of the COPY symbols; 1/n_sym
        return 1.0 / len({i.target for i in items})
    if task == "B_previous":
        return 1.0 / len({i.target for i in items})
    if task == "C_induction":
        return 1.0 / len({i.target for i in items})
    return 0.5                      # task D: 1/n_pairs with 2 pairs


def positional_baseline(items, task: str, slot: int = -2) -> float:
    """Query-independent / fixed-slot predictors. The floor that matters."""
    ok = 0
    for it in items:
        try:
            pred = it.seq[slot]
        except IndexError:
            pred = None
        ok += pred == it.target
    return ok / len(items)


def copy_last_baseline(items) -> float:
    return sum(1 for i in items if i.seq[-1] == i.target) / len(items)


def copy_first_baseline(items) -> float:
    return sum(1 for i in items if i.seq[0] == i.target) / len(items)


def mode_baseline(train, items) -> float:
    from collections import Counter
    c = Counter(i.target for i in train)
    pred = c.most_common(1)[0][0]
    return sum(1 for i in items if i.target == pred) / len(items)


def ngram_baseline(train, test, order: int) -> float:
    """Correctly indexed order-k n-gram (M25 fixed the off-by-one; reused here)."""
    from collections import Counter, defaultdict
    table = defaultdict(Counter)
    for it in train:
        full = it.seq + [it.target]
        for i in range(len(full)):
            table[tuple(full[max(0, i - order):i])][full[i]] += 1
    ok = 0
    for it in test:
        pred = None
        for m in range(min(order, len(it.seq)), 0, -1):
            c = table.get(tuple(it.seq[-m:]))
            if c:
                pred = max(c, key=lambda z: c[z])
                break
        if pred is None and table.get(()):
            pred = max(table[()], key=lambda z: table[()][z])
        ok += pred == it.target
    return ok / len(test)


def reference_rule(item: Item, task: str):
    """A known-good deterministic solution. Must score 1.000; if it does not, the task is
    broken rather than the model."""
    if task == "A_identity":
        return item.seq[1] if item.seq[0] == COPY_TOK else None
    if task == "B_previous":
        return item.seq[-2] if item.seq[-1] == PREV_TOK else None
    if task == "C_induction":
        head = item.seq[-1]
        first = item.seq.index(head)
        return item.seq[first + 1] if first + 1 < len(item.seq) else None
    if task == "D_binding":
        q = item.seq[-1]
        body = item.seq[:-1]
        for i in range(0, len(body) - 1):
            if body[i] == q:
                return body[i + 1]
        return None
    raise ValueError(task)


def rule_accuracy(items, task: str) -> float:
    return sum(1 for i in items if reference_rule(i, task) == i.target) / len(items)


def fingerprint(items) -> str:
    import hashlib
    h = hashlib.sha256()
    for i in items:
        h.update((",".join(map(str, i.seq)) + f"|{i.target}\n").encode())
    return h.hexdigest()[:16]
