# Feasibility proposal

Requirement 11 asks for design and testing inside 2 CPUs, 3 GB RAM, no GPU and
restricted package access — plus a separate feasibility proposal. This is that
proposal.

It is written to be useful, which means answering the question nobody wants
answered badly: **what can this environment actually produce, and what can it
not?**

---

## 1. The measured constraint

| Resource | Available | Consequence |
|---|---|---|
| CPU | 2 cores | no data-parallel training; every loop is a Python for-loop |
| RAM | 3.9 GB total | model + optimizer + activations must fit in ~2 GB |
| GPU | none | no CUDA, no tensor library |
| Packages | numpy, nltk, datasketch, mmh3, xxhash **all absent** | stdlib only; MinHash and LSH implemented from scratch |
| Network | small allowlist | no dataset downloads |

Verified by import probe. This is not a soft constraint that a smaller batch size
works around — it determines the class of model that can exist here.

---

## 2. What was built instead of a big model

The entire `skyla/data/` subsystem is the answer to the constraint. Governance is
cheap: hashing, set operations, regex and integer arithmetic. The whole pipeline
over 132 documents runs in **21.5 seconds** on one core, and the 40-step training
rehearsal in **16.2 seconds**.

That is the useful observation. The parts of "train a model responsibly" that
this environment *can* do well are the parts that Milestone 4 got wrong —
identity, provenance, licence, leakage, contamination. Those need no GPU.

---

## 3. What the model side can reach

### The recorded evidence

| Model | Params | Steps | val bpb | test bpb | Status |
|---|---|---|---|---|---|
| v0.1 | ~1.1 M | 500 | 3.8242 | 3.8716 | **CONTAMINATED**; trained on 99%+ of scored text |
| v0.2-sanitized | ~1.1 M | 500 | 4.0346 | 4.0722 | clean, disjoint, 0/121 leaked |

The 0.21 bpb gap is the leak, and the trigram analysis makes it a lower bound.
The clean number is ~4.03 bpb on a 1.2 MB corpus.

### What that number means

At ~4.0 bits per byte a model has learned byte-level statistics of a small
technical corpus. English text at this scale typically lands around 2.0–2.5 bpb
for character-level models with more data; 4.0 reflects 1.2 MB of training text
that is mostly code and documentation, plus 500 steps.

**This is not a foundation model.** It is not competitive with one, and it should
not be described as one. The Milestone 4 qualification report already declined
that claim and this milestone does not revive it.

### The scaling arithmetic

Rough figures for a model in this environment, measured on the rehearsal's
throughput (about 2.5 steps/second at 147 k parameters and block 32):

| Target | Params | Tokens needed (Chinchilla ~20×) | Feasible here? |
|---|---|---|---|
| toy | 1 M | 20 M | yes, hours |
| small | 10 M | 200 M | borderline; days, and no corpus |
| useful | 100 M | 2 B | **no** |
| foundation | 1 B+ | 20 B+ | **no** |

The binding constraint is not compute for the first two rows — it is the corpus.
This repository has 1.2 MB. Even at 10 M parameters the correct token count is
200 M, which is roughly 800 MB of text. That requires the acquisition plan to be
executed, and it requires a licence position that this project has for no
external source yet.

---

## 4. The proposal

Three options, with costs and the honest expected value of each.

### Option A — accept the ceiling, invest in governance (recommended)

Do not attempt a larger model. Continue building the data subsystem, acquire
`cand-docs-python` when authorised, and measure data quality effects on a fixed
toy model.

- **Cost:** ~1 engineer-week per milestone at this scope.
- **Produces:** a corpus that is attributable, licensed, deduplicated,
  leak-free and reproducibly versioned; a model that is honest about being small.
- **Does not produce:** a competitive model. It never would have.
- **Why recommended:** every defect Milestone 4 found was a data defect. Fixing
  data defects is what this environment is good at, and the fixes are permanent
  regardless of what hardware arrives later.

### Option B — acquire a modest external corpus and train a small model

Execute the acquisition plan for two or three permissive sources (~30–60 MB),
then train a 5–20 M parameter model for 1–3 days of CPU.

- **Cost:** acquisition review, plus 1–3 days of CPU that blocks other work.
- **Produces:** a model at ~2.5–3.5 bpb on held-out text; a genuine held-out
  benchmark that means something.
- **Risk:** a 20 M model on 60 MB is still under-trained by the usual standard,
  and the result would be a better toy, not a product.
- **Requires:** authorisation for the acquisition, and a decision that 1–3 days
  of compute is worth a better toy.

### Option C — provision hardware

Out of scope. Explicitly excluded by the milestone: no cloud, no expensive
training.

---

## 5. What the data foundation buys regardless of which option

These hold in every case and do not depend on model size:

1. **A dataset version that cannot silently change.** Content-addressed,
   write-once, verified on load. This alone would have prevented the Milestone 4
   evaluation defect.
2. **A split that is provably leak-free.** Source-group disjoint, audited,
   reported honestly when the corpus is too small to be disjoint.
3. **A gate that refuses.** Six checks, all reported, none defaulting to pass.
4. **A benchmark result that carries its provenance.** Certified, uncertified or
   refused — never a bare number.
5. **A checkpoint that cannot be mistaken for a deployable one.** By hash.
6. **A plan for what to acquire, audited against licences.**

None of these get cheaper by waiting, and all of them get harder to retrofit
after more models exist.

---

## 6. Recommendation

**Option A now, Option B on authorisation.**

The reasoning is not that bigger is infeasible in principle. It is that the
binding constraint here is the corpus, not the compute, and the corpus is
constrained by licence determinations that require human review. A 20 M parameter
model trained on 1.2 MB would be overfit noise with a better parameter count.
The same 20 M model trained on 60 MB of attributable text would be a defensible
small model — and getting to 60 MB is an acquisition and legal exercise, not a
compute exercise.

Until that happens, the honest description of SKYLA Prime is: **a small
byte-level language model with an unusually well-governed data pipeline.** The
pipeline is the asset. The model is a demonstration that the pipeline works.
