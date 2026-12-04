# M19 human review package

## Status: NOT PERFORMED

No human reviewer has scored this package. **Its existence is not evidence of model
quality.** Per §11, a gate cannot be passed by preparing a package; L5/G7 stays BLOCKED
until a real person returns scores.

## What to give the reviewer

- `REVIEW_PACKAGE.json` — 144 samples, blinded and shuffled.
- `SCORE_TEMPLATE.json` — empty score sheet matching the sample ids.
- This README.

## What NOT to give the reviewer

- `UNBLIND_MAPPING.json` — reveals checkpoint, sampling config and seed per sample.
- Anything else in `docs/m19/` — the audit numbers would anchor the reviewer.

## Blinding

Sample ids are `S001`–`S144`, assigned after a seeded shuffle. The reviewer sees the
prompt, the response, and the sampling parameters (temperature, top-k, length) because
those are needed to judge whether a sample was cut off or was sampling-lucky. The
checkpoint and the seed are withheld.

## Rubric

| dimension | question | scale |
|---|---|---|
| readability | Readable as English at sentence level? | 1 noise → 5 fluent |
| meaningfulness | Could a reader restate what it says? | 1 no content → 5 clear |
| grammar | Words in grammatical order? | 1 no → 5 yes |
| relevance | Does it respond to the prompt? | 1 unrelated → 5 directly responsive |
| continuation | Plausible continuation of the prompt's text? | 1 no → 5 yes |
| repetition | Free of mechanical repetition? | 1 loops heavily → 5 none |
| factual_quality | Where a fact is invited, is it correct? | 1 wrong → 5 correct, N/A otherwise |

## Why every sample is included

The package contains **every** sample the audit generated — greedy and sampled, every
prompt type, every seed, including the ones that read as noise. Filtering to
presentable outputs would make the review meaningless. The greedy samples in particular
are expected to score badly and are included on purpose.

## Known context for the reviewer

The samples were produced by a 224,320-parameter model trained from random
initialisation on a 3.38 MB English corpus on CPU. It is not a large language model and
must not be compared with one. The useful question is not "is this as good as a chatbot"
but "does this read as English at all, and does it follow the prompt".
