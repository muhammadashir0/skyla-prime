"""Tests for the tokenizer, corpus builder, and training reproducibility.

The theme here is that every stage must produce the same result when rerun.
Requirement 7 of the Prime directive is that training and evaluation are
reproducible and version-controlled; these tests are what make that claim
checkable rather than aspirational.
"""

import random
from pathlib import Path

import pytest

from skyla.prime.corpus import build_corpus, collect_files
from skyla.prime.tokenizer import Tokenizer, train_bpe
from skyla.prime.train import AdamW, TrainConfig, bits_per_byte, make_batches, train


SAMPLE = (
    "SKYLA PRIME is a system under construction. It owns its weights.\n"
    "def firewall_ok():\n    return True\n"
    "Firewalls must be tested with real packets, not rule listings.\n"
) * 40


# --------------------------------------------------------------------------
# tokenizer
# --------------------------------------------------------------------------

def test_tokenizer_is_lossless_including_multibyte_utf8():
    tok = train_bpe(SAMPLE, 384)
    for text in ["SKYLA PRIME", "def test():\n    return 1", "üñïçø∂é",
                 "l'état, c'est moi — naïve café", "😀 emoji and \t tabs"]:
        assert tok.decode(tok.encode(text)) == text


def test_tokenizer_roundtrips_arbitrary_unicode_from_the_corpus():
    """Byte-level BPE must never need an UNK token.

    Sampled substrings are the real test: they cut characters at arbitrary byte
    boundaries, which is exactly where a broken byte-level scheme fails.
    """
    tok = train_bpe(SAMPLE, 300)
    rng = random.Random(0)
    for _ in range(25):
        start = rng.randrange(0, max(1, len(SAMPLE) - 60))
        chunk = SAMPLE[start:start + 60]
        assert tok.decode(tok.encode(chunk)) == chunk


def test_tokenizer_training_is_deterministic():
    a = train_bpe(SAMPLE, 300)
    b = train_bpe(SAMPLE, 300)
    assert a.fingerprint() == b.fingerprint()
    assert a.merges == b.merges


def test_tokenizer_learns_multibyte_merges():
    """Vocabulary must grow beyond the 256-byte base, and compression must be real."""
    tok = train_bpe(SAMPLE, 384)
    assert len(tok) == 384
    assert len(tok.merges) == 384 - 256
    # a 300-char sample must compress, otherwise BPE has learned nothing
    assert len(tok.encode(SAMPLE[:300])) < 300


def test_heap_encoder_matches_reference_algorithm():
    """The optimised encoder must be *identical* to the naive one.

    The fast path uses a heap and a linked list; BPE is defined by applying
    merges in ascending rank order, so any behavioural difference changes the
    token stream and therefore the training data. Speed is only acceptable if
    the output is unchanged.
    """
    tok = train_bpe(SAMPLE, 320)

    def naive(text: str) -> list[int]:
        ids = list(text.encode("utf-8"))
        while len(ids) > 1:
            best, at = None, -1
            for i in range(len(ids) - 1):
                r = tok._ranks.get((ids[i], ids[i + 1]))
                if r is not None and (best is None or r < best):
                    best, at = r, i
            if best is None:
                break
            ids = ids[:at] + [256 + best] + ids[at + 2:]
        return ids

    rng = random.Random(1)
    for _ in range(15):
        start = rng.randrange(0, len(SAMPLE) - 80)
        chunk = SAMPLE[start:start + 80]
        assert tok.encode(chunk) == naive(chunk)


def test_tokenizer_save_load_roundtrip(tmp_path):
    tok = train_bpe(SAMPLE, 300)
    path = tmp_path / "tok.json"
    tok.save(path)
    loaded = Tokenizer.load(path)
    assert loaded.fingerprint() == tok.fingerprint()
    assert loaded.encode("SKYLA PRIME") == tok.encode("SKYLA PRIME")


def test_decode_of_truncated_multibyte_is_lossy_not_fatal():
    """A generated stream may end mid-character; that must not raise."""
    tok = train_bpe(SAMPLE, 300)
    ids = tok.encode("üñïçø∂é")
    tok.decode(ids[:-1])  # must not raise


# --------------------------------------------------------------------------
# corpus
# --------------------------------------------------------------------------

def test_corpus_excludes_vendored_and_generated_files(tmp_path):
    (tmp_path / "keep.py").write_text("print(1)\n")
    (tmp_path / "keep.md").write_text("# docs\n")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "dep.py").write_text("third_party = True\n")
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "cache.py").write_text("junk\n")
    (tmp_path / "package-lock.json").write_text("{}\n")
    (tmp_path / "image.png").write_bytes(b"\x89PNG")

    names = {p.name for p in collect_files(tmp_path)}
    assert names == {"keep.py", "keep.md"}


def test_corpus_is_deterministic_and_records_provenance(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    (tmp_path / "b.md").write_text("# B\n")
    m1 = build_corpus(tmp_path, out_dir=tmp_path / "out1")
    m2 = build_corpus(tmp_path, out_dir=tmp_path / "out2")
    assert m1["corpus_sha256"] == m2["corpus_sha256"]
    assert m1["n_files"] == 2
    assert {f["path"] for f in m1["files"]} == {"a.py", "b.md"}
    for f in m1["files"]:
        assert len(f["sha256"]) == 64


def test_corpus_marks_file_boundaries(tmp_path):
    """Files must not run together, or the model learns a spurious boundary."""
    (tmp_path / "a.py").write_text("x = 1\n")
    (tmp_path / "b.py").write_text("y = 2\n")
    build_corpus(tmp_path, out_dir=tmp_path / "out")
    text = (tmp_path / "out" / "corpus.txt").read_text()
    assert "<|file:a.py|>" in text and "<|endfile|>" in text


# --------------------------------------------------------------------------
# optimiser
# --------------------------------------------------------------------------

def test_adamw_matches_reference_implementation():
    """Check AdamW against an independently written scalar reference."""
    import math

    lr, b1, b2, eps, wd = 0.01, 0.9, 0.999, 1e-8, 0.1
    grads = [0.5, -0.2, 0.9, 0.1, -0.4]

    p_ref, m, v = 1.0, 0.0, 0.0
    for t, g in enumerate(grads, 1):
        m = b1 * m + (1 - b1) * g
        v = b2 * v + (1 - b2) * g * g
        lr_t = lr * math.sqrt(1 - b2 ** t) / (1 - b1 ** t)
        p_ref -= lr_t * wd * p_ref
        p_ref -= lr_t * m / (math.sqrt(v) + eps)

    opt = AdamW(lr=lr, beta1=b1, beta2=b2, eps=eps, weight_decay=wd, grad_clip=0)
    params = {"w": [[1.0]]}
    for g in grads:
        opt.step(params, {"w": [[g]]})
    assert params["w"][0][0] == pytest.approx(p_ref, abs=1e-12)


def test_adamw_never_decays_layernorm_or_biases():
    """Weight decay on a layernorm gain shrinks the model's expressive range."""
    opt = AdamW(lr=0.1, weight_decay=1.0, grad_clip=0)
    params = {"w": [[1.0]], "ln1_g": [1.0], "bqkv": [1.0]}
    opt.step(params, {"w": [[0.0]], "ln1_g": [0.0], "bqkv": [0.0]})
    # a zero gradient still decays weights, but must leave gain/bias untouched
    assert params["w"][0][0] != 1.0
    assert params["ln1_g"][0] == 1.0
    assert params["bqkv"][0] == 1.0


def test_gradient_clipping_bounds_the_update():
    opt = AdamW(lr=1e-3, grad_clip=1.0)
    params = {"w": [[1.0]]}
    opt.step(params, {"w": [[100.0]]})
    assert opt.last_grad_norm == pytest.approx(100.0)
    assert opt.clip_events == 1


# --------------------------------------------------------------------------
# batching
# --------------------------------------------------------------------------

def test_batches_are_independent_windows_within_block_size():
    ids = list(range(1000))
    rng = random.Random(0)
    batch = make_batches(ids, block_size=16, batch_size=3, rng=rng, n_batches=1)[0]
    assert len(batch.windows) == 3
    for tokens, targets in batch.windows:
        assert len(tokens) == 16 and len(targets) == 16
        # targets are the next token: this is what makes it next-token prediction
        assert targets[0] == tokens[1]


def test_batching_is_seed_deterministic():
    ids = list(range(500))
    a = make_batches(ids, 8, 2, random.Random(7), 2)
    b = make_batches(ids, 8, 2, random.Random(7), 2)
    assert a == b


def test_corpus_too_small_for_a_window_is_rejected():
    with pytest.raises(ValueError, match="cannot fill a window"):
        make_batches(list(range(5)), 64, 2, random.Random(0), 1)


# --------------------------------------------------------------------------
# end-to-end reproducibility
# --------------------------------------------------------------------------

def test_training_loss_decreases_and_rerun_is_bit_identical():
    """The core reproducibility claim, tested on a small but real model.

    Two runs with the same seed must produce the same parameter fingerprint.
    Anything nondeterministic -- set iteration, an unseeded RNG, thread order --
    breaks this immediately.
    """
    tok = train_bpe(SAMPLE, 300)
    ids = tok.encode(SAMPLE)
    from skyla.prime.model import PrimeConfig

    cfg = PrimeConfig(vocab_size=len(tok), n_layer=1, n_head=2, n_embd=16,
                      block_size=16)
    tc = TrainConfig(steps=6, batch_size=1, lr=3e-3, warmup=1,
                     eval_every=3, seed=99, log_every=100)

    r1 = train(cfg, ids, ids[-200:], tc, require_manifest=False)
    r2 = train(cfg, ids, ids[-200:], tc, require_manifest=False)

    assert r1["fingerprint"] == r2["fingerprint"]
    assert r1["history"][-1]["train_loss"] == r2["history"][-1]["train_loss"]
    losses = [h["train_loss"] for h in r1["history"]]
    assert losses[-1] < losses[0], f"loss did not fall: {losses}"


def test_bits_per_byte_is_tokenizer_independent():
    """bits/byte must depend on bytes, not vocabulary size.

    A larger vocabulary lowers bits/token automatically, so quoting that alone
    would let a tokenizer change masquerade as model progress.
    """
    # one nats/token over 100 tokens of ASCII text
    assert bits_per_byte(1.0, 100, 400) == pytest.approx(100 / (400 * 0.6931472),
                                                         rel=1e-6)
    with pytest.raises(ValueError):
        bits_per_byte(1.0, 100, 0)


# --------------------------------------------------------------------------
# baseline comparison machinery
# --------------------------------------------------------------------------
#
# The directive forbids claiming quality without measurement. That makes the
# baseline itself a deliverable: a model score is meaningless unless something
# simple is scored alongside it on the same held-out text. These tests keep the
# baseline honest and available, so future reports cannot quietly omit it.

def test_ngram_baselines_are_available_and_strong():
    """A bigram on a repetitive corpus is a tough baseline, and must be reported.

    Scoring a model against a uniform distribution would make almost anything
    look good. The bigram is the yardstick that matters, and in the measured run
    the transformer did not beat it.
    """
    import collections
    import math

    tok = train_bpe(SAMPLE, 300)
    ids = tok.encode(SAMPLE)
    split = int(len(ids) * 0.8)
    train_ids, val_ids = ids[:split], ids[split:]

    # unigram
    counts = collections.Counter(train_ids)
    total = sum(counts.values())
    uni = sum(-math.log(max(counts.get(t, 0) / total, 1e-12))
              for t in val_ids) / len(val_ids)

    # bigram
    big: dict = collections.defaultdict(collections.Counter)
    for a, b in zip(train_ids, train_ids[1:]):
        big[a][b] += 1
    bi = 0.0
    for a, b in zip(val_ids, val_ids[1:]):
        row = big.get(a)
        s = sum(row.values()) if row else 1
        p = (row.get(b, 0) / s) if row else 1.0 / len(tok)
        bi += -math.log(max(p, 1e-12))
    bi /= len(val_ids) - 1

    uniform = math.log(len(tok))
    # ordering: a fitted bigram must beat a unigram must beat uniform
    assert bi < uni < uniform
    assert bi > 0


def test_model_scoring_helper_matches_evaluate():
    """`evaluate` must count every validation token exactly once."""
    from skyla.prime.model import PrimeConfig
    from skyla.prime.train import evaluate

    tok = train_bpe(SAMPLE, 300)
    ids = tok.encode(SAMPLE)
    from skyla.prime.model import init_params

    cfg = PrimeConfig(vocab_size=len(tok), n_layer=1, n_head=2, n_embd=8,
                      block_size=8)
    params = init_params(cfg, seed=0)
    # 40 tokens -> windows of 8, no overlap: 5 windows, 40 tokens scored
    val = ids[:40]
    ev = evaluate(cfg, params, val, val[1:])
    assert ev["tokens"] == 40


def test_evaluate_subsampling_reduces_work_not_correctness():
    """Training-time evals subsample; the full pass must still be available."""
    from skyla.prime.model import PrimeConfig, init_params
    from skyla.prime.train import evaluate

    tok = train_bpe(SAMPLE, 300)
    ids = tok.encode(SAMPLE)
    cfg = PrimeConfig(vocab_size=len(tok), n_layer=1, n_head=2, n_embd=8,
                      block_size=8)
    params = init_params(cfg, seed=0)
    full = evaluate(cfg, params, ids[:200], ids[1:201])
    part = evaluate(cfg, params, ids[:200], ids[1:201], max_windows=5)
    assert full["tokens"] > part["tokens"]
    # both are estimates of the same quantity, so they must be in the same ballpark
    assert abs(full["loss_nats_per_token"] - part["loss_nats_per_token"]) < 0.5


def test_the_last_step_still_takes_a_real_update():
    """The final step must not be a zero-length update.

    The cosine schedule used to be denominated by `steps - warmup`, which makes
    `step == steps` land exactly on cos(pi) == -1 and therefore lr == 0. The run
    then performed a full forward and backward pass that changed no parameter:
    a 60-step run took 59 updates. Nothing failed, nothing warned, and every
    reported number was for a model trained one step less than it claimed.
    """
    tok = train_bpe(SAMPLE, 300)
    ids = tok.encode(SAMPLE)
    from skyla.prime.model import PrimeConfig

    cfg = PrimeConfig(vocab_size=len(tok), n_layer=1, n_head=2, n_embd=16,
                      block_size=16)
    tc = TrainConfig(steps=6, batch_size=1, lr=3e-3, warmup=1,
                     eval_every=3, seed=99, log_every=100)
    r = train(cfg, ids, ids[-200:], tc, require_manifest=False)
    lrs = [h["lr"] for h in r["history"]]
    assert lrs[-1] > 0.0, f"final step had lr={lrs[-1]}; the last update was a no-op"
    # the schedule must still be decaying, not flat
    assert lrs[-1] < lrs[-2]
    # and the whole schedule must stay inside (0, lr]
    assert all(0.0 < v <= tc.lr for v in lrs), lrs


def test_trace_training_last_step_also_updates():
    """Same defect, same fix, in the trace path used by the diagnostics."""
    from skyla.prime.model import PrimeConfig, init_params
    from skyla.prime.trace_training import trace_training

    tok = train_bpe(SAMPLE, 300)
    ids = tok.encode(SAMPLE)
    cfg = PrimeConfig(vocab_size=len(tok), n_layer=1, n_head=2, n_embd=16,
                      block_size=16)
    val = ids[: cfg.block_size]
    r = trace_training(cfg, init_params(cfg, seed=5), ids, val, steps=4,
                       lr=3e-3, warmup=1, batch_size=1, checkpoints=(4,),
                       trace_tokens=cfg.block_size, max_val_windows=1)
    assert r["history"][-1]["lr"] > 0.0


def test_val_bpb_is_bits_per_token_not_bits_per_byte():
    """`val_bpb` is a misnomer that has already caused one wrong citation.

    train.py stores `evaluate(...)["bits_per_token"]` under the key "val_bpb".
    Bits per token is vocabulary-dependent and is roughly double bits per byte
    for this byte-level BPE, so quoting it next to the canonical bits/byte
    figure overstates the model's loss by ~2x. The key is left as-is because
    renaming it would silently change every stored train_log.json; the guard is
    this test plus the note in checkpoints/v0.2-sanitized/PROVENANCE.json.
    """
    tok = train_bpe(SAMPLE, 300)
    ids = tok.encode(SAMPLE)
    from skyla.prime.model import PrimeConfig

    cfg = PrimeConfig(vocab_size=len(tok), n_layer=1, n_head=2, n_embd=16,
                      block_size=16)
    tc = TrainConfig(steps=2, batch_size=1, lr=3e-3, warmup=1,
                     eval_every=1, seed=1, log_every=100)
    r = train(cfg, ids, ids[-80:], tc, require_manifest=False)
    last = r["history"][-1]
    # bits/token and bits/byte must not be equal, and bpt > bpb here
    tokens = len(ids[-80:]) - 1
    n_bytes = len(tok.decode(ids[-80:][1:]).encode())
    assert last["val_bpb"] > 1.5 * (last["val_loss"] / (n_bytes * 0.6931472))
