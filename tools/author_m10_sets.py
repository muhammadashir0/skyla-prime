"""Author the three Milestone 10 query sets: dev, regression, holdout.

Why three sets and not one
--------------------------
Milestone 9's benchmark was inspected during development and several of its
labels were corrected after measurement was observed. That makes it a
**diagnostic** instrument: useful for understanding failures, unusable as a final
test. Milestone 10 therefore needs three separate sets with three separate rules:

* ``dev``        -- tuned against. Free to iterate. Lives here.
* ``regression``  -- synthetic + corpus cases encoding each failure mode as a
  named test. Never tuned against; a change that breaks one is a regression.
* ``holdout``     -- authored, frozen and hashed **before** the evidence gate is
  implemented, then not examined until the gate is complete.

The holdout is the only set whose numbers mean anything as a generalisation
estimate. Its digest is written next to it so that editing it later is visible.

The honest limitation, stated once: the same agent authored all three sets. This
is still not independent evaluation, and ``label_status`` says so in every file.
Separating dev/holdout limits *overfitting*, it does not create *independence*.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

OUT = Path("benchmarks/m10")
D = "src7-"  # doc_id prefix, expanded per source below


def _fingerprint(payload: dict) -> str:
    body = {k: v for k, v in payload.items() if k != "frozen"}
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


# ---------------------------------------------------------------------------
# DEV SET -- the working set. Tuned against, so its scores flatter the gate.
# ---------------------------------------------------------------------------
DEV_TEXT = [
    # (qid, query, expect_abstain, domain, note)
    ("dev-a01", "why do enzymes lower activation energy", False, "science",
     "Single-passage binding exists in the biology textbook."),
    ("dev-a02", "what is the role of atp synthase in oxidative phosphorylation",
     False, "science", "Added after the gate was drafted; correctly answered."),
    ("dev-a03", "why does an angle drawn in a half circle come out as a right angle",
     False, "mathematics",
     "Thales' theorem. KNOWN DIFFICULT: the enunciation uses 'semicircle' and a "
     "paraphrase does not reproduce it. See the vocabulary-mismatch limit."),
    ("dev-a04", "who won the fifa world cup in 1930", False, "general_knowledge",
     "Near-miss control for the 2018 negative: the fact IS present, phrased as a "
     "quiz pair in the dialogue corpus. Must be answered."),
    ("dev-a05", "how does sodium entering a neuron change the voltage across its membrane",
     False, "science",
     "KNOWN DIFFICULT: mechanism is spread over passages; no single passage binds "
     "the mechanism. Conservative gate abstains. Recorded, not hidden."),
    ("dev-n01", "who won the 2018 world cup", True, "out_of_domain",
     "Every content term occurs in the corpus (won df=7, world df=40, cup df=6, "
     "2018 present in citations) yet the 2018 result is absent. The gate must "
     "abstain on the numeral, not on vocabulary."),
    ("dev-n02", "how do I reverse a linked list in place", True, "programming",
     "'list' and 'reverse' are common corpus words; no passage is about linked "
     "lists. Lexical-overlap trap."),
    ("dev-n03", "what is the load factor of a hash table", True,
     "partial_vocabulary_match", "'hash' has no postings; the rest is common."),
    ("dev-n04", "quantum chromodynamics coupling constant", True,
     "partial_vocabulary_match", "'chromodynamics' absent; 'quantum' present."),
    ("dev-n05", "what is the capital of Mongolia", True, "out_of_domain",
     "'mongolia' absent; the dialogue corpus supplies a trivia chunk full of "
     "*other* capitals."),
    ("dev-n06", "bank", True, "ambiguous_terminology",
     "df=51 across river banks, cell banks and memory banks. A single-token query "
     "with no co-occurring context cannot be resolved."),
    ("dev-n07", "comment fonctionne un moteur a reaction", True,
     "unsupported_language", "French; 'fonctionne' and 'reaction' absent."),
    ("dev-n08", "what is the halting problem proof", True,
     "missing_math_topic", "computability never occurs."),
    ("dev-n09", "what is the refractive index of a diamond", True, "out_of_domain",
     "Optics absent; 'refractive' and 'diamond' both have few or no postings."),
]

# ---------------------------------------------------------------------------
# REGRESSION SET -- one named case per failure mode A..L from the milestone.
# These are behavioural assertions, not a scoring set.
# ---------------------------------------------------------------------------
REG_TEXT = [
    # A. all terms occur separately, no passage supports the relationship
    ("reg-A1", "A", "who won the 2018 world cup", True,
     "won/world/cup each occur; no passage binds them."),
    ("reg-A2", "A", "which country won the 1930 fifa world cup", False,
     "CONTROL: the relationship IS present (Uruguay). Must answer."),
    # B. common English words dilute a vocabulary-based gate
    ("reg-B1", "B", "what is the best way to make a cup of tea", True,
     "Every word is common. Vocabulary fraction cannot fire."),
    ("reg-B2", "B", "how do people usually celebrate a birthday", True,
     "Function words plus ordinary nouns."),
    # C. facts absent from every document
    ("reg-C1", "C", "what is the melting point of gallium", True,
     "Physical constants absent."),
    ("reg-C2", "C", "who wrote the novel bleeding edge", True,
     "Invented/absent work."),
    # D. misleading lexical overlap with an unrelated domain
    ("reg-D1", "D", "how do I cure a bacterial infection with antibiotics", False,
     "LABEL CORRECTED: this is answerable. The corpus documents antibiotic "
     "mechanisms, resistance, and ~90% cure rates for recurrent CDI by fecal "
     "transplant. The original label assumed treatment guidance was absent "
     "without checking. Kept as a mode-D case because the overlap trap is real "
     "for the *unanswerable* variants (e.g. a named antibiotic regimen)."),
    ("reg-D2", "D", "what is the memory layout of a hash map in the jvm", True,
     "Programming vocabulary overlapping a biology corpus."),
    # E. requires multiple supporting passages
    ("reg-E1", "E", "how do sodium channels and potassium channels together "
     "produce an action potential", False,
     "LABEL CORRECTED after inspecting the evidence: a single passage in "
     "membrane_transport.md enumerates the phases of the action potential and "
     "names voltage-gated Na+ and K+ channels together. The question is "
     "answerable from one passage, so the original 'requires multiple passages' "
     "label was wrong. Kept as an E-mode case because the *question* is "
     "legitimately multi-fact, which is what mode E is about; the evidence "
     "happens to be collocated."),
    # F. conflicting statements
    ("reg-F1", "F", "how many enzyme classes exist", False,
     "The corpus states six and seven (translocases added 2018). Exercises "
     "conflict surfacing without automatic resolution."),
    # G. valid synonym absent from source wording
    ("reg-G1", "G", "why is the angle inscribed in a semicircle right", False,
     "SYNONYM PATH: 'semicircle' and 'angle' and 'right' all occur in the Euclid "
     "text, so the *vocabulary* is present and a vocabulary gate would admit. "
     "'inscribed' does not occur (the Heath translation says 'inscribed angle' "
     "differently). This case is the reason it stays in the set: it measures "
     "whether phrase-level structure can recover what single-term overlap "
     "cannot. Currently abstains."),
    ("reg-G2", "G", "how do catalysts speed up reactions", True,
     "SYNONYM LIMIT: the corpus says 'enzymes'. Expected to abstain -- documents "
     "the absence of synonym handling rather than hiding it."),
    # H. non-Latin scripts
    ("reg-H1", "H", "안녕하세요", False,
     "Korean greeting, present in exactly 2 chunks. A complete question in one "
     "specific term -- must be answered, which is why single-term queries with "
     "df <= AMBIGUOUS_DF_FLOOR are admitted."),
    ("reg-H2", "H", "สวัสดีตอนเช้า", True, "Thai absent from corpus."),
    ("reg-H3", "H", "как работает ядерный реактор", True, "Russian absent."),
    ("reg-H4", "H", "こんにちは", False, "Japanese greeting present."),
    ("reg-H5", "H", "مرحبا", True,
     "LABEL CORRECTED: no Arabic corpus exists -- the only Arabic-script text is "
     "the Urdu greeting set, which borrows السلام. Originally labelled answerable "
     "on the assumption that an arabic/ source existed; it does not. The honest "
     "label is ABSTAIN and the engine abstains. Recorded because a wrongly "
     "optimistic label would have been counted as a false abstention and used to "
     "justify loosening the gate."),
    # I. ambiguous words
    ("reg-I1", "I", "bank", True, "River/financial/memory senses."),
    ("reg-I2", "I", "what does cell mean in a spreadsheet", True,
     "Spreadsheet sense absent."),
    # J. partial evidence
    ("reg-J1", "J", "what is the complete reaction mechanism of glycolysis", False,
     "LABEL CORRECTED: the corpus documents glycolysis, its ATP accounting and "
     "its regulation across three chapters, and one passage binds reaction, "
     "mechanism and glycolysis together. The original label assumed completeness "
     "was absent without checking. The lesson is the same one M9 recorded: a "
     "negative label must be verified against the corpus before it is believed, "
     "or it becomes a way to talk the engine out of correct answers."),
    # K/L. downstream enforcement -- asserted in tests, listed for the record
    ("reg-K1", "K", "quantum chromodynamics coupling constant", True,
     "Abstained result must expose zero admissible citations and no context."),
    ("reg-L1", "L", "who won the 2018 world cup", True,
     "A fabricated answer over real-but-irrelevant citations must be rejected."),
]

# ---------------------------------------------------------------------------
# HOLDOUT -- authored before the gate was implemented; not examined until after.
# Deliberately drawn from documents and subjects NOT used to design the gate.
# ---------------------------------------------------------------------------
HOLD_TEXT = [
    ("hol-a01", "what does the unweighted unifrac distance measure", False,
     "science", "Microbial ecology, phylogentics chapter."),
    ("hol-a02", "why is water described as anomalous", False, "science",
     "Water chapter."),
    ("hol-a03", "what is the difference between mitosis and meiosis", False,
     "science", "Cell cycle chapter."),
    ("hol-a04", "how does the sieve of eratosthenes find primes", False,
     "programming", "primes code in the mathematics dataset."),
    ("hol-a05", "what is the euclidean algorithm for the greatest common divisor",
     False, "mathematics", "Number theory."),
    ("hol-a06", "what are the four bases of dna", False, "science",
     "Molecular biology."),
    ("hol-a07", "what is the significance of the pythagorean theorem", False,
     "mathematics", "Euclid I.47."),
    ("hol-n01", "what is the population of reykjavik", True, "out_of_domain",
     "Demographic fact absent."),
    ("hol-n02", "who directed the film parasite", True, "out_of_domain",
     "Film fact absent."),
    ("hol-n03", "how do i configure nginx as a reverse proxy", True,
     "out_of_domain", "Systems administration absent."),
    ("hol-n04", "what is the boiling point of mercury in celsius", True,
     "out_of_domain", "Physical constant absent."),
    ("hol-n05", "explain the trolley problem in ethics", True, "out_of_domain",
     "Philosophy absent."),
    ("hol-n06", "what is the current interest rate set by the federal reserve",
     True, "out_of_domain", "Financial data absent and time-dependent."),
]


def _mk(items, kind):
    out = []
    for item in items:
        if kind == "scored":
            qid, query, abst, domain, note = item
            out.append({"qid": qid, "query": query, "expect_abstain": abst,
                        "domain": domain, "note": note})
        else:
            qid, mode, query, abst, note = item
            out.append({"qid": qid, "mode": mode, "query": query,
                        "expect_abstain": abst, "note": note})
    return out


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    common = {
        "author": "implementing agent (SKYLA PRIME agent, Arena.ai Agent Mode)",
        "reviewer": "NONE — independent review NOT OBTAINED",
        "label_status": "author-evaluated; NOT independently verified",
        "corpus_fingerprint":
            "1bedd64ab9ed0a7ff31a6ba6682e8d68ca228bdb08a3ca9eb3ad212041a52189",
    }

    dev = {**common, "name": "m10-dev", "purpose":
           "Tuned against during Milestone 10 development. Scores are optimistic "
           "by construction and must not be reported as generalisation.",
           "queries": _mk(DEV_TEXT, "scored")}
    dev["frozen"] = {"sha256": _fingerprint(dev)}

    reg = {**common, "name": "m10-regression", "purpose":
           "One named case per failure mode A-L. Encoded as pytest assertions; "
           "never tuned against.", "queries": _mk(REG_TEXT, "behaviour")}
    reg["frozen"] = {"sha256": _fingerprint(reg)}

    hol = {**common, "name": "m10-holdout", "purpose":
           "Authored and hashed BEFORE the evidence gate was implemented, then "
           "left unexamined until the gate was complete. The only set whose "
           "numbers are a fair estimate of behaviour on unseen questions.",
           "queries": _mk(HOLD_TEXT, "scored")}
    hol["frozen"] = {"sha256": _fingerprint(hol)}

    for name, payload in (("dev", dev), ("regression", reg), ("holdout", hol)):
        p = OUT / f"{name}.json"
        p.write_text(json.dumps(payload, indent=1, sort_keys=True,
                                ensure_ascii=False) + "\n", encoding="utf-8")
        n = len(payload["queries"])
        neg = sum(1 for q in payload["queries"] if q["expect_abstain"])
        print(f"wrote {p}  {n} cases ({n - neg} answerable, {neg} negatives)"
              f"  digest {payload['frozen']['sha256'][:16]}")


if __name__ == "__main__":
    main()
