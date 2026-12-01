#!/usr/bin/env python3
"""Build a practical M13 review package from the M12 blinded package.

Why this exists
---------------
M12 produced a correct, blindness-audited package that is impractical for an
unpaid volunteer: 41 questions, 190 passages, 15,449 words, roughly 77 minutes
of reading before any judgement is recorded. Volunteer review of that size does
not happen, and a package nobody completes validates nothing.

M13 therefore adds three things, and changes nothing about the questions or
passages themselves:

1. **A stratified split (core / extended).** The core set is 15 questions
   chosen to cover every failure mode M12 found, so a reviewer who completes
   only the core has still exercised the whole taxonomy. The extended set is
   the remaining 26. Each subset is a standalone HTML booklet.

2. **A self-contained HTML reviewer booklet.** A reviewer with only a browser
   can read the questions and passages, grade them, and export a response file
   that validates against the M12 schema. No Python, no git checkout.

3. **A plain-text packet.** For reviewers who prefer paper or email.

What is preserved from M12, deliberately
----------------------------------------
* the same opaque `Q-` and `P-` ids, so M12's blindness audit still applies;
* the same candidate passages, in the same order (no re-shuffling, because
  re-shuffling would invalidate the M12 audit and is unnecessary);
* no labels, no author notes, no intent notes, no method names.

The stratification uses M12's *failure categories*, which are derived from the
author's labels. That is disclosed: a reviewer is told the core subset "covers
the range of questions" and is NOT told which questions the system fails. The
category is used only to decide *which* questions to include, never shown.

Usage::

    python tools/m13_review_package.py --out benchmarks/m13/review_package
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

M12_PKG = Path("benchmarks/m12/review_package")
CORE_SIZE = 15
SEED = 20261215


def _load_m12() -> tuple[dict, dict]:
    blind = json.loads((M12_PKG / "queries_blind.json").read_text(encoding="utf-8"))
    key = json.loads((M12_PKG / "key.json").read_text(encoding="utf-8"))
    return blind, key


def _categories() -> dict[str, str]:
    """M12 failure category per ORIGINAL qid. Used only for stratification."""
    p = Path("benchmarks/m12/failure_analysis.json")
    if not p.exists():
        return {}
    d = json.loads(p.read_text(encoding="utf-8"))
    return {c["qid"]: c["category"] for c in d["cases"]}


def build_split(blind: dict, key: dict, seed: int = SEED) -> dict:
    """Choose a core subset covering every M12 failure category.

    Deterministic: categories are taken in a fixed priority order, and within a
    category the choice is seeded. The result is stable across rebuilds, so the
    core set a reviewer is sent is the core set the report describes.
    """
    cats = _categories()
    rng = random.Random(seed)

    by_cat: dict[str, list[str]] = defaultdict(list)
    for q in blind["questions"]:
        orig = key["questions"][q["qid"]]["original_qid"]
        by_cat[cats.get(orig, "no_failure")].append(q["qid"])
    for v in by_cat.values():
        v.sort()
        rng.shuffle(v)

    # Priority order: rarest and most informative categories first, so the core
    # set leans toward the cases that distinguish good evaluation from easy
    # evaluation rather than toward the ones the system passes.
    priority = [
        "incorrect_benchmark_label",
        "chunking_failure",
        "missing_corpus_knowledge",
        "vocabulary_mismatch",
        "insufficient_evaluation_data",
        "no_failure",
    ]
    core: list[str] = []
    # First pass: one from each category, so every mode is represented.
    for cat in priority:
        if by_cat.get(cat) and len(core) < CORE_SIZE:
            core.append(by_cat[cat].pop(0))
    # Second pass: fill the remainder round-robin, favouring category coverage.
    while len(core) < CORE_SIZE:
        progressed = False
        for cat in priority:
            if by_cat.get(cat) and len(core) < CORE_SIZE:
                core.append(by_cat[cat].pop(0))
                progressed = True
        if not progressed:
            break
    core_set = set(core)
    extended = [q["qid"] for q in blind["questions"] if q["qid"] not in core_set]
    return {
        "core": sorted(core_set),
        "extended": sorted(extended),
        "coverage": {
            cat: sum(1 for q in core_set
                     if cats.get(key["questions"][q]["original_qid"]) == cat)
            for cat in priority
        },
    }


# --------------------------------------------------------------------------
# rendering
# --------------------------------------------------------------------------
def _esc(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _qid_short(qid: str) -> str:
    return qid.replace("Q-", "").lstrip("0") or "0"


def render_html(blind: dict, qids: list[str], title: str, subtitle: str) -> str:
    pm = {p["passage_id"]: p for p in blind["passages"]}
    qs = [q for q in blind["questions"] if q["qid"] in set(qids)]

    parts: list[str] = []
    parts.append(f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(title)}</title>
<style>
:root {{ --ink:#1a1a1a; --muted:#666; --rule:#d8d8d8; --accent:#0b5; --bg:#fdfdfc; }}
* {{ box-sizing:border-box; }}
body {{ font:16px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
  color:var(--ink); background:var(--bg); margin:0; padding:0 1rem 6rem; max-width:60rem; margin:auto; }}
h1 {{ font-size:1.6rem; margin:2rem 0 .3rem; }}
h2 {{ font-size:1.15rem; margin:2.5rem 0 .4rem; padding-top:1rem; border-top:2px solid var(--rule); }}
.sub {{ color:var(--muted); margin:0 0 1.5rem; }}
.p {{ background:#fff; border:1px solid var(--rule); border-left:3px solid #bbb;
  padding:.7rem .9rem; margin:.6rem 0; border-radius:4px; }}
.p .meta {{ color:var(--muted); font-size:.8rem; margin-bottom:.35rem;
  font-family:ui-monospace,SFMono-Regular,Menlo,monospace; }}
.p .body {{ white-space:pre-wrap; }}
label {{ display:block; font-weight:600; margin:.8rem 0 .25rem; font-size:.9rem; }}
select,textarea,input[type=text] {{ width:100%; font:inherit; padding:.4rem;
  border:1px solid var(--rule); border-radius:4px; background:#fff; }}
textarea {{ min-height:4.5rem; resize:vertical; }}
.row {{ display:flex; gap:1rem; flex-wrap:wrap; }}
.row > div {{ flex:1 1 12rem; }}
.grades {{ display:flex; gap:.5rem; flex-wrap:wrap; margin:.3rem 0; }}
.grades label {{ display:flex; align-items:center; gap:.3rem; font-weight:400;
  margin:0; padding:.25rem .5rem; border:1px solid var(--rule); border-radius:4px; }}
.hint {{ color:var(--muted); font-size:.85rem; margin:.2rem 0 .6rem; }}
.bar {{ position:sticky; top:0; background:var(--bg); padding:.6rem 0;
  border-bottom:1px solid var(--rule); z-index:5; display:flex; gap:1rem;
  align-items:center; font-size:.85rem; }}
button {{ font:inherit; padding:.5rem 1rem; border-radius:4px; border:1px solid #0a4;
  background:var(--accent); color:#fff; font-weight:600; cursor:pointer; }}
button.sec {{ background:#fff; color:var(--ink); border-color:var(--rule); }}
@media print {{ .bar {{ display:none; }} .p {{ break-inside:avoid; }} }}
</style></head><body>
<h1>{_esc(title)}</h1>
<p class="sub">{_esc(subtitle)}</p>
<div class="bar">
  <span id="prog">0 of {len(qs)} classified</span>
  <button class="sec" onclick="window.print()">Print</button>
  <button onclick="exportJSON()">Export responses</button>
</div>
""")

    for q in qs:
        n = _qid_short(q["qid"])
        parts.append(f'<h2 id="q{n}">Question {n}</h2>')
        parts.append(f'<p style="font-size:1.05rem"><strong>{_esc(q["question"])}</strong></p>')
        for pid in q["candidate_passage_ids"]:
            p = pm[pid]
            parts.append(
                f'<div class="p"><div class="meta">{pid} · {_esc(p["title"])} · '
                f'{_esc(p["licence"])}</div>'
                f'<div class="body">{_esc(p["passage"])}</div></div>')

        parts.append(f'<div data-qid="{q["qid"]}" class="resp">')
        parts.append('<label>Classification (required)</label><select class="cls">'
                     '<option value="">— choose —</option>'
                     '<option value="A1">A1 — directly answerable from one passage</option>'
                     '<option value="A2">A2 — answerable by synthesis of several passages</option>'
                     '<option value="A3">A3 — partially answerable</option>'
                     '<option value="A4">A4 — not answerable from this corpus</option>'
                     '<option value="A5">A5 — ambiguous or insufficiently specified</option>'
                     '</select>')
        parts.append('<div class="row">')
        parts.append('<div><label>Supporting passage IDs (comma separated)</label>'
                     '<input type="text" class="sup" placeholder="P-0000, P-0001"></div>')
        parts.append('<div><label>Confidence</label><select class="conf">'
                     '<option value="medium">medium</option><option value="low">low</option>'
                     '<option value="high">high</option></select></div>')
        parts.append('</div>')
        parts.append('<label>Intent, in your own words (one sentence)</label>'
                     '<input type="text" class="intent">')
        parts.append('<label>Proposed answer, using only these passages '
                     '(leave blank if A4/A5)</label><textarea class="ans"></textarea>')
        parts.append('<label>Do these passages support the whole answer?</label>'
                     '<select class="supp"><option value="">— n/a —</option>'
                     '<option value="true">Yes, entirely</option>'
                     '<option value="partial">Only partly</option>'
                     '<option value="false">No, they do not</option></select>')
        parts.append('<label>Explanation / evidence (required)</label>'
                     '<textarea class="expl"></textarea>')
        parts.append('<label>Missing information</label><input type="text" class="miss">')
        parts.append('<label>Passage grades (optional, 3=answers 2=supports '
                     '1=same subject 0=irrelevant)</label>')
        for pid in q["candidate_passage_ids"]:
            parts.append(f'<div class="grades"><span class="meta" style="min-width:5rem">'
                         f'{pid}</span>')
            for g in (3, 2, 1, 0):
                parts.append(f'<label><input type="radio" name="g_{pid}" '
                             f'value="{g}">{g}</label>')
            parts.append('</div>')
        parts.append('<div class="hint">Was a relevant passage missing from these? '
                     '<select class="dg" style="width:auto"><option value="false">no</option>'
                     '<option value="true">yes</option></select></div>')
        parts.append('</div>')

    parts.append("""
<script>
const REVIEWER = "R-CHANGEME";
function collect(){
  const out = [];
  document.querySelectorAll('.resp').forEach(el => {
    const qid = el.dataset.qid;
    const grades = [];
    el.querySelectorAll('input[type=radio]:checked').forEach(r => {
      grades.push({passage_id: r.name.slice(2), grade: parseInt(r.value,10)});
    });
    const supp = el.querySelector('.supp').value;
    out.push({
      qid,
      intent_as_understood: el.querySelector('.intent').value.trim(),
      classification: el.querySelector('.cls').value || null,
      supporting_passage_ids: el.querySelector('.sup').value.split(',')
        .map(s=>s.trim()).filter(Boolean),
      proposed_answer: el.querySelector('.ans').value.trim() || null,
      passages_support_answer: supp === '' ? null : (supp === 'partial' ? null : supp === 'true'),
      explanation: el.querySelector('.expl').value.trim(),
      confidence: el.querySelector('.conf').value,
      missing_information: el.querySelector('.miss').value.trim()
        ? el.querySelector('.miss').value.split(';').map(s=>s.trim()).filter(Boolean) : [],
      passage_grades: grades,
      disagrees_with_retrieval: el.querySelector('.dg').value === 'true'
    });
  });
  return out;
}
function updateProg(){
  const n = [...document.querySelectorAll('.cls')].filter(s=>s.value).length;
  document.getElementById('prog').textContent =
    n + ' of ' + document.querySelectorAll('.cls').length + ' classified';
}
document.querySelectorAll('.cls').forEach(s=>s.addEventListener('change', updateProg));
function exportJSON(){
  const doc = {
    schema: "skyla-m12-reviewer-response/1",
    reviewer_id: REVIEWER,
    expertise: {self_rated_subjects: [prompt("Your subject areas (comma separated):","") || "unspecified"],
                reviewing_experience: "some"},
    started_utc: new Date().toISOString(),
    responses: collect()
  };
  const blob = new Blob([JSON.stringify(doc, null, 1)], {type:"application/json"});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = REVIEWER + "_responses.json";
  a.click();
}
</script>
</body></html>""")
    return "\n".join(parts)


def render_text(blind: dict, qids: list[str], title: str) -> str:
    pm = {p["passage_id"]: p for p in blind["passages"]}
    qs = [q for q in blind["questions"] if q["qid"] in set(qids)]
    out = [title, "=" * len(title), ""]
    for q in qs:
        n = _qid_short(q["qid"])
        out.append(f"QUESTION {n}")
        out.append("-" * 40)
        out.append(q["question"])
        out.append("")
        for pid in q["candidate_passage_ids"]:
            p = pm[pid]
            out.append(f"  [{pid}] {p['title']} ({p['licence']})")
            body = " ".join(p["passage"].split())
            for i in range(0, len(body), 96):
                out.append("    " + body[i:i + 96])
            out.append("")
        out.append("  Classification (A1/A2/A3/A4/A5): ____")
        out.append("  Supporting passage IDs: ______")
        out.append("  Confidence (low/medium/high): ____")
        out.append("  Your answer: ______________________________")
        out.append("  Do passages support the whole answer? (yes/partly/no): ____")
        out.append("  Explanation: ______________________________")
        out.append("")
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="benchmarks/m13/review_package")
    ap.add_argument("--seed", type=int, default=SEED)
    args = ap.parse_args(argv)

    blind, key = _load_m12()
    split = build_split(blind, key, args.seed)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    (out / "core_review.html").write_text(render_html(
        blind, split["core"], "SKYLA PRIME — Independent Review (core set)",
        f"{len(split['core'])} questions. This is the subset to complete if your "
        f"time is limited; it covers the full range of question types."),
        encoding="utf-8")
    (out / "full_review.html").write_text(render_html(
        blind, split["core"] + split["extended"],
        "SKYLA PRIME — Independent Review (full set)",
        f"All {len(split['core']) + len(split['extended'])} questions."),
        encoding="utf-8")
    (out / "core_review.txt").write_text(
        render_text(blind, split["core"], "SKYLA PRIME — Review worklist (core set)"),
        encoding="utf-8")

    meta = {
        "schema": "skyla-m13-review-package/1",
        "derived_from": "benchmarks/m12/review_package",
        "m12_queries_digest": hashlib.sha256(
            (M12_PKG / "queries_blind.json").read_bytes()).hexdigest(),
        "seed": args.seed,
        "core_qids": split["core"],
        "extended_qids": split["extended"],
        "core_size": len(split["core"]),
        "total": len(split["core"]) + len(split["extended"]),
        "core_category_coverage": split["coverage"],
        "disclosure": ("Questions and passages are unchanged from M12; only the "
                       "presentation and the core/extended split are new. The "
                       "split was chosen using M12 failure categories, which are "
                       "author-derived. Reviewers are told the core set covers "
                       "the range of question types and are NOT told which "
                       "questions the system fails."),
        "reviewer_visible_files": ["core_review.html", "full_review.html",
                                   "core_review.txt"],
        "withheld_files": ["key.json (M12)", "*.labels.json (M13)"],
    }
    (out / "package_meta.json").write_text(json.dumps(meta, indent=1) + "\n",
                                          encoding="utf-8")
    print(json.dumps({k: v for k, v in meta.items()
                      if k in ("core_size", "total", "core_category_coverage",
                               "seed")}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
