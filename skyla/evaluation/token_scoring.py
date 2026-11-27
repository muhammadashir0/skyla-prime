"""Shared token-level scoring with exact byte accounting.

This module is the single implementation of "score a token sequence under a
model and report a byte-normalised loss". Both the training CLI
(`skyla/prime/cli.py`) and the evaluation runner (`skyla/evaluation/runner.py`)
call it, so there is exactly one place where the denominator is computed.

That is the point. The v0.1 defect happened because two code paths computed the
same metric and only one was corrected. Sharing the implementation makes that
class of bug structurally impossible rather than a matter of remembering.

Correctness rules, all enforced rather than documented:

  * Scored regions are non-overlapping and contiguous from position 1 to the
    last scoreable position. Position 0 has no predecessor and is never scored.
  * Every scored position is counted once in both the NLL sum and the byte
    denominator, so the two cannot be weighted differently.
  * Bytes come from the tokenizer's byte table, summed per position. For a
    byte-level vocabulary that is exact, including when a multi-byte character
    is split across two tokens.
  * The scored byte count is checked against the UTF-8 length of the source
    text. It can never exceed it, and that single bound is what would have
    caught the original 4.99x error immediately.
"""

from __future__ import annotations

from skyla.evaluation.metrics import ByteAccounting, exact_bits_per_byte


def window_plan(n_tokens: int, block_size: int) -> list[tuple[int, int]]:
    """Non-overlapping windows as (start, block_size) pairs.

    A window predicts `tgt = ids[start+1 : start+block+1]` from
    `ids[start : start+block]`. The final window is truncated, and positions
    left without a target are simply not scored.
    """
    if block_size < 1:
        raise ValueError(f"block_size must be positive, got {block_size}")
    if n_tokens < 2:
        return []
    plan = []
    for start in range(0, n_tokens - 1, block_size):
        plan.append((start, min(block_size, n_tokens - 1 - start)))
    return plan


def score_token_sequence(*, tokenizer, ids: list[int], block_size: int,
                         forward_fn, loss_fn, source_bytes: int | None = None,
                         ) -> dict:
    """Score `ids` in non-overlapping windows, with exact byte accounting.

    `forward_fn(prefix) -> logits` and `loss_fn(logits, targets) -> (mean_nll, _)`
    are injected so this works for any model without importing one.

    Returns nll_nats, n_tokens, n_bytes, n_windows, bits_per_byte, and the
    windows scored. Raises rather than returning a metric if the accounting is
    inconsistent.
    """
    if not ids:
        raise ValueError("cannot score an empty token sequence")

    acc = ByteAccounting(tokenizer)
    n_windows = 0
    for start, length in window_plan(len(ids), block_size):
        prefix = ids[start:start + length]
        targets = ids[start + 1:start + length + 1]
        if not prefix or not targets:
            break
        logits = forward_fn(prefix)
        mean_nll, _ = loss_fn(logits, targets)
        if length != len(targets):
            raise AssertionError(
                f"window at {start} has {length} positions but "
                f"{len(targets)} targets"
            )
        # `mean_nll` is per position; scale back to a sum before accumulating,
        # so windows of different lengths are weighted by their real length.
        acc.add_scored(start + 1, start + 1 + len(targets))
        acc.add_nll(mean_nll * len(targets))
        n_windows += 1

    totals = acc.finish(ids)
    bpb = exact_bits_per_byte(totals["nll_nats"], totals["n_tokens"],
                              totals["n_bytes"], max_bytes=source_bytes)
    return {**totals, "n_windows": n_windows, "bits_per_byte": bpb,
            "bits_per_token": totals["nll_nats"] / (totals["n_tokens"] * 0.6931471805599453),
            "cross_entropy": totals["nll_nats"] / totals["n_tokens"]}


def score_documents(*, tokenizer, texts: list[str], block_size: int,
                    forward_fn, loss_fn) -> dict:
    """Score several documents, each scored independently and summed.

    Documents are scored separately so no window can span a document boundary,
    and byte totals are summed from each document's own accounting.
    """
    total_nll = 0.0
    total_tokens = 0
    total_bytes = 0
    per_doc = []
    for text in texts:
        ids = tokenizer.encode(text)
        if len(ids) < 2:
            per_doc.append({"chars": len(text), "tokens": len(ids),
                            "n_tokens": 0, "n_bytes": 0, "nll_nats": 0.0,
                            "skipped": "fewer than 2 tokens"})
            continue
        r = score_token_sequence(tokenizer=tokenizer, ids=ids,
                                 block_size=block_size, forward_fn=forward_fn,
                                 loss_fn=loss_fn,
                                 source_bytes=len(text.encode()))
        total_nll += r["nll_nats"]
        total_tokens += r["n_tokens"]
        total_bytes += r["n_bytes"]
        per_doc.append({"chars": len(text), "tokens": len(ids),
                        "n_tokens": r["n_tokens"], "n_bytes": r["n_bytes"],
                        "nll_nats": r["nll_nats"],
                        "bits_per_byte": r["bits_per_byte"]})
    if total_tokens == 0:
        raise ValueError("no scoreable documents")
    return {"nll_nats": total_nll, "n_tokens": total_tokens,
            "n_bytes": total_bytes, "documents": per_doc,
            "bits_per_byte": exact_bits_per_byte(total_nll, total_tokens,
                                                 total_bytes)}
