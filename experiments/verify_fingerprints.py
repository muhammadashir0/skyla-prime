"""Check every fingerprint the milestone quotes, from the artifacts themselves.

Nothing here trusts a document. Each value is recomputed from the file it
describes and compared to what the experiment JSON recorded, so a mismatch is a
hard failure rather than a note.

Run:  python experiments/verify_fingerprints.py
Exit: 0 if every check holds, 1 otherwise.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "experiments"))

from skyla.evaluation.canonical import CanonicalManifest  # noqa: E402
from skyla.prime.model import load_params, params_fingerprint  # noqa: E402
from skyla.prime.tokenizer import Tokenizer, train_bpe  # noqa: E402

CKPT = ROOT / "skyla" / "prime" / "artifacts" / "checkpoint"


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ok = True

    def check(label, got, want, note=""):
        nonlocal ok
        same = got == want
        ok = ok and same
        print(f"  {'PASS' if same else 'FAIL'}  {label}")
        if not same:
            print(f"        got  {got}\n        want {want}")
        elif note:
            print(f"        {note}")

    # ---------------------------------------------------------------- corpus
    print("\nCORPUS")
    snap = json.loads((ROOT / "experiments" / "corpus_snapshot.json").read_text())
    check("corpus version", snap["corpus_version"], "v2-65079d9e8791")
    check("document count", snap["n_docs"], 132)
    from freeze_corpus import load as load_corpus
    text, meta = load_corpus()
    check("text sha256", hashlib.sha256(text.encode()).hexdigest(),
          snap["text_sha256"])
    check("byte length", len(text.encode()), snap["n_bytes"])
    check("document count matches metadata", meta["n_docs"], snap["n_docs"])
    print(f"        {snap['n_docs']} docs, {len(text.encode()):,} bytes, "
          f"{len(text):,} chars")

    # ------------------------------------------------------------- tokenizer
    print("\nTOKENIZER")
    tok = train_bpe(text, 512)
    check("merge table size", len(tok), 512)
    check("tokenizer is deterministic across builds",
          train_bpe(text, 512).fingerprint(), tok.fingerprint(),
          f"fingerprint {tok.fingerprint()[:16]}...")


    # ------------------------------------------------------------ checkpoint
    print("\nCHECKPOINT")
    cfg, params, meta = load_params(str(CKPT / "params.json"))
    # The fingerprint depends on the seed, which load_params does not return,
    # so recover it by search over the seeds this project has ever used. If
    # none matches, the file is not the checkpoint it claims to be.
    candidates = (1337, 2024, 7, 0, 1, 42, 1234)
    matches = [s_ for s_ in candidates
               if params_fingerprint(cfg, params, s_) == meta["fingerprint"]]
    check("parameter fingerprint recomputes from the weights", len(matches), 1,
          f"seed {matches[0]}, {meta['fingerprint'][:16]}..." if matches else "")
    check("fingerprint prefix", meta["fingerprint"][:16], "14ee6821204c5162")
    check("config", (cfg.n_layer, cfg.n_head, cfg.n_embd, cfg.vocab_size,
                     cfg.block_size), (3, 4, 48, 512, 64))
    check("trained steps recorded", meta["steps"] > 0, True)

    # ------------------------------------------------------------ evaluation
    print("\nEVALUATION")
    ev = json.loads((ROOT / "experiments" / "canonical_eval.json").read_text())
    check("corpus version matches snapshot", ev["corpus"]["version"],
          snap["corpus_version"])
    for region in ("val_tail_10pct", "test_tail_5pct"):
        r = ev["regions"][region]
        print(f"        {region}: {r['bits_per_byte']:.4f} bpb, "
              f"{r['n_scored_tokens']:,} tok / {r['n_scored_bytes']:,} B")
        check(f"{region} identity present",
              len(r.get("identity_sha256", "")) == 64, True)
        check(f"{region} corpus text hash matches snapshot",
              r["corpus_text_sha256"], snap["text_sha256"])
        check(f"{region} checkpoint fingerprint matches file",
              r["checkpoint_fingerprint"], meta["fingerprint"])
        check(f"{region} checkpoint file sha256 matches disk",
              r["checkpoint_file_sha256"], _sha(CKPT / "params.json"))
    r = ev["regions"]["val_tail_10pct"]
    check("scoring_module_sha256 matches token_scoring.py on disk",
          r["scoring_module_sha256"],
          _sha(ROOT / "skyla" / "evaluation" / "token_scoring.py"))
    m = CanonicalManifest(**{k: v for k, v in r.items()
                             if k not in ("identity_sha256", "schema")})
    check("stored identity_sha256 recomputes from stored fields",
          m.identity_sha256(), r["identity_sha256"],
          "scoring_commit is excluded from the identity by design")
    check("scoring_commit is NOT part of the identity",
          "scoring_commit" in m.identity(), False,
          f"commit {r['scoring_commit'][:7]} is provenance only")
    check("n_params matches the config",
          m.n_params, cfg.vocab_size * cfg.n_embd + cfg.block_size * cfg.n_embd
          + 2 * cfg.n_embd + cfg.n_layer * (12 * cfg.n_embd * cfg.n_embd
                                            + 13 * cfg.n_embd))
    check("v0.1 val bits/byte", round(
        ev["regions"]["val_tail_10pct"]["bits_per_byte"], 4), 3.8242)
    check("v0.1 test bits/byte", round(
        ev["regions"]["test_tail_5pct"]["bits_per_byte"], 4), 3.8716)

    # ------------------------------------------------------- update counting
    print("\nOPTIMIZER UPDATE COUNT")
    trace = json.loads((ROOT / "experiments" / "residual_trace.json").read_text())
    hist = trace["history"]
    nonzero = sum(1 for h in hist if h["lr"] > 0)
    check("every step took a nonzero-lr update", nonzero, len(hist),
          f"{nonzero} of {len(hist)} steps updated")
    for c in trace["checkpoints"]:
        if c["step"] > 0:
            nz = sum(1 for v in c["update_ratios"].values() if v and v == v)
            check(f"step {c['step']}: update ratios measurable", nz > 0, True,
                  f"{nz} of {len(c['update_ratios'])} parameters moved")

    print("\n" + ("ALL FINGERPRINTS VERIFIED" if ok else "VERIFICATION FAILED"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
