"""M26 Gate 0: validation of the four-task benchmark.

Every test corresponds to a shortcut this milestone could otherwise fall for. Three of the
checks below failed against my own first drafts, which is why they exist:

  * Task C with prefix starting at 0 put the answer at a fixed slot and a slot rule scored 1.000;
  * Task C with prefix in [1,4] left a 0.274 slot rule;
  * Task D evaluated without the M25 withheld-binding pool let a 5-gram memorise and score 0.997.

The last one is asserted directly, because it is the difference between a real held-out split and
a fake one.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tests.m26.tasks_v1 import (COPY_TOK, PREV_TOK, SYM_POOL, TASKS, Item, TaskViolation,
                                best_absolute_slot, copy_first_baseline, copy_last_baseline,
                                fingerprint, m25_binding_pools, mode_baseline,
                                ngram_baseline, reference_rule, rule_accuracy,
                                task_c, task_d, uniform_chance)

ALL = ["A_identity", "B_previous", "C_induction", "D_binding"]


@pytest.mark.parametrize("task", ALL)
def test_a_reference_rule_solves_the_task(task):
    """If a known-good deterministic solution cannot solve the task, the task is broken."""
    assert rule_accuracy(TASKS[task](600, 777), task) > 0.999


@pytest.mark.parametrize("task", ALL)
def test_no_fixed_absolute_slot_predicts_the_answer(task):
    """A model reading one absolute position must not beat chance by much."""
    items = TASKS[task](1200, 777)
    slot, rate = best_absolute_slot(items)
    chance = uniform_chance(items, task)
    # Task A is genuinely a 2-token sequence, so slot 1 IS the answer by construction and
    # there is no shortcut to speak of -- it is the output-path control, not a retrieval task.
    if task == "A_identity":
        assert rate == 1.0
        return
    assert rate < 3 * chance + 0.05, (
        f"{task}: slot {slot} predicts {rate:.3f} against chance {chance:.3f}")


@pytest.mark.parametrize("task", ["C_induction", "D_binding"])
def test_ngram_and_copy_shortcuts_stay_near_chance(task):
    """Query-independent, fixed-slot and n-gram predictors must not solve these tasks.

    Task B is deliberately excluded: its answer IS the last context token, so copy-last is a
    correct solution rather than a shortcut. That is the whole point of B being easy, and it is
    why B passing proves nothing about induction.
    """
    train, test = TASKS[task](2000, 10), TASKS[task](600, 777)
    chance = uniform_chance(test, task)
    assert ngram_baseline(train, test, 5) < max(3 * chance + 0.05, 0.20)
    assert mode_baseline(train, test) < max(3 * chance + 0.05, 0.20)
    assert copy_first_baseline(test) < 0.25
    assert copy_last_baseline(test) < 0.25


def test_task_c_continuation_is_never_reachable_by_the_previous_token():
    """Task B is solved by copying the previous token. Task C must not be.

    This is what makes B -> C a real escalation: the rule that wins B scores zero on C.
    """
    items = task_c(800, 777)
    prev_rule = sum(1 for i in items if i.seq[-2] == i.target)
    assert prev_rule == 0, f"{prev_rule} items are solvable by copying the previous token"
    # ... while task B IS solvable by reading position -2, by construction. (Not by
    # `copy_last_baseline`, which reads the final token — that is PREV_TOK itself and scores
    # zero. The distinction matters: B's shortcut is a fixed offset, not a fixed token.)
    assert all(i.seq[-2] == i.target for i in TASKS["B_previous"](400, 1))


def test_task_c_head_symbol_occurs_exactly_twice_and_is_unambiguous():
    for item in task_c(500, 3):
        head = item.seq[-1]
        assert item.seq.count(head) == 2, "head must occur exactly twice"
        first = item.seq.index(head)
        assert item.seq[first + 1] == item.target
        assert item.seq[-2] != item.target, "previous-token rule must not apply"


def test_task_c_has_no_duplicate_symbols_within_an_item():
    """Every symbol in an induction item is distinct except the repeated head.

    Otherwise a symbol could appear as both filler and continuation and a frequency rule would
    help.
    """
    for item in task_c(400, 4):
        body = item.seq[:-1]
        head = item.seq[-1]
        others = [t for t in body if t != head]
        assert len(set(others)) == len(others), f"duplicate filler in {item.seq}"


def test_counterfactual_answers_change_with_the_query():
    """Fix the context, change the query, require a different answer (Task D)."""
    for item in task_d(300, 777):
        pairs = [(item.seq[i], item.seq[i + 1]) for i in range(0, len(item.seq) - 2, 2)]
        assert len({v for _k, v in pairs}) == len(pairs), "duplicate values in an episode"
        answers = dict(pairs)
        assert len(set(answers.values())) == len(answers)
        assert answers[item.seq[-1]] == item.target


def test_counterfactual_previous_token_task():
    """Task B: changing only the last context token must change the required answer."""
    for item in TASKS["B_previous"](200, 9):
        assert item.seq[-2] == item.target
        assert item.seq[-1] == PREV_TOK


def test_task_d_uses_the_m25_withheld_bindings():
    """The decisive split check.

    Training on the held-out pool lets a 5-gram reach 0.997 by memorisation; training on the
    complement and evaluating on the withheld pool must leave the n-gram at chance. Without
    this, Task D repeats M25's original 47%-overlap mistake.
    """
    held, train_b = m25_binding_pools()
    assert not (held & train_b), "binding pools overlap"
    assert len(held) == 16 and len(train_b) == 48
    tr = task_d(1500, 10, binding_pool=train_b)
    te = task_d(600, 777, binding_pool=held)
    honest = ngram_baseline(tr, te, 5)
    leaky = ngram_baseline(task_d(1500, 10, binding_pool=held), te, 5)
    assert honest < 0.20, f"honest n-gram on held-out bindings = {honest:.3f}"
    assert leaky > 0.90, "control failed: training on the eval pool should memorise it"


def test_task_d_bindings_are_disjoint_from_training():
    held, train_b = m25_binding_pools()
    te = task_d(400, 777, binding_pool=held)
    seen = {tuple(sorted([(i.seq[k], i.seq[k + 1]) for k in range(0, len(i.seq) - 2, 2)]))
            for i in te}
    # every pair actually present must be one of the withheld bindings
    for item in te:
        for k in range(0, len(item.seq) - 2, 2):
            assert (item.seq[k], item.seq[k + 1]) in held


@pytest.mark.parametrize("task", ALL)
def test_generation_is_reproducible_across_processes(task):
    """The M25 generator used `hash(str)`, which is randomised per process.

    Same (task, seed) must give the same fingerprint in a FRESH interpreter, not merely twice in
    one. This test shells out so it actually exercises a new process, which is the only way the
    original defect is visible.
    """
    code = (f"import sys; sys.path.insert(0,{str(ROOT)!r});\n"
            f"from tests.m26.tasks_v1 import TASKS, fingerprint\n"
            f"print(fingerprint(TASKS[{task!r}](120, 777)))")
    outs = {subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip()
            for _ in range(2)}
    assert len(outs) == 1, f"{task}: generation differs across processes: {outs}"
    assert outs.pop() == fingerprint(TASKS[task](120, 777))


def test_task_d_validator_rejects_a_duplicate_value_episode():
    """The M25 validator must still reject duplicate values, since that defect is what made
    M24's fixed-slot floor wrong in the first place."""
    from tests.m25.retrieval_v2 import Episode, SEP, InvariantViolation, check_episode
    ep = Episode(seq=[100, 200, 101, 200, SEP, 100], target=200, query=100,
                 pairs=((100, 200), (101, 200)))
    with pytest.raises(InvariantViolation):
        check_episode(ep, 2)


def test_kernel_rejects_sequences_longer_than_ctx():
    """M26 finding: the kernel returns -1.0 when T > ctx and leaves the logits buffer
    unwritten, and callers read stale memory. The first M26 curriculum run segfaulted on a
    19-token induction sequence with ctx=16. It must raise instead of corrupting memory."""
    from skyla.native.kernel import NativeKernel
    from skyla.native.train_kernel import init_kernel_weights
    k = NativeKernel(512, 32, 1, 16)
    init_kernel_weights(k, seed=1)
    long_seq = list(range(300, 319))
    with pytest.raises(ValueError, match="exceeds the model's context"):
        k.forward(long_seq, targets=None, want_logits=True)
    # backward without a matching forward fails on the cache check first, which is also
    # correct; use a legal forward then a too-long backward to reach the length guard.
    # backward needs a preceding forward WITH targets, so give it one of legal length, then
    # call backward with an over-long sequence to reach the length guard.
    short = list(range(300, 316))
    k.forward(short, targets=short[1:] + [301], want_logits=False)
    with pytest.raises(ValueError, match="exceeds the model's context"):
        k.backward(long_seq, long_seq[1:] + [301], scale=1.0)
