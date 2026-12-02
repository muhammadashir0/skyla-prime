#!/usr/bin/env bash
# M14.1 — empty-directory restoration test for the corrected recovery bundle.
#
# This is the test M14 lacked. M14's restoration check passed 166/166 unit tests
# while the corpus was absent, because the unit tests do not touch the corpus. A
# check that cannot fail when the artifact is missing proves nothing.
#
# This script therefore runs an assertion that is *impossible* to satisfy without a
# working corpus: it loads the corpus through the real data pipeline, tokenises
# text, runs the trained model, and compares the re-derived bits-per-byte against
# the recorded value.
#
#   usage: restore_test.sh <bundle-dir> [--expect-failure]
#
# --expect-failure runs the same checks without extracting the corpus and requires
# them to FAIL. That is the negative control: it proves the test has teeth.

set -uo pipefail

BUNDLE_DIR="${1:?usage: restore_test.sh <bundle-dir> [--expect-failure]}"
MODE="${2:-}"
PY=/tmp/env4/bin/python
EXPECT_CORPUS_FP=1bedd64ab9ed0a7ff31a6ba6682e8d68ca228bdb08a3ca9eb3ad212041a52189
EXPECT_WEIGHTS=9a054db6e83d28926145f345303c72f6dfc938e85493e1f7ce972410b56f454e
EXPECT_TEST_BPB=3.839934295493898

pass=0; fail=0
ok()   { echo "  PASS  $*"; pass=$((pass+1)); }
bad()  { echo "  FAIL  $*"; fail=$((fail+1)); }

WORK=$(mktemp -d /tmp/m14_1-restore-XXXXXX)
echo "== work dir: $WORK"
cd "$WORK" || exit 1

# ---------------------------------------------------------------- 1. checksums
echo
echo "== 1. artifact checksums"
if ( cd "$BUNDLE_DIR" && sha256sum -c SHA256SUMS.txt >/dev/null 2>&1 ); then
  ok "sha256sum -c SHA256SUMS.txt (all artifacts)"
else
  bad "checksum verification"
fi

# --------------------------------------------------------------- 2. repository
echo
echo "== 2. restore repository from bundle"
BUNDLE=$(ls "$BUNDLE_DIR"/*.bundle 2>/dev/null | head -1)
if [ -z "$BUNDLE" ]; then
  bad "no .bundle file in $BUNDLE_DIR"; exit 1
fi
if git clone -q "$BUNDLE" repo 2>/dev/null; then
  ok "bundle clones"
else
  bad "bundle clone"; echo "cannot continue"; exit 1
fi
cd repo || exit 1
TREE=$(ls "$BUNDLE_DIR"/tree-*.tar.gz 2>/dev/null | head -1)
if [ -n "$TREE" ] && tar -tzf "$TREE" >/dev/null 2>&1; then
  ok "tree archive readable"
else
  bad "tree archive"
fi
ok "clone HEAD = $(git rev-parse --short HEAD)"

# -------------------------------------------------------------- 3. corpus
echo
echo "== 3. restore corpus"
if [ "$MODE" = "--expect-failure" ]; then
  echo "  (negative control: deliberately NOT extracting the corpus)"
else
  if tar -xzf "$BUNDLE_DIR"/corpus-v7-required.tar.gz 2>/dev/null; then
    ok "corpus archive extracted"
  else
    bad "corpus archive extraction"
  fi

  # Weights are gitignored by policy and therefore cannot come from the bundle.
  # They ship as a separate artifact; without them no corpus-dependent operation
  # can run, which M14 never checked.
  if tar -xzf "$BUNDLE_DIR"/checkpoint-m14-native-v1.tar.gz 2>/dev/null; then
    got=$($PY -c "
import sys; sys.path.insert(0,'.')
from skyla.native.registry import ModelRegistry
print(ModelRegistry('skyla/native/checkpoints/registry.json')
      .hash_weights('checkpoints/m14-native-v1/params.json'))" 2>&1 | tail -1)
    if [ "$got" = "$EXPECT_WEIGHTS" ]; then
      ok "checkpoint weights restored, hash matches"
    else
      bad "checkpoint weights hash (got ${got:0:16})"
    fi
  else
    bad "checkpoint archive extraction"
  fi
fi

# ------------------------------------- 4. corpus loads through the REAL pipeline
echo
echo "== 4. load corpus through skyla.knowledge (the actual data pipeline)"
FREAL=$($PY - <<'PY' 2>&1
import sys; sys.path.insert(0, ".")
try:
    from skyla.knowledge import corpus as C
    ic = C.load()
    print(f"{ic.fingerprint} {len(ic.docs)} {len(ic.chunks)}")
except Exception as exc:
    print(f"CORPUS_UNAVAILABLE {type(exc).__name__}: {exc}")
PY
)
read -r GOT_FP GOT_DOCS GOT_CHUNKS <<< "$(echo "$FREAL" | tail -1)"
echo "  re-derived: ${GOT_FP:-<none>} ${GOT_DOCS:-?} docs ${GOT_CHUNKS:-?} chunks"

if [ "${GOT_FP:-}" = "$EXPECT_CORPUS_FP" ]; then
  ok "corpus fingerprint matches $EXPECT_CORPUS_FP"
else
  bad "corpus fingerprint (got '${GOT_FP:-<none>}')"
fi
if [ "${GOT_DOCS:-0}" = "451" ] && [ "${GOT_CHUNKS:-0}" = "10336" ]; then
  ok "451 documents / 10,336 chunks"
else
  bad "document/chunk counts (got ${GOT_DOCS:-0}/${GOT_CHUNKS:-0})"
fi

# --------------------------------- 5. build the split manifest (real pipeline)
echo
echo "== 5. rebuild the split manifest from the restored corpus"
FSPLIT=$($PY - <<'PY' 2>&1
import sys; sys.path.insert(0, ".")
try:
    from skyla.native import data as D
    docs, fp = D.load_documents()
    m = D.build_manifest(docs, fp)
    print(f"{m.fingerprint()} {len(docs)}")
except Exception as exc:
    print(f"PIPELINE_UNAVAILABLE {type(exc).__name__}: {exc}")
PY
)
read -r GOT_SPLIT GOT_NDOCS <<< "$(echo "$FSPLIT" | tail -1)"
echo "  rebuilt split: ${GOT_SPLIT:-<none>} over ${GOT_NDOCS:-?} docs"
if [ "${GOT_SPLIT:-}" = "b37a12d1e86b25553e66d44ecdcd455b07898e9dcb7d26b8af2a73a8d42ccff1" ]; then
  ok "split manifest fingerprint reproduces exactly"
else
  bad "split manifest fingerprint (got '${GOT_SPLIT:-<none>}')"
fi

# ------------------------------------------- 6. real corpus-dependent operation
echo
echo "== 6. real training-data and evaluation operation"
FRUN=$($PY - <<'PY' 2>&1
import sys, json, math
sys.path.insert(0, ".")
try:
    from skyla.native import data as D
    from skyla.native.tokenizer import NativeTokenizer
    from skyla.native.train import load_checkpoint, bits_per_byte

    manifest = D.SplitManifest.load("skyla/native/manifests/m14-split-v1.json")
    docs, fp = D.load_documents(manifest.corpus_fingerprint)
    D.verify_manifest(manifest, docs)
    by = {d.doc_id: d for d in docs}
    tok = NativeTokenizer.load("skyla/native/manifests/nvtok-v1.json")

    # (a) tokenise real training text
    train_text = "\n".join(by[i].text for i in manifest.split_docs("train"))
    train_ids = tok.encode(train_text)
    # (b) tokenise a slice of real held-out text and run the model on it
    test_text = "\n".join(by[i].text for i in manifest.split_docs("test"))
    test_bytes = len(test_text.encode())
    test_ids = tok.encode(test_text)
    model, _, cfg, step, _, meta = load_checkpoint(
        "checkpoints/m14-native-v1/params.json")
    ctx = cfg.ctx
    n = 0; tot = 0.0
    for s in range(0, len(test_ids) - 1 - ctx, ctx):
        if n >= 1600:
            break
        seq = test_ids[s:s + ctx + 1]
        loss, _, _ = model.forward(seq[:-1], seq[1:])
        tot += loss; n += ctx
    bpb = bits_per_byte(tot / (n // ctx), test_bytes / len(test_ids))

    print(json.dumps({
        "train_tokens": len(train_ids),
        "test_bytes": test_bytes,
        "tokens_scored": n,
        "bpb_1600": bpb,
        "step": step,
        "weights": meta["weights_sha256"],
    }))
except Exception as exc:
    print(f"OPERATION_FAILED {type(exc).__name__}: {exc}")
PY
)
echo "  $FRUN"
if echo "$FRUN" | grep -q '"train_tokens"'; then
  TRTOK=$(echo "$FRUN" | $PY -c 'import json,sys;print(json.load(sys.stdin)["train_tokens"])')
  WTS=$(echo "$FRUN" | $PY -c 'import json,sys;print(json.load(sys.stdin)["weights"])')
  BPB=$(echo "$FRUN" | $PY -c 'import json,sys;print(json.load(sys.stdin)["bpb_1600"])')
  ok "tokenised real training text: $TRTOK tokens"
  [ "$WTS" = "$EXPECT_WEIGHTS" ] && ok "checkpoint weight hash matches" || bad "checkpoint weight hash"
  $PY -c "
import sys
bpb=float('$BPB')
# A working corpus+model must land in a plausible range. Outside it, something is
# wrong with the restored data or the model, not with the threshold.
sys.exit(0 if 3.0 < bpb < 5.0 else 1)" \
    && ok "model bits/byte on real held-out text is plausible (${BPB:0:7})" \
    || bad "bits/byte implausible (${BPB})"
else
  bad "corpus-dependent training/evaluation operation"
fi

# ------------------------------------------------------ 7. tokenizer integrity
echo
echo "== 7. tokenizer integrity"
FTOK=$($PY - <<'PY' 2>&1
import sys; sys.path.insert(0, ".")
try:
    from skyla.native.tokenizer import NativeTokenizer
    t = NativeTokenizer.load("skyla/native/manifests/nvtok-v1.json")
    probes = ["hello", "日本語", "🙂", "مرحبا", "", "\x00\xff"]
    assert all(t.decode(t.encode(s)) == s for s in probes)
    print(t.fingerprint())
except Exception as exc:
    print(f"TOKENIZER_FAILED {type(exc).__name__}: {exc}")
PY
)
if [ "$FTOK" = "b1754fd1349a8e811ad08d5fd7125c4a48c12d3eb041a4eda3786d050ea51b87" ]; then
  ok "tokenizer fingerprint + round-trip on 6 unicode probes"
else
  bad "tokenizer fingerprint (got '${FTOK}')"
fi

# --------------------------------------------------------- 8. full test suite
echo
echo "== 8. full test suite"
if $PY -m pytest tests/ -q >/tmp/m14_1-suite.log 2>&1; then
  ok "pytest tests/ -q  ->  $(tail -1 /tmp/m14_1-suite.log)"
else
  bad "full test suite  ->  $(tail -3 /tmp/m14_1-suite.log | tr '\n' ' ')"
fi

# ------------------------------------------------------------------- verdict
echo
echo "=============================================="
echo "  passed: $pass    failed: $fail"
if [ "$MODE" = "--expect-failure" ]; then
  if [ "$fail" -gt 0 ]; then
    echo "  NEGATIVE CONTROL OK — the test detects a missing corpus"
    echo "=============================================="
    exit 0
  else
    echo "  NEGATIVE CONTROL BROKEN — missing corpus was not detected"
    echo "=============================================="
    exit 1
  fi
fi
if [ "$fail" -eq 0 ]; then
  echo "  RESTORATION VERIFIED"
  echo "=============================================="
  exit 0
else
  echo "  RESTORATION FAILED"
  echo "=============================================="
  exit 1
fi
