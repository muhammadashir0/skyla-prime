"""Pre-registered generation prompts for M15.

These were fixed before any M15 checkpoint existed, and the file is committed
before generation is run. The reason for pinning them in source rather than
choosing them after looking at output is that prompt selection is the easiest
place to manufacture a good-looking sample: a model that produces one fluent
sentence in a thousand will eventually meet a prompt that draws it out.

Selection rules applied to every prompt below:

  * Not copied from any training document. Each is written for this file.
  * Short enough that the prompt does not carry the continuation. A 200-token
    prompt would do most of the work and the model's contribution would be
    invisible.
  * Covers the domains present in training (biology, code, mathematics, dialogue)
    and the languages the corpus actually contains. Languages the corpus lacks,
    notably Arabic, are **not** prompted: a sample in a language with no training
    data says nothing about the model and would be misleading however it turned
    out.

Each prompt records why it is there, so the set can be audited for balance rather
than trusted.
"""
from __future__ import annotations

PROMPTS = [
    # --- English, matching the four training sources
    {"id": "bio-en-01", "language": "english", "domain": "biology",
     "text": "The cell membrane is composed of"},
    {"id": "bio-en-02", "language": "english", "domain": "biology",
     "text": "During mitosis, the chromosomes"},
    {"id": "code-en-01", "language": "english", "domain": "code",
     "text": "def binary_search(items, target):"},
    {"id": "code-en-02", "language": "english", "domain": "code",
     "text": "def gcd(a, b):\n    while b:"},
    {"id": "math-en-01", "language": "english", "domain": "mathematics",
     "text": "Euclid proves that the angles of a triangle"},
    {"id": "math-en-02", "language": "english", "domain": "mathematics",
     "text": "If two triangles have two sides equal"},
    {"id": "dial-en-01", "language": "english", "domain": "dialogue",
     "text": "I would like to book a table for two"},
    {"id": "dial-en-02", "language": "english", "domain": "dialogue",
     "text": "Could you tell me how to get to the station"},

    # --- Other languages genuinely present in the corpus
    {"id": "de-01", "language": "german", "domain": "dialogue",
     "text": "Ich möchte einen Tisch für zwei Personen"},
    {"id": "fr-01", "language": "french", "domain": "dialogue",
     "text": "Je voudrais réserver une table pour deux"},
    {"id": "es-01", "language": "spanish", "domain": "dialogue",
     "text": "Me gustaría reservar una mesa para dos"},
    {"id": "it-01", "language": "italian", "domain": "dialogue",
     "text": "Vorrei prenotare un tavolo per due"},
    {"id": "pt-01", "language": "portuguese", "domain": "dialogue",
     "text": "Eu gostaria de reservar uma mesa para dois"},
    {"id": "fa-01", "language": "persian", "domain": "dialogue",
     "text": "می‌خواهم یک میز برای دو نفر رزرو کنم"},
    {"id": "zh-01", "language": "chinese", "domain": "dialogue",
     "text": "我想预订一张两人桌"},
    {"id": "ja-01", "language": "japanese", "domain": "dialogue",
     "text": "二人用のテーブルを予約したいのですが"},
]

# Prompts deliberately NOT included, recorded so their absence is a decision:
EXCLUDED = {
    "arabic": "no Arabic text exists in the corpus; a sample would measure nothing",
    "code-languages-other-than-python":
        "the code source is Python only; prompting for another language would be "
        "asking the model to fail",
    "long-form-essay":
        "requires a context and vocabulary this model does not have; failure "
        "would be preordained rather than informative",
}


def by_id(prompt_id: str) -> dict:
    for p in PROMPTS:
        if p["id"] == prompt_id:
            return p
    raise KeyError(prompt_id)


def fingerprint() -> str:
    import hashlib
    import json
    payload = [[p["id"], p["language"], p["text"]] for p in PROMPTS]
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()
