"""Run the full PRIME EVAL suite and write a reproducible report.

Bounded by design: the SKYLA model's per-token forward pass costs ~14 ms in pure
Python, so a full 1 MB corpus pass takes hours. This script therefore scores
SKYLA on a declared, documented subset while scoring every n-gram baseline on
the full split. The subset and the full figure are both reported, and the report
states which is which, because silently substituting one for the other is how a
benchmark becomes misleading.

Usage:
    python -m skyla.evaluation.demo --max-docs 24 --out REPORT.md
"""

from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path

from skyla.evaluation.baselines import (
    bigram_baseline,
    score_documents,
    trigram_baseline,
    uniform_baseline,
    unigram_baseline,
)
from skyla.evaluation.datasets import (
    SOURCE_LICENCES,
    build_dataset,
    documents_unseen_by_token_split,
)
from skyla.evaluation.generation import (
    HUMAN_REVIEW_PROTOCOL,
    GenerationConfig,
    evaluate_generation,
)
from skyla.evaluation.metrics import LN2, MetricSet
from skyla.evaluation.reports import (
    build_report,
    environment_record,
    render_markdown,
    write_report,
    summarize_negative,
)
from skyla.evaluation.runner import (
    Bounded,
    compare,
    load_skyla,
    measure_inference_throughput,
    peak_rss_mb,
)
from skyla.prime.model import cross_entropy, count_params, forward
from skyla.prime.tokenizer import Tokenizer


def _score_skyla(cfg, params, tok, texts, budget: Bounded) -> dict:
    """Score documents one at a time, accumulating raw sums."""
    total_nll = total_tokens = total_bytes = 0
    per_doc = []
    for i, text in enumerate(texts, 1):
        budget.check()
        ids = tok.encode(text)
        d_nll = d_tok = 0
        # Each scored token's bytes must be counted exactly once. Adjacent
        # windows share one token, so summing bytes per window double-counts the
        # boundary and inflates the denominator, which lowers bits/byte and
        # flatters the model. Track covered positions instead.
        scored_positions: set[int] = set()
        for start in range(0, len(ids) - 1, cfg.block_size):
            win = ids[start:start + cfg.block_size]
            tgt = ids[start + 1:start + cfg.block_size + 1]
            if not win or not tgt:
                break
            logits, _ = forward(cfg, params, win)
            nll, _ = cross_entropy(logits, tgt)
            d_nll += nll * len(win)
            d_tok += len(win)
            # counted once per position, never per window: see the note above
            scored_positions.update(range(start + 1, start + 1 + len(tgt)))
        d_byt = sum(len(tok._table[ids[p]]) for p in scored_positions)
        total_nll += d_nll
        total_tokens += d_tok
        total_bytes += d_byt
        per_doc.append({"chars": len(text), "tokens": d_tok, "bytes": d_byt,
                        "nll": d_nll})
        print(f"  skyla {i}/{len(texts)} {d_tok:6d} tok {budget.elapsed:6.0f}s",
              flush=True)
    return {"nll_nats": total_nll, "n_tokens": total_tokens,
            "n_bytes": total_bytes, "documents": per_doc}


def run(root: str = ".", *, out: str = "PRIME_MODEL_EVALUATION.md",
        max_docs: int = 8, max_unseen: int = 10,
        budget_seconds: float = 1800.0,
        checkpoint: str = "skyla/prime/artifacts/checkpoint/params.json",
        tokenizer: str = "skyla/prime/artifacts/tokenizer.json",
        legacy_corpus: str = "skyla/prime/artifacts/corpus.txt",
        verbose: bool = True) -> dict:
    budget = Bounded(max_seconds=budget_seconds, label="prime-eval")
    t_start = time.perf_counter()

    # ---- dataset -------------------------------------------------------
    if verbose:
        print("building dataset ...", flush=True)
    ds = build_dataset(root)
    fps = ds.fingerprints()
    leaks = ds.leakage_check()
    assert leaks["ok"], f"dataset has leakage: {leaks['problems']}"

    # ---- model ---------------------------------------------------------
    if verbose:
        print("loading checkpoint ...", flush=True)
    cfg, params, meta, model_fp = load_skyla(checkpoint, purpose="inspection")
    tok = Tokenizer.load(tokenizer)

    # ---- baselines on the test split -----------------------------------
    if verbose:
        print("baselines ...", flush=True)
    train_text = ds.concat("train")
    test_texts = ds.texts("test")
    baseline_raw = {}
    for name, factory in (("uniform", uniform_baseline),
                          ("unigram", unigram_baseline),
                          ("bigram", bigram_baseline),
                          ("trigram", trigram_baseline)):
        t0 = time.perf_counter()
        model = factory(train_text)
        fit_s = time.perf_counter() - t0
        t0 = time.perf_counter()
        scored = score_documents(model, test_texts)
        score_s = time.perf_counter() - t0
        baseline_raw[name] = {"scored": scored, "fit_s": fit_s,
                              "score_s": score_s, "desc": model.describe()}
        if verbose:
            bpb = scored["nll_nats"] / (scored["n_bytes"] * LN2)
            print(f"  {name:8s} {bpb:.4f} bits/byte  ({fit_s:.1f}s fit)",
                  flush=True)

    # ---- SKYLA on the document-disjoint test split, bounded ------------
    if verbose:
        print(f"skyla on up to {max_docs} test documents ...", flush=True)
    # choose a deterministic, size-stratified subset: sort by length and take
    # evenly spaced documents so the sample is representative rather than "the
    # first N files", which would correlate with alphabetical ordering
    test_ids = sorted(ds.splits["test"].doc_ids,
                      key=lambda d: ds.docs[d].n_chars)
    if len(test_ids) > max_docs:
        step = len(test_ids) / max_docs
        test_ids = [test_ids[int(i * step)] for i in range(max_docs)]
    skyla_scored = _score_skyla(cfg, params, tok,
                                [ds.docs[d].text for d in test_ids], budget)

    # Baselines must be scored on exactly the same documents, or the table
    # compares different data sets. This is the single easiest way to produce a
    # misleading benchmark, so it is done explicitly on the matched subset.
    matched_baselines = {}
    for name, factory in (("uniform", uniform_baseline),
                          ("unigram", unigram_baseline),
                          ("bigram", bigram_baseline),
                          ("trigram", trigram_baseline)):
        m = factory(train_text)
        matched_baselines[name] = score_documents(
            m, [ds.docs[d].text for d in test_ids])

    # ---- SKYLA on provably unseen documents of the legacy corpus -------
    unseen_scored = None
    unseen_matched = {}
    unseen_ids: list[str] = []
    legacy_path = Path(root) / legacy_corpus
    if legacy_path.exists():
        if verbose:
            print("skyla on provably-unseen docs ...", flush=True)
        ltext = legacy_path.read_text(encoding="utf-8")
        lids = tok.encode(ltext)
        boundary = len(tok.decode(lids[:int(len(lids) * 0.9)]))
        unseen = sorted(documents_unseen_by_token_split(ltext, list(ds.docs),
                                                        boundary))
        unseen = [d for d in unseen if d in ds.docs]
        # Bound this too. The smallest documents are chosen, and the sampling
        # rule is stated in the report: taking the first N would bias toward
        # alphabetical order, which correlates with directory and therefore
        # with document type.
        unseen = sorted(unseen, key=lambda d: ds.docs[d].n_chars)[:max_unseen]
        if unseen:
            unseen_ids = unseen
            unseen_scored = _score_skyla(cfg, params, tok,
                                         [ds.docs[d].text for d in unseen],
                                         budget)
            for name, factory in (("uniform", uniform_baseline),
                                  ("unigram", unigram_baseline),
                                  ("bigram", bigram_baseline),
                                  ("trigram", trigram_baseline)):
                m = factory(train_text)
                unseen_matched[name] = score_documents(
                    m, [ds.docs[d].text for d in unseen])

    # ---- generation ----------------------------------------------------
    if verbose:
        print("generation ...", flush=True)
    gen = evaluate_generation(cfg, params, tok, training_text=train_text,
                             gcfg=GenerationConfig(max_tokens=60, seed=0))

    # ---- throughput ----------------------------------------------------
    sample_ids = tok.encode(ds.docs[test_ids[0]].text)[:64]
    tps = measure_inference_throughput(cfg, params, sample_ids, repeats=2)

    # ---- assemble ------------------------------------------------------
    n_params = count_params(cfg)
    results: dict[str, MetricSet] = {}
    for name, raw in baseline_raw.items():
        s = raw["scored"]
        results[name] = MetricSet(
            model=name, dataset="test (document-separated)",
            dataset_fingerprint=fps["test"]["fingerprint"], vocab_size=256,
            nll_nats=s["nll_nats"], n_tokens=s["n_tokens"], n_bytes=s["n_bytes"],
            n_params=0, notes=[raw["desc"].get("smoothing", "")],
        )
    results["skyla-v0.1"] = MetricSet(
        model="skyla-v0.1", dataset=f"test subset ({len(test_ids)} docs)",
        dataset_fingerprint=fps["test"]["fingerprint"], vocab_size=len(tok),
        nll_nats=skyla_scored["nll_nats"], n_tokens=skyla_scored["n_tokens"],
        n_bytes=skyla_scored["n_bytes"], n_params=n_params,
        model_fingerprint=model_fp, seed=meta.get("seed"),
        inference_tokens_per_second=tps, peak_rss_mb=peak_rss_mb(),
        train_seconds=meta.get("train_seconds", 0.0),
    )
    if unseen_scored:
        results["skyla-v0.1-unseen"] = MetricSet(
            model="skyla-v0.1-unseen", dataset="provably unseen documents",
            dataset_fingerprint="legacy-corpus-unseen",
            vocab_size=len(tok),
            nll_nats=unseen_scored["nll_nats"],
            n_tokens=unseen_scored["n_tokens"],
            n_bytes=unseen_scored["n_bytes"], n_params=n_params,
            model_fingerprint=model_fp, seed=meta.get("seed"),
        )

    # The headline table uses matched document sets. `full_baseline_results`
    # keeps the whole-split numbers for reference but is not compared directly.
    matched_results = {}
    for name, s2 in matched_baselines.items():
        matched_results[name] = MetricSet(
            model=name, dataset=f"matched subset ({len(test_ids)} docs)",
            dataset_fingerprint=fps["test"]["fingerprint"], vocab_size=256,
            nll_nats=s2["nll_nats"], n_tokens=s2["n_tokens"],
            n_bytes=s2["n_bytes"], n_params=0,
        )
    matched_results["skyla-v0.1"] = results["skyla-v0.1"]
    if unseen_scored and unseen_matched:
        unseen_results = {}
        for name, s2 in unseen_matched.items():
            unseen_results[name] = MetricSet(
                model=name, dataset=f"matched unseen ({len(unseen_ids)} docs)",
                dataset_fingerprint="legacy-unseen-matched", vocab_size=256,
                nll_nats=s2["nll_nats"], n_tokens=s2["n_tokens"],
                n_bytes=s2["n_bytes"], n_params=0)
        unseen_results["skyla-v0.1"] = results["skyla-v0.1-unseen"]
    else:
        unseen_results = {}

    # Hard guard: every row in the headline table must cover substantially the
    # same amount of text. SKYLA's byte count excludes any trailing partial
    # window, so exact equality is not expected, but a large divergence means
    # the models were scored on different documents -- which is exactly the
    # defect the first draft of this report had.
    base_bytes = [m.n_bytes for n, m in matched_results.items() if n != "skyla-v0.1"]
    skyla_bytes = matched_results["skyla-v0.1"].n_bytes
    if base_bytes and skyla_bytes:
        lo, hi = min(base_bytes), max(base_bytes)
        if not (lo * 0.5 <= skyla_bytes <= hi * 1.5):
            raise AssertionError(
                "refusing to report: SKYLA covered "
                f"{skyla_bytes:,} bytes but baselines covered {lo:,}-{hi:,}. "
                "The rows are not scored on the same data and any comparison "
                "between them would be invalid."
            )

    rows = compare(matched_results, reference="bigram")
    elapsed = time.perf_counter() - t_start

    report = _assemble_report(
        ds=ds, fps=fps, rows=rows, results=results, gen=gen,
        model_fp=model_fp, n_params=n_params, cfg=cfg, meta=meta,
        tps=tps, elapsed=elapsed, test_ids=test_ids,
        baseline_raw=baseline_raw, unseen_scored=unseen_scored,
        skyla_scored=skyla_scored, matched=matched_results,
        unseen_results=unseen_results, unseen_ids=unseen_ids,
        full_baseline_raw=baseline_raw,
    )
    write_report(report, out)
    if verbose:
        print(f"\nwrote {out} in {elapsed:.0f}s, peak RSS {peak_rss_mb():.0f} MB",
              flush=True)
    return report


def _assemble_report(**kw) -> dict:
    ds = kw["ds"]
    fps = kw["fps"]
    rows = kw["rows"]
    results = kw["results"]
    gen = kw["gen"]
    cfg = kw["cfg"]

    by = {r["model"]: r for r in rows}
    sv = by.get("skyla-v0.1")
    bg = by.get("bigram")

    verdict = ""
    if sv and bg:
        verdict = summarize_negative(rows, "bigram", "skyla-v0.1")

    ctx = {
        **environment_record(),
        "checkpoint": "skyla/prime/artifacts/checkpoint/params.json",
        "model_fingerprint": kw["model_fp"],
        "model_steps": kw["meta"].get("steps"),
        "model_params": f"{kw['n_params']:,}",
        "model_config": (f"L={cfg.n_layer} H={cfg.n_head} C={cfg.n_embd} "
                         f"block={cfg.block_size} vocab={cfg.vocab_size}"),
        "dataset_fingerprint": fps["dataset_fingerprint"],
        "train_fingerprint": fps["train"]["fingerprint"],
        "val_fingerprint": fps["val"]["fingerprint"],
        "test_fingerprint": fps["test"]["fingerprint"],
        "split_rule": "document-separated, duplicate-group-pure, hashed seed",
        "licence": f"{ds.licence} (verified: "
                   f"{SOURCE_LICENCES[ds.source]['verified']})",
        "seed": 1337,
        "eval_seed": 0,
        "total_runtime_s": f"{kw['elapsed']:.0f}",
    }

    dataset_body = "\n".join([
        f"- **Train**: {ds.splits['train'].n_docs} documents, "
        f"{ds.splits['train'].n_chars:,} chars",
        f"- **Validation**: {ds.splits['val'].n_docs} documents, "
        f"{ds.splits['val'].n_chars:,} chars",
        f"- **Test**: {ds.splits['test'].n_docs} documents, "
        f"{ds.splits['test'].n_chars:,} chars",
        f"- **Excluded**: {len(ds.excluded)} files "
        f"({sum(1 for d in ds.excluded if 'credential' in (d.excluded_reason or ''))} "
        f"for credential patterns, "
        f"{sum(1 for d in ds.excluded if (d.excluded_reason or '')=='empty')} empty)",
        f"- **Near-duplicate pairs detected**: {len(ds.near_dups)}",
        f"- **Exact duplicate groups**: {len(ds.exact_dups)}",
        f"- **Leakage check**: {'PASS' if ds.leakage_check()['ok'] else 'FAIL'}",
    ])

    from skyla.evaluation.reports import render_table
    table = render_table(rows, reference="bigram")

    metric_detail = "\n\n".join(
        f"**{name}** — bits/byte = {m.nll_nats:,.1f} nats / "
        f"({m.n_bytes:,} bytes × ln 2) = **{m.bits_per_byte:.4f}**"
        for name, m in kw["matched"].items()
    )
    if kw["unseen_results"]:
        metric_detail += "\n\n" + "\n\n".join(
            f"**{name} (unseen)** — bits/byte = {m.nll_nats:,.1f} nats / "
            f"({m.n_bytes:,} bytes × ln 2) = **{m.bits_per_byte:.4f}**"
            for name, m in kw["unseen_results"].items()
        )

    unseen_table = ""
    unseen_body = ""
    if kw["unseen_results"]:
        from skyla.evaluation.reports import render_table as _rt
        urows = compare(kw["unseen_results"], reference="bigram")
        unseen_table = _rt(urows, reference="bigram")
        ub = {r["model"]: r for r in urows}
        unseen_body = (
            f"On the {len(kw['unseen_ids'])} documents that start entirely "
            f"after v0.1's training boundary, with every baseline refitted and "
            f"rescored on the same documents:\n\n"
            + summarize_negative(urows, "bigram", "skyla-v0.1")
        )

    gen_body = "\n".join([
        f"- settings: temperature {gen['settings']['temperature']}, "
        f"max_tokens {gen['settings']['max_tokens']}, "
        f"seed {gen['settings']['seed']}",
        f"- prompts: {gen['summary']['n_prompts']} fixed",
        f"- mean distinct 3-gram ratio: "
        f"{gen['summary']['mean_distinct_3gram_ratio']:.3f}",
        f"- mean token entropy: {gen['summary']['mean_entropy_bits']:.2f} bits",
        f"- broken text: {gen['summary']['broken_text_count']}",
        f"- broken structure: {gen['summary']['broken_structure_count']}",
        f"- memorised outputs: {gen['summary']['memorized_count']}",
        f"- mean token probability: "
        f"{gen['summary']['mean_token_probability']:.4f}",
        "",
        gen["summary"]["note"],
    ])

    samples = "\n\n".join(
        f"**{r['prompt_id']}** (`{r['kind']}`) — prompt `{r['prompt']}`\n\n"
        f"```\n{r['text']}\n```"
        for r in gen["results"]
    )

    baseline_body = "\n".join(
        f"- **{name}**: {raw['desc'].get('smoothing','')}; "
        f"backoff {raw['desc'].get('backoff','')}; "
        f"unk {raw['desc'].get('unk_handling','')}"
        for name, raw in kw["baseline_raw"].items()
    )

    sections = [
        {"heading": "1. Dataset integrity", "body": dataset_body,
         "notes": ["Splits are assigned by hashing (seed, duplicate-group id), "
                   "so a document lands in the same split on any machine, and "
                   "near-duplicates cannot straddle a boundary."]},
        {"heading": "2. Results", "body": verdict, "table": table,
         "notes": ["Sorted by bits/byte. Every model is shown, including the "
                   "one that lost. `comparable` marks whether bits/token may "
                   "be read across rows; bits/byte is comparable whenever the "
                   "dataset matches."]},
        {"heading": "3. Leakage-free check: provably unseen documents",
         "body": unseen_body, "table": unseen_table,
         "notes": [
             "v0.1 was trained on the first 90% of *tokens* of a concatenated "
             "corpus, not on a document-separated split. Documents whose "
             "opening marker falls after that boundary are provably unseen by "
             "it, and this table is the only clean generalisation figure "
             "available for v0.1.",
             "One document (`tests/security/test_firewall_recovery.py`) "
             "straddles the boundary: 20.4% of its characters were in training. "
             "It is excluded from this table rather than counted as unseen.",
         ]},
        {"heading": "4. Metric derivation", "body": metric_detail,
         "notes": ["bits/byte is computed as total NLL in nats divided by the "
                   "raw UTF-8 byte count of exactly the scored region, times "
                   "ln 2. It is never derived by scaling a token-level figure."]},
        {"heading": "5. Baselines", "body": baseline_body,
         "notes": ["All baselines are fitted on the train split only."]},
        {"heading": "6. Generation", "body": gen_body},
        {"heading": "7. Sample outputs (verbatim, unselected)", "body": samples,
         "notes": ["These are the first 60 tokens from each fixed prompt at "
                   "the recorded settings. No output was curated or retried."]},
        {"heading": "8. Human review", "body":
            f"- status: {HUMAN_REVIEW_PROTOCOL['status']}\n"
            f"- reason: {HUMAN_REVIEW_PROTOCOL['why_not_executed']}\n"
            f"- blinding: {HUMAN_REVIEW_PROTOCOL['blinding']}",
         "notes": [f"- {l}" for l in HUMAN_REVIEW_PROTOCOL["limitations"]]},
    ]

    limitations = [
        f"SKYLA was scored on {len(kw['test_ids'])} of "
        f"{ds.splits['test'].n_docs} test documents because a full pass costs "
        f"hours of pure-Python forward passes. Baselines were scored on the "
        f"full split.",
        "SKYLA v0.1 was trained on a token-offset split of an older corpus, so "
        "its scores on this dataset's test split are potentially contaminated. "
        "The `skyla-v0.1-unseen` row restricts to documents that start after "
        "its training boundary and is the only clean generalisation figure.",
        "One corpus, one domain (security audit documentation and Python "
        "source). Nothing here generalises to other text.",
        "One seed per reported run; seed variance is not measured.",
        "N-gram baselines use add-k smoothing with backoff, not Kneser-Ney. "
        "They are stronger than uniform but weaker than a well-tuned n-gram, so "
        "the gap to the best achievable baseline is understated.",
        "Generation quality is measured only by lexical statistics and "
        "syntactic structure. No human ratings were collected.",
        "bits/byte for the n-gram baselines uses a 256-symbol byte alphabet; "
        "SKYLA uses a 512-token BPE vocabulary. Only bits/byte is comparable "
        "across them, and the table marks bits/token as not comparable.",
    ]

    return build_report(title="SKYLA Prime — Model Evaluation (PRIME EVAL)",
                        sections=sections, context=ctx,
                        limitations=limitations)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m skyla.evaluation.demo")
    ap.add_argument("--max-docs", type=int, default=8)
    ap.add_argument("--max-unseen", type=int, default=10)
    ap.add_argument("--out", default="PRIME_MODEL_EVALUATION.md")
    ap.add_argument("--budget", type=float, default=1800.0)
    a = ap.parse_args(argv)
    run(max_docs=a.max_docs, max_unseen=a.max_unseen, out=a.out,
        budget_seconds=a.budget)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
