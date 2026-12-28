# M18 Reasoning and Agent Roadmap

**Status of every item in this document: not started.** The model scores **0.00** on
the reasoning axis and cannot follow an instruction. This document specifies how the
capability would be built and — more importantly — how it would be *measured*, so that
the measurement cannot be faked later.

---

## 1. The rule this document exists to obey

> Do not treat long chain-of-thought output as evidence of reasoning quality.
> Evaluate actual correctness.

This is the single most important constraint on reasoning work, because it is the
easiest one to violate convincingly. A model that emits 2,000 tokens of plausible
derivation and arrives at a wrong answer has produced *worse* evidence of reasoning
than a model that emits one line and a right answer. Any evaluation that counts
reasoning tokens, grades by "looks coherent", or lets the model judge itself is
measuring fluency, not reasoning.

Concretely, the following are **not** acceptable as evidence of reasoning:

| Not evidence | Why |
|---|---|
| Long CoT output | length is a style property |
| Self-reported confidence | uncalibrated by construction |
| Model-graded reasoning quality | SKYLA must not be sole judge of SKYLA |
| "The answer is in the trace" | needs an independent checker to extract *and* verify it |
| Improved loss on reasoning-formatted text | measures format imitation |

---

## 2. What actual correctness requires

### 2.1 Verifiable domains, in order of tractability

| Domain | Oracle | Why it is a good first target |
|---|---|---|
| Arithmetic | exact evaluation | unambiguous, no judge needed, unlimited problem generation |
| Unit-tested code | run the tests | binary pass/fail, cannot be argued with |
| Logic / entailment | formal checker or curated gold set | decidable in restricted fragments |
| Data transformation | compare output to expected | deterministic |
| Retrieval-and-cite | verify the citation resolves and supports the claim | the check is independent of the model |

### 2.2 Measurement protocol

| Requirement | Specification |
|---|---|
| Gold answers | fixed, immutable, versioned; never in any training set |
| Split | source-group level; a problem's variants stay in one partition |
| Scoring | exact match / test pass rate, **not** similarity |
| Trials | ≥3 independent samples per problem, temperature recorded |
| Uncertainty | 95% interval; single-seed point estimates are not reported as results |
| Prompt protocol | fixed template, published verbatim |
| Contamination | the eval set is checked against the training corpus by fingerprint **and** by n-gram overlap |
| Failure display | wrong answers are shown verbatim in the report |

### 2.3 The floor that must be cleared before any reasoning claim

| Test | Passing looks like |
|---|---|
| 2-digit addition, 200 problems | >90% exact |
| 3-digit addition, 200 problems | >80% exact |
| Single-step logic, 100 problems | >80% exact |
| Coding: implement a function against 5 tests | >50% pass |
| **Fall below the floor** | reported as "cannot reason", no partial credit language |

The model currently scores 0.00 on all five. There is no honest way to describe that as
"early-stage reasoning".

---

## 3. How the capability would be built

In order, with entry conditions. Each stage is skipped entirely if its condition is
unmet.

### R1 — Capability floor
**Entry:** base model beats a token bigram in distribution and produces coherent text.
**Currently: passes the first, fails the second.**

### R2 — Instruction following (SFT)
**Entry:** R1 plus a licensed instruction dataset.
Small, high-quality, human-written. Measure exact-match on held-out instructions, not
perplexity.

### R3 — Process supervision
**Entry:** R2 with >50% instruction accuracy.
Supervise intermediate steps against a verifier, not against a model-written rationale.
Every step that can be checked mechanically is checked mechanically.

### R4 — Verifier-guided search
**Entry:** R3 plus a verifier whose accuracy is independently measured.
Sample multiple attempts, keep those the verifier accepts. Report the verifier's own
error rate alongside the result — a weak verifier inflates apparent capability.

### R5 — Preference optimisation on reasoning
**Entry:** R4 plus adequate preference data (§`M18_TRAINING_AND_POST_TRAINING.md` C).
Only on *verified-correct vs verified-incorrect* pairs. Preference between two wrong
answers carries no signal about reasoning.

---

## 4. Agents

### 4.1 The verification rule

> Agents must verify completed actions rather than simply claim success.

This is enforced structurally, not by prompting. A tool call returns a structured
result; the agent's claim is compared against that result; a mismatch is a **failure**,
not a retry prompt.

```
agent claims:  "wrote report.md"
verification:  tool return -> {ok: true, path: "report.md", bytes: 4213, sha256: ...}
               assert file exists && sha256 matches
               if not -> FAIL, report the discrepancy, do not retry silently
```

Every action class gets a verification predicate:

| Action | Verification |
|---|---|
| File write | file exists, size matches, hash matches |
| File edit | diff applied, resulting hash matches expectation |
| Command execution | exit code **and** expected side effect both observed |
| Web fetch | HTTP status, content hash, and that the content contains the claimed fact |
| Test run | the test runner's own summary, parsed — not a claim that tests pass |
| Message sent | the transport's acknowledgement, with an id |
| Data written to store | read-back comparison |

### 4.2 Architecture

| Component | Requirement | Rationale |
|---|---|---|
| Tool interface | JSON-schema typed, declared side effects, declared reversibility | untyped tools cannot be verified |
| Planner | emits an explicit, inspectable plan before acting | opaque plans cannot be audited |
| Executor | one step at a time, verification after each | batching hides which step failed |
| Memory | per-user isolation; withdrawal supported; never auto-promoted to training data | M17 privacy rules bind here unchanged |
| Recovery | on failure: halt, report, offer a plan revision. **No silent retry.** | silent retry is how an agent appears to succeed |
| Permission model | explicit allowlist; irreversible actions require human approval | |
| Audit log | every action, verification result, and decision, append-only | |

### 4.3 Permission boundaries

| Class | Example | Approval |
|---|---|---|
| Read-only | fetch a public page | none |
| Reversible write | create a scratch file | none, but logged |
| Reversible-with-effort | modify user data with backup | logged + summarised |
| **Irreversible** | delete, send, pay, publish, change permissions | **human approval required** |
| **Prohibited** | credential access, security-policy change, firewall change | never, by anyone |

The prohibited row is inherited verbatim from the M14 guardrails and is not negotiable
by an agent or by a prompt.

### 4.4 Why agents come last

An agent is a model plus tools plus a control loop. If the model cannot follow an
instruction, the control loop amplifies errors: it will confidently do the wrong thing
in a well-formatted way. Building agents before R2 would produce a system that looks
like it works and does not — exactly the "placeholder that appears successful" the
brief forbids.

---

## 5. Multimodal

**Status: none implemented. No image, audio or video data in the corpus.**

The honest position: SKYLA has no multimodal capability and no multimodal data. What
exists is a specification of what would be required, so that no future claim outruns
the implementation.

| Modality | Encoder approach | Data needed | Prerequisite |
|---|---|---|---|
| Image | ViT-style patch encoder, trained from scratch | ≥10⁵ image-text pairs, licence per image | R2 (a text model that follows instructions) |
| Audio | spectrogram patch encoder or discrete units | ≥10³ hours CC-licensed speech | R2 |
| Video | frame sampling + temporal attention | ≥10⁴ clips | image path working first |

**Prohibited:** using a pretrained vision encoder from a third party as the default
foundation. A from-scratch encoder on 10⁵ pairs will be weak; that weakness must be
reported, not hidden behind a borrowed encoder.

Order of work: text capability → image → audio → video. Video before audio would be
indefensible given the data volumes.

---

## 6. Status summary

| Capability | Measured | Claim |
|---|---|---|
| Reasoning | **0.00** | none |
| Instruction following | not measured (SFT not started) | none |
| Tool use | not implemented | none |
| Agent loop | not implemented | none |
| Multimodal | not implemented | none |
| Preference optimisation | blocked on data | none |
| Verification harness for agents | specified, not built | none |

Every row says the same thing: specified, not built. That is the accurate state, and
this document exists so that the specification is available the moment the model can
support it — and so that nobody can mistake the specification for the capability.
