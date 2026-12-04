# M18 Multimodal Roadmap

**Status: no multimodal capability exists, and no multimodal data exists.** This
document is a specification of requirements, not a report of work.

It is short on purpose. A long roadmap for a capability with zero implementation would
imply progress that has not happened.

---

## 1. Current state

| Modality | Encoder | Data | Capability |
|---|---|---|---|
| Text | yes (224 k params, vocab 512) | 3.38 MB | weak; see `M18_DATA_VOLUME_STUDY.md` |
| Image | **none** | **none** | **none** |
| Audio | **none** | **none** | **none** |
| Video | **none** | **none** | **none** |

No model in the registry accepts a non-text input. No image, audio or video file is
stored in the corpus.

---

## 2. What the brief prohibits here

| Prohibited | Why it matters for multimodal specifically |
|---|---|
| Third-party pretrained weights | using a pretrained CLIP/SigLIP vision tower would make the "from-scratch" claim false and the capability unattributable |
| External inference APIs | no image captioning or OCR via an API |
| Distillation | no training against a stronger model's image descriptions |
| Third-party model output as default foundation | synthetic captions must be specified, verified and separated |

A from-scratch vision encoder trained on the data volume this project can afford will
be **weak**. That weakness must be reported when it happens, not hidden behind a
borrowed encoder. This is stated now, before the work, so it cannot be quietly
reinterpreted later.

---

## 3. Prerequisites, in order

| # | Prerequisite | Status |
|---|---|---|
| 1 | A text model that follows instructions (R2) | **not met** — model emits `coure the coure…` |
| 2 | Licensed image-text data, ≥10⁵ pairs with per-item licence recorded | **none** |
| 3 | A data pipeline that handles binary assets and licence metadata | **none** |
| 4 | An evaluation set that is not the training distribution | **none** |

Item 1 is the hard blocker and it is not a multimodal problem. Building a vision tower
on top of a language model that cannot form a sentence produces a system that describes
images fluently and answers questions wrongly — the worst possible combination for
trust.

---

## 4. Design, when prerequisites are met

### 4.1 Image

| Component | Approach | Notes |
|---|---|---|
| Encoder | ViT-style patch transformer, trained from scratch | ~12 layers, patch 16, d=384 as a starting point |
| Projection | linear or 2-layer MLP into the text embedding space | standard |
| Fusion | prefix tokens; no cross-attention initially | simplest, fewest new failure modes |
| Data | ≥10⁵ image-text pairs | per-image licence recorded; Wikimedia Commons public-domain/CC only |
| QC | resolution floor, caption-language check, perceptual-hash dedup | |
| Evaluation | held-out VQA with curated gold answers | **not** model-judged |

### 4.2 Audio

| Component | Approach |
|---|---|
| Input | log-mel spectrogram patches, or discrete units from a from-scratch quantiser |
| Data | ≥10³ hours of CC-licensed speech (e.g. CC0 speech corpora) with transcripts |
| Task | ASR with word error rate — a hard, mechanical metric |
| Why after image | image-text pairs are far cheaper to obtain at the required volume |

### 4.3 Video

| Component | Approach |
|---|---|
| Input | sampled frames through the image encoder + temporal attention |
| Data | ≥10⁴ clips with licences |
| Why last | order-of-magnitude more storage and compute per useful sample |

---

## 5. Evaluation requirements

| Requirement | Reason |
|---|---|
| Held-out distribution | the same contamination rules as text |
| Mechanical metrics where possible | WER for audio, exact match for VQA |
| No model-judged image descriptions | "the caption looks right" is not a measurement |
| Error display | wrong descriptions shown verbatim |
| Per-modality reporting | a combined multimodal score is meaningless |
| Capability disclosure in UI | must not offer image input until the model accepts it |

---

## 6. Cost

| Step | Compute (est.) | Data |
|---|---|---|
| Image encoder + fusion at 100 M scale | ~10¹⁹ FLOPs ≈ 7 H100-hours ≈ **$30** | 10⁵ pairs ≈ 20 GB |
| Audio encoder at 1 B scale | ~10²⁰ FLOPs ≈ 70 H100-hours ≈ **$300** | 10³ h speech ≈ 100 GB |
| Video | not estimated | not available |

These are **order-of-magnitude** figures derived from the parameter/token counts in
§4 with the same 6ND formula and 40% MFU used in `M18_COMPUTE_ROADMAP.md`. They exclude
the 4–6× real-run multiplier, which would dominate.

The binding cost is **data acquisition**, not compute — the same pattern as text.

---

## 7. What will not happen

- No image capability will be claimed before an image encoder exists and is evaluated.
- No "multimodal" label on any UI element until the model accepts non-text input.
- No pretrained vision tower will be silently substituted.
- No combined cross-modality score will be reported.

---

## 8. Status

| Item | State |
|---|---|
| Design specified | yes (this document) |
| Data collected | **no** |
| Encoder implemented | **no** |
| Evaluation set built | **no** |
| Capability claimed | **no** |
