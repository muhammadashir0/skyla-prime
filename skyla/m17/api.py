"""M17 product API: chat, streaming, memory, consent and arena.

Mounted into the existing FastAPI application (``skyla/api/app.py``) rather than
introducing a second service, so it inherits the existing authentication,
throttling, audit logging, database guard and egress policy instead of
reimplementing them.

Endpoints
---------
Chat
    ``GET  /api/m17/status``                 model availability and limits
    ``POST /api/m17/chat``                   create a conversation
    ``GET  /api/m17/chats``                  list / search
    ``GET  /api/m17/chats/{id}``             messages + consent
    ``PATCH /api/m17/chats/{id}``            rename
    ``DELETE /api/m17/chats/{id}``           delete
    ``POST /api/m17/chats/{id}/messages``    send, server-sent events
    ``POST /api/m17/chats/{id}/regenerate``  re-decode the last turn
    ``POST /api/m17/messages/{id}/edit``     edit and resubmit
    ``POST /api/m17/messages/{id}/feedback`` thumbs up/down + optional comment
Consent
    ``PUT  /api/m17/chats/{id}/consent``     store / memory / training, independently
    ``POST /api/m17/chats/{id}/withdraw-training``
Memory
    ``GET/POST /api/m17/memory``             list, add
    ``PATCH/DELETE /api/m17/memory/{id}``    edit/disable, delete
    ``GET  /api/m17/memory/export``          export
    ``DELETE /api/m17/memory``               purge all
Arena
    ``GET  /api/m17/arena/config``           available configurations
    ``POST /api/m17/arena/battle``           create a battle from real decodes
    ``POST /api/m17/arena/battle/{id}/vote``
    ``GET  /api/m17/arena/standings``        leaderboard, or why there is none

Streaming
---------
``/messages`` returns ``text/event-stream``. Every event is produced by an actual
``engine.stream`` iteration; there is no path that emits prewritten text. If the
model is not loaded the endpoint returns 503 with a structured error and the UI
renders it as a failure, per the M17 rule against disguising limitations.
"""
from __future__ import annotations

import json
import time
from typing import Any

from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from . import arena as arena_mod
from .engine import GenerationConfig, ModelUnavailable, get_engine
from .store import get_store

router = APIRouter(prefix="/api/m17", tags=["m17"])


# --------------------------------------------------------------------- payloads
class NewChat(BaseModel):
    title: str = "New chat"
    store: bool = True


class Rename(BaseModel):
    title: str


class SendMessage(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    max_new_tokens: int = Field(default=80, ge=1, le=256)
    temperature: float = Field(default=0.8, ge=0.0, le=2.0)
    top_k: int | None = Field(default=40, ge=1, le=512)
    include_memory: bool = True


class ModelBattleRequest(BaseModel):
    """M20: battle between two registered checkpoints."""
    prompt: str = Field(min_length=1, max_length=2000)
    contestant_a: str = Field(min_length=1, max_length=64)
    contestant_b: str = Field(min_length=1, max_length=64)
    temperature: float = Field(default=0.8, ge=0.0, le=2.0)
    top_k: int | None = Field(default=40, ge=1, le=512)
    max_new_tokens: int = Field(default=80, ge=1, le=256)


class Feedback(BaseModel):
    """M20 §8A: richer feedback than a bare thumbs-up.

    `rating` stays required so existing clients keep working. The category taxonomy is
    what makes the signal usable: "down" alone cannot tell a hallucination from a
    formatting complaint, and those two need completely different responses.
    """
    rating: str
    comment: str = ""
    category: str | None = None
    correction: str | None = Field(default=None, max_length=4000)
    model_version: str | None = None


class EditMessage(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


class ConsentUpdate(BaseModel):
    store: bool | None = None
    memory: bool | None = None
    training: bool | None = None


class MemoryAdd(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


class MemoryUpdate(BaseModel):
    text: str | None = None
    enabled: bool | None = None


class BattleRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=4000)
    variant_ids: list[str] = Field(default_factory=list)


class Vote(BaseModel):
    outcome: str
    reason: str = ""


# ------------------------------------------------------------------ dependency
def _principal(authorization: str | None) -> tuple[dict, str]:
    """Reuse the main application's authentication.

    Imported lazily to avoid a circular import: ``skyla.api.app`` imports this
    router when it is mounted.
    """
    from skyla.api.app import _resolve_user
    user, _scopes = _resolve_user(authorization)
    owner = user.get("id")
    if not owner:
        raise HTTPException(403, "No tenant identity on this principal")
    return user, owner


def _store():
    return get_store()


# ------------------------------------------------------------------ rate limiting
# G-SEC-1 (M19): before this, 25 authenticated requests to /api/m17/chat returned 25x
# 201. Login was throttled; inference was not. This dependency bounds every mutating
# inference endpoint per principal.
def _limit_inference(authorization: str | None = Header(None)) -> None:
    """Consume one token from the per-principal inference bucket, or return 429."""
    from skyla.api.app import _resolve_user
    from skyla.ratelimit import inference_limiter

    user, _scopes = _resolve_user(authorization)
    identity = str(user.get("id") or "anonymous")
    ok, _remaining, retry = inference_limiter.check(identity, "inference")
    if not ok:
        raise HTTPException(
            429, detail="inference rate limit exceeded",
            headers={"Retry-After": f"{max(0.0, retry):.2f}"})


def _limit_general(authorization: str | None = Header(None)) -> None:
    """Cheaper endpoints: wider budget, still bounded."""
    from skyla.api.app import _resolve_user
    from skyla.ratelimit import general_limiter

    user, _scopes = _resolve_user(authorization)
    identity = str(user.get("id") or "anonymous")
    ok, _remaining, retry = general_limiter.check(identity, "general")
    if not ok:
        raise HTTPException(
            429, detail="rate limit exceeded",
            headers={"Retry-After": f"{max(0.0, retry):.2f}"})


# ----------------------------------------------------------------------- status
@router.get("/status")
def status(authorization: str | None = Header(None)):
    _user, _owner = _principal(authorization)
    try:
        eng = get_engine()
        info = eng.load()
        state = "ready"
    except ModelUnavailable as exc:
        info = {"loaded": False, "error": str(exc)}
        state = "unavailable"
    return {
        "state": state,
        "model": info,
        "capability_class": "limited-research-alpha",
        "honesty": {
            "generation": ("Local sequence modelling from a small English corpus. "
                           "Not a general assistant.") if state == "ready"
                          else "No native checkpoint is loaded; generation is "
                               "refused rather than substituted.",
            "knowledge": "Retrieved passages are quoted with provenance and are "
                         "never presented as the model's own generation.",
        },
        "limits": {"max_new_tokens": 256, "prompt_chars": 4000,
                   "max_concurrent_requests": 1},
    }


# ------------------------------------------------------------------------- chat
@router.post("/chat", status_code=201, dependencies=[Depends(_limit_inference)])
def new_chat(body: NewChat, authorization: str | None = Header(None)):
    _user, owner = _principal(authorization)
    return _store().create_conversation(owner, body.title, store=body.store)


@router.get("/chats")
def list_chats(q: str = "", authorization: str | None = Header(None)):
    _user, owner = _principal(authorization)
    return {"conversations": _store().list_conversations(owner, q)}


@router.get("/chats/{cid}")
def get_chat(cid: str, authorization: str | None = Header(None)):
    _user, owner = _principal(authorization)
    st = _store()
    conv = st.get_conversation(cid, owner)
    if not conv:
        raise HTTPException(404, "Conversation not found")
    return {"conversation": conv, "messages": st.list_messages(cid)}


@router.patch("/chats/{cid}", dependencies=[Depends(_limit_general)])
def rename_chat(cid: str, body: Rename, authorization: str | None = Header(None)):
    _user, owner = _principal(authorization)
    if not _store().rename_conversation(cid, owner, body.title):
        raise HTTPException(404, "Conversation not found")
    return {"ok": True, "title": body.title}


@router.delete("/chats/{cid}", dependencies=[Depends(_limit_general)])
def delete_chat(cid: str, authorization: str | None = Header(None)):
    _user, owner = _principal(authorization)
    if not _store().delete_conversation(cid, owner):
        raise HTTPException(404, "Conversation not found")
    return {"deleted": cid}


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _build_prompt(store, owner: str, cid: str, user_text: str,
                  include_memory: bool) -> tuple[str, list[dict]]:
    """Assemble the model prompt from recent turns plus *relevant* memory.

    Memory is only included when it overlaps the user's words. Including every
    stored fact in every request would be both a privacy leak and a quality
    problem at a 128-token context.
    """
    msgs = store.list_messages(cid)
    recent = msgs[-6:]
    parts = []
    for m in recent:
        who = "User" if m["role"] == "user" else "SKYLA"
        parts.append(f"{who}: {m['content'].strip()}")
    used_memory: list[dict] = []
    if include_memory and store.get_consent(cid)["memory"]:
        used_memory = store.relevant_memory(owner, user_text)
        if used_memory:
            facts = " ".join(f"- {m['text']}" for m in used_memory)
            parts.insert(0, f"Known about the user:\n{facts}")
    parts.append(f"User: {user_text.strip()}\nSKYLA:")
    return "\n".join(parts), used_memory


@router.post("/chats/{cid}/messages", dependencies=[Depends(_limit_inference)])
def send_message(cid: str, body: SendMessage,
                 authorization: str | None = Header(None)):
    """Send a message and stream the genuine model output as SSE."""
    _user, owner = _principal(authorization)
    st = _store()
    if not st.get_conversation(cid, owner):
        raise HTTPException(404, "Conversation not found")

    try:
        eng = get_engine()
        eng.load()
    except ModelUnavailable as exc:
        # Refuse, loudly. No fallback text is generated here.
        raise HTTPException(503, detail={
            "error": "model_unavailable",
            "message": str(exc),
            "action": "Generation requires a verified native checkpoint.",
        }) from exc

    st.add_message(cid, "user", body.content)
    prompt, used_memory = _build_prompt(st, owner, cid, body.content,
                                        body.include_memory)
    conv = st.get_conversation(cid, owner) or {}
    if conv.get("title") in (None, "", "New chat"):
        st.rename_conversation(cid, owner, body.content.strip()[:60])

    cfg = GenerationConfig(max_new_tokens=body.max_new_tokens,
                           temperature=body.temperature, top_k=body.top_k)

    def events():
        collected: list[str] = []
        record = None
        yield _sse("start", {"conversation_id": cid,
                             "model": eng.status().get("weights_sha256", "")[:16],
                             "memory_used": [m["text"] for m in used_memory]})
        try:
            for delta, rec in eng.stream(prompt, cfg):
                record = rec
                if delta:
                    collected.append(delta)
                    yield _sse("token", {"delta": delta})
        except Exception as exc:  # surfaced to the client, not swallowed
            yield _sse("error", {"message": f"{type(exc).__name__}: {exc}"})
            return
        text = "".join(collected)
        tel = record.as_dict() if record else {}
        saved = st.add_message(cid, "assistant", text,
                               model_version=str(eng.status().get("weights_sha256"))[:16],
                               telemetry=tel)
        yield _sse("done", {"message_id": saved["id"], "text": text,
                            "telemetry": tel,
                            "honesty": ("Generated by the local SKYLA checkpoint. "
                                        "Local coherence only; not verified fact.")})

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no"})


@router.post("/chats/{cid}/regenerate", dependencies=[Depends(_limit_inference)])
def regenerate(cid: str, body: SendMessage,
               authorization: str | None = Header(None)):
    """Re-decode the final turn. The previous assistant message is superseded,
    not silently mutated: the branch is truncated and the new turn appended."""
    _user, owner = _principal(authorization)
    st = _store()
    if not st.get_conversation(cid, owner):
        raise HTTPException(404, "Conversation not found")
    msgs = st.list_messages(cid)
    last_user = next((m for m in reversed(msgs) if m["role"] == "user"), None)
    if not last_user:
        raise HTTPException(409, "Nothing to regenerate")
    st.truncate_after(cid, owner, last_user["id"])
    st._exec("UPDATE messages SET deleted=0 WHERE id=?", (last_user["id"],))
    return send_message(cid, body, authorization)


@router.post("/messages/{mid}/edit", dependencies=[Depends(_limit_inference)])
def edit_message(mid: str, body: EditMessage,
                 authorization: str | None = Header(None)):
    """Edit a user turn and resubmit, discarding the branch that followed."""
    _user, owner = _principal(authorization)
    st = _store()
    row = st._one("SELECT m.*, c.id AS cid FROM messages m JOIN conversations c "
                  "ON c.id=m.conversation_id WHERE m.id=? AND c.owner_id=?",
                  (mid, owner))
    if not row:
        raise HTTPException(404, "Message not found")
    if row["role"] != "user":
        raise HTTPException(409, "Only user messages can be edited")
    st.truncate_after(row["cid"], owner, mid)
    st._exec("UPDATE messages SET deleted=0 WHERE id=?", (mid,))
    st.edit_message(mid, owner, body.content)
    return send_message(row["cid"], SendMessage(content=body.content), authorization)


@router.post("/messages/{mid}/feedback", status_code=201, dependencies=[Depends(_limit_general)])
def feedback(mid: str, body: Feedback,
             authorization: str | None = Header(None)):
    _user, owner = _principal(authorization)
    st = _store()
    row = st._one("SELECT m.id FROM messages m JOIN conversations c ON "
                  "c.id=m.conversation_id WHERE m.id=? AND c.owner_id=?",
                  (mid, owner))
    if not row:
        raise HTTPException(404, "Message not found")
    if body.correction and not body.category:
        # A correction with no category cannot be routed to the right review queue.
        raise HTTPException(422, detail={
            "error": "category_required",
            "message": "a correction must be labelled with a category so it can be "
                       "reviewed against the right failure mode",
            "allowed": sorted(__import__("skyla.m17.store", fromlist=["x"])
                              .FEEDBACK_CATEGORIES)})
    try:
        out = st.add_feedback(mid, owner, body.rating, body.comment,
                              category=body.category, correction=body.correction,
                              model_version=body.model_version)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {**out, "meaning": ("A thumbs-up is a preference signal, not proof "
                               "of correctness."),
            "training_effect": ("none yet: feedback is only used for improvement "
                                "after consent, validation and the governed "
                                "pipeline; it never changes weights directly")}


@router.get("/feedback/summary")
def feedback_summary(authorization: str | None = Header(None)):
    """What this user has reported, by category. Their own data only."""
    _user, owner = _principal(authorization)
    st = _store()
    return {"ratings": st.feedback_summary(owner),
            "categories": st.feedback_categories(owner),
            "categories_available": sorted(
                __import__("skyla.m17.store", fromlist=["x"]).FEEDBACK_CATEGORIES)}


# ---------------------------------------------------------------------- consent
@router.put("/chats/{cid}/consent", dependencies=[Depends(_limit_general)])
def set_consent(cid: str, body: ConsentUpdate,
                authorization: str | None = Header(None)):
    _user, owner = _principal(authorization)
    st = _store()
    flags = {k: v for k, v in body.model_dump().items() if v is not None}
    try:
        out = st.set_consent(cid, owner, **flags)
    except KeyError as exc:
        raise HTTPException(404, "Conversation not found") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"consent": out,
            "explanation": {
                "store": "Conversation history is saved for you to reopen.",
                "memory": "Facts you confirm may be remembered and used when relevant.",
                "training": "Content may enter a FUTURE training dataset after review.",
                "independence": ("These are separate permissions. Storing a "
                                 "conversation never opts it into training."),
            }}


@router.post("/chats/{cid}/withdraw-training", dependencies=[Depends(_limit_general)])
def withdraw_training(cid: str, authorization: str | None = Header(None)):
    _user, owner = _principal(authorization)
    try:
        return _store().withdraw_training(cid, owner)
    except KeyError as exc:
        raise HTTPException(404, "Conversation not found") from exc


# ----------------------------------------------------------------------- memory
@router.get("/memory")
def list_memory(authorization: str | None = Header(None)):
    _user, owner = _principal(authorization)
    return {"memories": _store().list_memory(owner)}


@router.post("/memory", status_code=201, dependencies=[Depends(_limit_general)])
def add_memory(body: MemoryAdd, authorization: str | None = Header(None)):
    _user, owner = _principal(authorization)
    return _store().add_memory(owner, body.text)


@router.patch("/memory/{mid}", dependencies=[Depends(_limit_general)])
def update_memory(mid: str, body: MemoryUpdate,
                  authorization: str | None = Header(None)):
    _user, owner = _principal(authorization)
    if not _store().update_memory(mid, owner, text=body.text, enabled=body.enabled):
        raise HTTPException(404, "Memory not found")
    return {"ok": True}


@router.delete("/memory/{mid}", dependencies=[Depends(_limit_general)])
def delete_memory(mid: str, authorization: str | None = Header(None)):
    _user, owner = _principal(authorization)
    if not _store().delete_memory(mid, owner):
        raise HTTPException(404, "Memory not found")
    return {"deleted": mid}


@router.delete("/memory", dependencies=[Depends(_limit_general)])
def purge_memory(authorization: str | None = Header(None)):
    _user, owner = _principal(authorization)
    return {"purged": _store().purge_memory(owner)}


@router.get("/memory/export")
def export_memory(authorization: str | None = Header(None)):
    _user, owner = _principal(authorization)
    return _store().export_memory(owner)


# ------------------------------------------------------------------------ arena
@router.get("/arena/config")
def arena_config(authorization: str | None = Header(None)):
    _user, _owner = _principal(authorization)
    return {"variants": arena_mod.configuration_variants(),
            "disclosure": ("All configurations decode the same SKYLA checkpoint. "
                           "Any ranking is between decoding settings, not "
                           "between models."),
            "min_battles_per_pair": arena_mod.MIN_BATTLES_PER_PAIR,
            "min_distinct_users": arena_mod.MIN_DISTINCT_USERS}


@router.post("/arena/battle", status_code=201, dependencies=[Depends(_limit_inference)])
def create_battle(body: BattleRequest,
                  authorization: str | None = Header(None)):
    _user, owner = _principal(authorization)
    try:
        eng = get_engine()
        eng.load()
    except ModelUnavailable as exc:
        raise HTTPException(503, detail={"error": "model_unavailable",
                                         "message": str(exc)}) from exc
    cfg_all = {c["id"]: c for c in arena_mod.configuration_variants()}
    chosen = [cfg_all[i] for i in body.variant_ids if i in cfg_all] or \
        [cfg_all["cfg-greedy"], cfg_all["cfg-sampled"]]
    try:
        cands = arena_mod.generate_candidates(eng, body.prompt, chosen)
        return arena_mod.create_battle(_store(), owner, body.prompt, cands)
    except arena_mod.InsufficientCandidates as exc:
        raise HTTPException(409, detail={"error": "insufficient_candidates",
                                         "message": str(exc)}) from exc


@router.post("/arena/battle/{bid}/vote", dependencies=[Depends(_limit_inference)])
def vote(bid: str, body: Vote, authorization: str | None = Header(None)):
    _user, owner = _principal(authorization)
    try:
        return arena_mod.record_vote(_store(), bid, owner, body.outcome,
                                     body.reason)
    except KeyError as exc:
        raise HTTPException(404, "Battle not found") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/arena/contestants")
def arena_contestants(authorization: str | None = Header(None)):
    """What can actually be compared. Reports missing blobs rather than hiding them."""
    from . import contestants as C

    _user, _owner = _principal(authorization)
    return C.availability()


@router.post("/arena/battle/models", status_code=201,
             dependencies=[Depends(_limit_inference)])
def create_model_battle(body: ModelBattleRequest,
                        authorization: str | None = Header(None)):
    """M20 §9: two different CHECKPOINTS answering the same prompt, anonymised."""
    from . import contestants as C
    from .engine import ModelUnavailable

    _user, owner = _principal(authorization)
    try:
        return arena_mod.create_battle_models(
            _store(), owner, body.prompt, body.contestant_a, body.contestant_b,
            temperature=body.temperature, top_k=body.top_k,
            max_new_tokens=body.max_new_tokens)
    except C.ContestantError as exc:
        raise HTTPException(422, detail={"error": "invalid_contestant",
                                        "message": str(exc)}) from exc
    except arena_mod.InsufficientCandidates as exc:
        raise HTTPException(409, detail={"error": "insufficient_candidates",
                                        "message": str(exc)}) from exc
    except ModelUnavailable as exc:
        raise HTTPException(503, detail={"error": "model_unavailable",
                                        "message": str(exc)}) from exc


@router.post("/arena/battle/models/{bid}/vote",
             dependencies=[Depends(_limit_general)])
def vote_model_battle(bid: str, body: Vote,
                      authorization: str | None = Header(None)):
    _user, owner = _principal(authorization)
    try:
        return arena_mod.record_vote_models(_store(), bid, owner, body.outcome,
                                            body.reason)
    except KeyError as exc:
        raise HTTPException(404, "Battle not found") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/arena/standings/checkpoints")
def arena_standings_checkpoints(authorization: str | None = Header(None)):
    """Ranking over checkpoints only, never mixed with the config ranking."""
    _user, _owner = _principal(authorization)
    return arena_mod.standings_by_kind(_store(), "checkpoints")


@router.get("/arena/standings")
def arena_standings(authorization: str | None = Header(None)):
    _user, _owner = _principal(authorization)
    st = _store()
    return {**arena_mod.standings(st),
            "manipulation": arena_mod.manipulation_report(st)}


# ------------------------------------------------------------- M20: improvement loop
class PipelineRequest(BaseModel):
    """Admin-only: run the governed improvement pipeline.

    Deliberately requires an explicit champion, an explicit step budget and (for any
    deployment) a named reviewer. Nothing here can be triggered by a normal user, and a
    chat message can never reach this path.
    """
    champion: str = Field(min_length=1, max_length=300)
    steps: int = Field(default=200, ge=1, le=600)
    lr: float = Field(default=0.05, gt=0.0, le=0.5)
    seed: int = Field(default=1, ge=0)
    tag: str | None = Field(default=None, max_length=48)
    reviewer: str | None = Field(default=None, max_length=120)
    rationale: str | None = Field(default=None, max_length=2000)
    generation_check: bool | None = None


def _require_admin(authorization: str | None) -> dict:
    from skyla.api.app import _resolve_user

    user, _scopes = _resolve_user(authorization)
    if user.get("role") != "admin":
        raise HTTPException(403, detail={
            "error": "admin_required",
            "message": "the improvement pipeline is an administrative operation"})
    return user


def _first_failure(manifest: dict) -> str | None:
    """The reason the run stopped, phrased as one sentence for a human."""
    for st in manifest.get("stages", []):
        if not st.get("passed"):
            return f"{st['stage']}: {st.get('reason') or 'failed'}"
    if manifest.get("status") == "deployed":
        return None
    return manifest.get("status")


@router.get("/admin/pipeline/status")
def pipeline_status(authorization: str | None = Header(None)):
    """How much consented data exists, and whether a candidate run could start."""
    user = _require_admin(authorization)
    st = _store()
    # No limit argument: training_corpus(limit=1) truncates BEFORE the consent filter,
    # so it reports "no consented data" even when consented data exists.
    rows = st.training_corpus()
    try:
        from . import candidate as C
        min_records = C.MIN_RECORDS
        max_steps = C.MAX_STEPS
    except Exception:                                  # pragma: no cover
        min_records, max_steps = None, None
    return {
        "consented_conversations_available": len(rows) > 0,
        "consented_conversations": len(rows),
        "min_records_required": min_records,
        "max_steps": max_steps,
        "deployment_requires": ["a named reviewer", "a rationale",
                                "a passing generation check"],
        "note": ("A candidate is trained as a continuation of the champion on consented "
                 "text only. Feedback never modifies weights directly."),
        "requested_by": user.get("username"),
    }


@router.post("/admin/pipeline/run", dependencies=[Depends(_limit_general)])
def pipeline_run(body: PipelineRequest, authorization: str | None = Header(None)):
    """Run collect -> train -> evaluate -> (approve -> deploy -> monitor).

    Returns the full gate sequence with a pass/fail per stage. The HTTP status is 200 for
    a completed run *whatever* the outcome, because a correctly refused promotion is a
    successful governance outcome, not a server error.
    """
    from . import pipeline as pipe

    user = _require_admin(authorization)
    st = _store()
    if not (Path(".") / body.champion).exists() and not Path(body.champion).is_absolute():
        raise HTTPException(422, detail={"error": "unknown_champion",
                                        "message": f"no such checkpoint: {body.champion}"})
    try:
        manifest = pipe.run(
            st, champion_path=body.champion, reviewer=body.reviewer,
            rationale=body.rationale, train_steps=body.steps, train_lr=body.lr,
            train_seed=body.seed, train_tag=body.tag,
            generation_check=body.generation_check)
    except Exception as exc:
        raise HTTPException(500, detail={"error": "pipeline_failed",
                                        "message": str(exc)}) from exc
    ch = manifest.get("challenger") or {}
    summary = {
        "status": manifest.get("status"),
        "gate_sequence": manifest.get("gate_sequence"),
        "gates_passed": sum(1 for s in manifest.get("stages", []) if s.get("passed")),
        "gates_total": len(manifest.get("stages", [])),
        "deployed": manifest.get("status") == "deployed",
        "holdout_parent_bits": ch.get("holdout_parent_bits"),
        "holdout_candidate_bits": ch.get("holdout_candidate_bits"),
        "improvement_bits": ch.get("improvement_bits"),
        "holdout_tokens": ch.get("holdout_tokens"),
        "candidate_path": ch.get("candidate_path"),
        "stopped_because": _first_failure(manifest),
    }
    return {"requested_by": user.get("username"), "summary": summary,
            "manifest": manifest,
            "meaning": ("'deployed' here means a deployment record was written after a "
                        "named reviewer approved a measured improvement. It does not "
                        "mean the model is better at tasks the holdout does not test.")}


# ------------------------------------------------------------------ M20: tools (§6)
class ToolCall(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    args: dict = Field(default_factory=dict)


@router.get("/tools")
def tools_status():
    """What tools exist, what they need, and what is deliberately unavailable.

    Unauthenticated: it exposes capability, not data, and a user deciding whether to
    trust the product needs this before they sign in.
    """
    from . import tools as T
    return T.status()


@router.get("/tools/{name}")
def tool_describe(name: str):
    from . import tools as T
    try:
        return T.get(name).describe()
    except T.ToolError as exc:
        raise HTTPException(404, detail={"error": exc.code, "message": str(exc)}) from exc


@router.post("/tools/call", dependencies=[Depends(_limit_general)])
def tool_call(body: ToolCall, authorization: str | None = Header(None)):
    """Execute one tool as the authenticated principal.

    Authorisation goes through the same capability model as the rest of the API: the
    tool's declared capability is checked against the caller's real grants, so a viewer
    cannot run code because a tool exists.
    """
    from . import tools as T
    from skyla.api.app import _resolve_user
    from skyla.auth import AuthService

    user, scopes = _resolve_user(authorization)
    result = T.run_tool(
        body.name, body.args, principal=user,
        # has_capability is a static method on AuthService, not a module function.
        # Calling it as skyla.auth.has_capability raised AttributeError, which the tool
        # layer correctly wrapped as internal_error -- but a 500 on every tool call is
        # indistinguishable from a broken tool, so it is fixed at the call site.
        has_capability=lambda cap: AuthService.has_capability(user, cap, scopes))
    payload = result.as_dict()
    payload["requested_by"] = user.get("username")
    if not result.ok:
        # 403 for permission, 422 for bad input, 500 for an internal failure: a caller
        # needs to be able to tell "I may not" from "I asked wrong".
        status = {"unauthorised": 403, "unknown_tool": 404}.get(
            result.code or "", 422 if result.code in
            {"invalid_input", "not_found"} else 500)
        raise HTTPException(status, detail=payload)
    return payload
