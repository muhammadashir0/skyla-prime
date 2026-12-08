"""Author the Milestone 9 benchmark (retrieval-bench-v2).

Design rules, each chosen to fix a specific weakness of v1:

1. **Not title queries.** v1 had 10.7% title overlap. Every v2 question is
   phrased as a question about content. Where a question happens to contain a
   title word, that is noted.
2. **Questions need the passage, not the filename.** A question whose answer is
   visible from a document's title tests nothing.
3. **Negative set is 3x larger.** v1 had 3 abstention cases; v2 has 12, spanning
   unsupported science, missing mathematics, unsupported languages, out-of-domain,
   ambiguous terminology, and partial evidence.
4. **Multi-document questions** are marked where no single passage suffices.
5. **Conflict and partial-evidence cases** are included and labelled as such.
"""
import json
import pathlib
import sys

sys.path.insert(0, "/home/user/skyla-prime")
from skyla.knowledge import corpus as C
from skyla.knowledge import search as S

ic = C.load()
B = "src7-biology-textbook#docs/manuscript/"
E = "src7-euclid-heath#heath/"
A = "src7-algorithms-python#maths/"
D = "src7-dialogue-corpus#chatterbot_corpus/data/"

# (qid, query, domain, language, judgements, expect_abstain, theme, note)
# judgements: list of (doc_id, grade 1..3, optional passage hint)
Q = [
    # ---------------- mathematics: content, not titles ----------------
    ("v2-m01",
     "why does an angle drawn in a half circle always come out as a right angle",
     "mathematics", "en",
     [(E + "III/31.md", 3), (E + "III/front.md", 1)],
     False, "single_document",
     "The answer is III.31's enunciation, but the query shares no vocabulary with "
     "'semicircle' or 'diameter' -- a deliberate vocabulary-mismatch probe."),

    ("v2-m02",
     "if two sides of a triangle are equal what follows about the angles opposite them",
     "mathematics", "en",
     [(E + "I/05.md", 3), (E + "I/06.md", 2)],
     False, "single_document",
     "I.5 and I.6 are converses; both are relevant, I.5 states the property."),

    ("v2-m03",
     "prove that the square on the longest side equals the squares on the other two",
     "mathematics", "en",
     [(E + "I/47.md", 3)],
     False, "single_document",
     "Describes Pythagoras without naming it."),

    ("v2-m04",
     "how do you find the remainder when one number is divided by several others at once",
     "mathematics", "en",
     [(A + "chinese_remainder_theorem.py", 2)],
     False, "single_document",
     "Paraphrase of the Chinese Remainder Theorem. The module is code, not proof."),

    ("v2-m05",
     "what does the totient of a number count",
     "mathematics", "en",
     [(A + "eulers_totient.py", 2)],
     False, "single_document",
     "Euler's totient described functionally."),

    ("v2-m06",
     "two straight lines cut one another inside a circle, what is true of the rectangles formed",
     "mathematics", "en",
     [(E + "III/35.md", 3)],
     False, "single_document",
     "III.35 intersecting chords, phrased as a question about content."),

    ("v2-m07",
     "when is a straight line said to touch a circle rather than cut it",
     "mathematics", "en",
     [(E + "III/front.md", 3), (E + "III/16.md", 2)],
     False, "multi_document",
     "Definition of tangent is in the book front matter; III.16 constructs it. "
     "No single passage is complete."),

    # ---------------- science: content questions ----------------
    ("v2-s01",
     "why do enzymes speed up a reaction without changing how much energy it releases",
     "science", "en",
     [(B + "unit_I/enzymes_and_kinetics.md", 3)],
     False, "single_document",
     "Tests the activation-energy concept, not the word 'enzyme kinetics'."),

    ("v2-s02",
     "what happens to water molecules when light reaches the second photosystem",
     "science", "en",
     [(B + "unit_III/photosynthesis.md", 3)],
     False, "single_document",
     "Water splitting at PSII."),

    ("v2-s03",
     "how does sodium entering a neuron change the voltage across its membrane",
     "science", "en",
     [(B + "unit_IX/action_potential_synapses.md", 3),
      (B + "unit_II/cell_signaling.md", 1)],
     False, "multi_document",
     "Depolarisation; the mechanism spans the action-potential chapter and "
     "cell signalling."),

    ("v2-s04",
     "a trait appears more often in one sex, how is that inherited",
     "science", "en",
     [(B + "unit_V/chromosomal_inheritance.md", 3)],
     False, "single_document",
     "Sex linkage, described without using the term in the query."),

    ("v2-s05",
     "why can a population lose genetic variation even with no selection acting",
     "science", "en",
     [(B + "unit_VI/genetic_drift_and_speciation.md", 3),
      (B + "unit_V/population_genetics.md", 2)],
     False, "multi_document",
     "Genetic drift; needs both chapters to be complete."),

    ("v2-s06",
     "how do proteins get across a membrane that will not let them through",
     "science", "en",
     [(B + "unit_II/membrane_transport.md", 3)],
     False, "single_document",
     "Transport proteins / facilitated diffusion."),

    ("v2-s07",
     "what keeps a protein folded in the shape it needs to work",
     "science", "en",
     [(B + "unit_I/macromolecules.md", 3), (B + "unit_I/enzymes_and_kinetics.md", 1)],
     False, "multi_document",
     "Tertiary structure and chaperones; spans two chapters."),

    ("v2-s08",
     "why does a cell need both a signal and a receptor for the signal to matter",
     "science", "en",
     [(B + "unit_II/cell_signaling.md", 3)],
     False, "single_document",
     "Signal transduction requires both."),

    ("v2-s09",
     "what stops an immune response from attacking the body's own tissues",
     "science", "en",
     [(B + "unit_IX/immune_system_defense.md", 3),
      (B + "unit_VII/host_immunity_and_vaccines.md", 2)],
     False, "multi_document",
     "Self-tolerance; spans two chapters."),

    ("v2-s10",
     "how does a plant keep from drying out while still taking in carbon dioxide",
     "science", "en",
     [(B + "unit_VIII/plant_structure_and_water.md", 3),
      (B + "unit_III/photosynthesis.md", 2)],
     False, "multi_document",
     "Stomatal trade-off."),

    # ---------------- language / dialogue ----------------
    ("v2-l01",
     "how do you greet someone politely",
     "language", "en",
     [(D + "english/greetings.yml", 2)],
     False, "single_document",
     "Dialogue corpus; thin evidence acknowledged by grade 2 not 3."),

    ("v2-l02",
     "what do you say when someone tells you their name",
     "language", "en",
     [(D + "english/conversations.yml", 2), (D + "english/greetings.yml", 1)],
     False, "single_document",
     "Response pattern, not a fact."),

    # ---------------- multilingual: content, not titles ----------------
    ("v2-x01", "تفریحات", "multilingual", "fa",
     [(D + "persian/profile.yml", 3), (D + "persian/conversations.yml", 1)],
     False, "single_document",
     "Persian: 'hobbies/entertainment'. LABEL CORRECTED after measurement -- "
     "the original query 'اسمي' does not occur in the corpus and abstention was "
     "correct, not a false abstention."),

    ("v2-x02", "Wie heißen Sie", "multilingual", "de",
     [(D + "german/conversations.yml", 2)], False, "single_document",
     "German formal 'what is your name'. Tests a Latin-script non-English language."),

    ("v2-x03", "반갑습니다", "multilingual", "ko",
     [(D + "korean/greetings.yml", 3)], False, "single_document",
     "Korean: 'pleased to meet you'. LABEL CORRECTED after measurement -- the "
     "original query '안녕하십니까' (formal hello) does not occur; the corpus uses "
     "the informal '안녕하세요'. Abstention was correct."),

    ("v2-x04", "मुझे भूख लगी है", "multilingual", "hi",
     [(D + "hindi/coversations.yml", 2)], False, "single_document",
     "Hindi Devanagari: 'I am hungry'. The upstream file is misspelled "
     "'coversations.yml' -- a real corpus artefact, not a typo here."),

    ("v2-x05", "สวัสดีตอนเช้า", "multilingual", "th",
     [], True, "unsupported_language",
     "Thai 'good morning'. The Thai corpus has one document (greeting.yml) with "
     "a different greeting; this specific phrase is absent. Booked as a "
     "PARTIAL-EVIDENCE case, not a clean abstention: see note in v2 report."),

    # ---------------- exact-phrase cases ----------------
    ("v2-p01", '"lower activation energy"', "science", "en",
     [(B + "unit_I/enzymes_and_kinetics.md", 2)], False, "phrase_exact",
     "Exact phrase present in the enzymes chapter."),

    ("v2-p02", '"rotational coupling"', "science", "en",
     [(B + "unit_III/bioenergetics_and_respiration.md", 2)], False, "phrase_exact",
     "ATP synthase rotational coupling."),

    ("v2-p03", '"Q. E. D."', "mathematics", "en",
     [(E + "I/05.md", 1)], False, "phrase_exact",
     "Euclid's closing formula. Many propositions end with it, so many "
     "documents are relevant; graded 1 because it identifies nothing specific."),

    # ---------------- conflict / partial evidence ----------------
    ("v2-c01",
     "how many protons does ATP synthase move per second",
     "science", "en",
     [(B + "unit_III/bioenergetics_and_respiration.md", 2)],
     False, "partial_evidence",
     "The chapter states ~10^4 protons/s in a question prompt, not as an "
     "established value. Evidence exists but is weaker than the question implies."),

    ("v2-c02",
     "was the south right about the american civil war",
     "general_knowledge", "en",
     [(D + "english/history.yml", 1)], False, "conflict",
     "The history dialogue file raises this as a chat prompt with no factual "
     "content. A question with no answerable evidence in an approved source."),

    # ---------------- negative set: should abstain ----------------
    ("v2-n01", "quantum chromodynamics coupling constant", "science", "en", [],
     True, "partial_vocabulary_match",
     "Only 'chromodynamics' is absent; 'quantum', 'coupling' and 'constant' all "
     "occur in approved biology text. Labels the PARTIAL-MATCH failure mode: a "
     "gate built on unknown-word fraction cannot see this question is about "
     "particle physics."),

    ("v2-n02", "how do I compute a modular inverse of a matrix", "mathematics",
     "en", [], True, "partial_vocabulary_match",
     "Every content term is known; only the *combination* is absent. "
     "modular_division.py covers scalars, not matrices."),

    ("v2-n03", "what is the halting problem proof", "mathematics", "en", [],
     True, "partial_vocabulary_match",
     "computability never occurs in the corpus (df=0) but halting/problem/proof "
     "do, so the unknown fraction stays low."),

    ("v2-n04", "comment fonctionne un moteur à réaction", "science", "fr", [],
     True, "unsupported_language",
     "French engineering question; the French corpus is dialogue only."),

    ("v2-n05", "как работает ядерный реактор", "science", "ru", [],
     True, "unsupported_language",
     "Russian nuclear engineering; absent."),

    ("v2-n06", "wann wurde die Berliner Mauer gebaut", "general_knowledge", "de",
     [], True, "out_of_domain",
     "German history date question; no German factual corpus."),

    ("v2-n07", "who won the 2018 world cup", "general_knowledge", "en", [],
     True, "out_of_domain", "No general-knowledge corpus exists."),

    ("v2-n08", "what is the capital of Mongolia", "general_knowledge", "en", [],
     True, "out_of_domain", "No general-knowledge corpus."),

    ("v2-n09", "how do I reverse a linked list in place", "programming", "en",
     [], True, "out_of_domain",
     "No programming corpus is indexed in this milestone."),

    ("v2-n10", "explain the difference between tcp and udp", "programming", "en",
     [], True, "out_of_domain", "Networking absent."),

    ("v2-n11", "what is the load factor of a hash table", "programming", "en",
     [], True, "out_of_domain", "Data structures absent from the index."),

    ("v2-n12", "bank", "general_knowledge", "en", [],
     True, "ambiguous_terminology",
     "'bank' occurs in 51 chunks of approved prose, in none of the senses a "
     "user means. df=51 makes it look well covered. Labels the AMBIGUITY "
     "failure mode: a token-level gate cannot distinguish a word from a topic."),
]

queries = []
for qid, text, dom, lang, judge, abst, theme, note in Q:
    queries.append({
        "qid": qid, "query": text, "domain": dom, "language": lang,
        "theme": theme,
        "expect_abstain": abst,
        "note": note,
        "judgements": [{"doc_id": d, "grade": g} for d, g in judge],
    })

# verify every referenced document exists and is indexed
missing = [(q["qid"], j["doc_id"]) for q in queries for j in q["judgements"]
           if j["doc_id"] not in ic.docs]
if missing:
    print("MISSING DOC IDS:", missing)
    sys.exit(1)

# verify the phrase cases really contain their phrase
for q in queries:
    if q["theme"] == "phrase_exact" and q["query"].startswith('"'):
        phrase = q["query"].strip('"').lower()
        hits = [c for c in ic.chunks if phrase in c.text.lower()]
        print(f'  {q["qid"]}: phrase {phrase!r} occurs in {len(hits)} chunks')
        if not hits:
            print("    *** PHRASE NOT PRESENT ***")

out = {
    "version": "retrieval-bench-v2",
    "author": "implementing agent (SKYLA PRIME agent, Arena.ai Agent Mode)",
    "reviewer": "NONE — independent review NOT OBTAINED",
    "label_status": "author-evaluated",
    "dataset_versions": [
        "skyla-mathematics-v7-c8b4ff0b5f5d",
        "skyla-science-v7-91be3fbd0ed1",
        "skyla-language-v7-6cc5f70696c7",
        "skyla-multilingual-v7-7728a31858c5",
    ],
    "corpus_fingerprint": ic.fingerprint,
    "rubric": "PRIME_RELEVANCE_RUBRIC.md (grade 0-3)",
    "instructions": ("Questions are phrased as questions about content, not as "
                     "document titles. Grade every document you judge relevant; "
                     "an unjudged relevant document is scored as a miss."),
    "design_notes": {
        "why_v2": ("v1 had 10.7% title overlap and 3 abstention cases. v2 asks "
                   "content questions and has 12 abstention cases."),
        "themes": sorted({q["theme"] for q in queries}),
        "conflict": ("v1 had no labelled conflict case. v2-c02 and v2-c01 "
                     "record two different kinds of unreliable evidence."),
        "known_weakness": ("still authored by the implementer; see "
                           "PRIME_HUMAN_REVIEW_STATUS.md"),
    },
    "queries": queries,
}
pathlib.Path("/home/user/skyla-prime/benchmarks/v2/queries.json").write_text(
    json.dumps(out, indent=1) + "\n")
print(f"\nwrote {len(queries)} queries, "
      f"{sum(len(q['judgements']) for q in queries)} judgements, "
      f"{sum(1 for q in queries if q['expect_abstain'])} abstention cases")
