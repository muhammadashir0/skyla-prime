/* SKYLA assistant — vanilla JS, no build step, no dependencies.
 *
 * Honesty rules implemented here:
 *  - Streaming text is appended only as real `token` events arrive from
 *    /api/m17/chats/{id}/messages. Nothing is prewritten or animated from a
 *    canned string; a failed request shows an error block instead.
 *  - If the model is unavailable, the composer stays enabled but sending shows a
 *    refusal. We never render substitute text as if the model produced it.
 *  - The capability banner states the limitation permanently, not on failure.
 */
"use strict";

const $ = (s, r = document) => r.querySelector(s);
/* Remove all children without parsing HTML. Used everywhere a container is reset. */
const clear = (node) => { while (node.firstChild) node.removeChild(node.firstChild); return node; };
const el = (tag, cls, text) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
};

const state = {
  token: sessionStorage.getItem("skyla_token") || "",
  user: JSON.parse(sessionStorage.getItem("skyla_user") || "null"),
  chatId: null,
  chatTitle: "New chat",
  messages: [],
  streaming: false,
  controller: null,
  model: { state: "checking" },
  consent: { store: true, memory: false, training: false },
};

/* ---------------------------------------------------------------- transport */
async function api(path, opts = {}) {
  const res = await fetch(path, {
    ...opts,
    headers: {
      "Content-Type": "application/json",
      Authorization: "Bearer " + state.token,
      ...(opts.headers || {}),
    },
  });
  if (res.status === 401) { signOut(); throw new Error("Session expired"); }
  const data = res.headers.get("content-type")?.includes("json")
    ? await res.json() : await res.text();
  if (!res.ok) {
    const d = data?.detail ?? data;
    const msg = typeof d === "string" ? d : (d?.message || JSON.stringify(d));
    const e = new Error(msg);
    e.payload = d;
    e.status = res.status;
    throw e;
  }
  return data;
}

/* --------------------------------------------------------------------- toast */
let toastTimer = null;
function toast(msg, bad = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = bad ? "bad" : "";
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), bad ? 6000 : 3000);
}

/* --------------------------------------------------------------------- login */
function signInScreen() {
  const dv = $("#modal-body");
  $("#modal-title").textContent = "Sign in to SKYLA";
  while (dv.firstChild) dv.removeChild(dv.firstChild);
  const form = el("form");
  // Static markup built as nodes. Nothing here is interpolated, so no escaping question
  // arises and there is no HTML parsing step to subvert.
  const mkField = (labelText, id, type) => {
    const row = el("div", "row");
    const grow = el("div", "grow");
    grow.appendChild(el("label", "sub", labelText));
    const inp = document.createElement("input");
    inp.id = id;
    if (type) inp.type = type;
    inp.required = true;
    inp.style.cssText = "width:100%;padding:8px;border-radius:8px;" +
      "border:1px solid var(--line);background:var(--panel-2)";
    grow.appendChild(inp);
    row.appendChild(grow);
    return row;
  };
  form.appendChild(mkField("Username", "lg-user"));
  form.appendChild(mkField("Password", "lg-pass", "password"));
  const errBox = el("div", "err");
  errBox.id = "lg-err";
  form.appendChild(errBox);
  const submit = el("button", "btn primary", "Sign in");
  submit.style.marginTop = "8px";
  form.appendChild(submit);
  form.onsubmit = async (ev) => {
    ev.preventDefault();
    try {
      const r = await fetch("/api/auth/login", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          username: $("#lg-user").value, password: $("#lg-pass").value }),
      });
      if (!r.ok) throw new Error("Invalid credentials");
      const d = await r.json();
      state.token = d.token; state.user = d.user;
      sessionStorage.setItem("skyla_token", d.token);
      sessionStorage.setItem("skyla_user", JSON.stringify(d.user));
      closeModal();
      boot();
    } catch (e) {
      $("#lg-err").textContent = e.message;
    }
  };
  dv.appendChild(form);
  openModal("Sign in to SKYLA");
}

function signOut() {
  state.token = ""; state.user = null;
  sessionStorage.removeItem("skyla_token");
  sessionStorage.removeItem("skyla_user");
  location.reload();
}

/* ---------------------------------------------------------------------- boot */
async function boot() {
  if (!state.token) { signInScreen(); return; }
  await loadStatus();
  await loadChats();
  render();
}

async function loadStatus() {
  try {
    const s = await api("/api/m17/status");
    state.model = s;
    const pill = $("#model-pill");
    pill.className = "pill " + (s.state === "ready" ? "ok" : "bad");
    if (s.state === "ready") {
      const m = s.model;
      pill.textContent = `${m.parameters.toLocaleString()} params · ${m.n_layer}L · ctx ${m.ctx}`;
      pill.title = `Verified checkpoint ${m.weights_sha256}\n${m.limitations}`;
    } else {
      pill.textContent = "model unavailable";
      pill.title = s.model?.error || "no checkpoint";
    }
    const banner = $("#capability-banner");
    if (s.state === "ready") {
      banner.hidden = false;
      banner.className = "banner";
      banner.textContent = "Limited research alpha — SKYLA is a small model trained "
        + "from scratch on a tiny English corpus. It produces locally plausible "
        + "word sequences, not reliable facts, arithmetic, or reasoning. Verify "
        + "anything you rely on.";
    } else {
      banner.hidden = false;
      banner.className = "banner bad";
      banner.textContent = "The native SKYLA checkpoint is unavailable. "
        + "Generation is refused rather than replaced by another model. "
        + (s.model?.error || "");
    }
  } catch (e) {
    const pill = $("#model-pill");
    pill.className = "pill bad"; pill.textContent = "status failed";
  }
}

async function loadChats(q = "") {
  try {
    const d = await api("/api/m17/chats?q=" + encodeURIComponent(q));
    const list = $("#chat-list");
    clear(list);
    if (!d.conversations.length) {
      list.appendChild(el("div", "chat-item", q ? "No matches" : "No conversations yet"));
      return;
    }
    for (const c of d.conversations) {
      const b = el("button", "chat-item" + (c.id === state.chatId ? " active" : ""));
      b.appendChild(el("span", "t", c.title));
      const when = new Date(c.updated_at * 1000);
      b.appendChild(el("span", "m",
        `${c.message_count} msg · ${when.toLocaleDateString()} ${when.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`));
      b.onclick = () => openChat(c.id);
      list.appendChild(b);
    }
  } catch (e) { toast("Could not load conversations: " + e.message, true); }
}

/* --------------------------------------------------------------- chat render */
async function openChat(id) {
  try {
    const d = await api("/api/m17/chats/" + id);
    state.chatId = id;
    state.chatTitle = d.conversation.title;
    state.messages = d.messages;
    state.consent = d.conversation.consent;
    $("#chat-title").textContent = state.chatTitle;
    $("#rename-chat").hidden = false;
    $("#delete-chat").hidden = false;
    $("#use-memory").checked = !!state.consent.memory;
    render();
    await loadChats($("#chat-search").value);
    closeSidebar();
  } catch (e) { toast(e.message, true); }
}

async function newChat() {
  try {
    const c = await api("/api/m17/chat", {
      method: "POST", body: JSON.stringify({ title: "New chat" }) });
    state.chatId = c.id;
    state.chatTitle = c.title;
    state.messages = [];
    state.consent = c.consent || { store: true, memory: false, training: false };
    $("#chat-title").textContent = c.title;
    $("#rename-chat").hidden = false;
    $("#delete-chat").hidden = false;
    render();
    await loadChats();
    $("#prompt").focus();
  } catch (e) { toast(e.message, true); }
}

function render() {
  const box = $("#messages");
  clear(box);
  if (!state.chatId) {
    const e = el("div", "empty");
    const inner = el("div");
    inner.appendChild(el("h2", "", "SKYLA assistant"));
    const p1 = el("p");
    if (state.model.state === "ready") {
      p1.appendChild(document.createTextNode(
        "A local model trained from random initialisation on this project's own corpus."));
    } else {
      p1.appendChild(el("span", "warn", "The native model is not loaded."));
    }
    inner.appendChild(p1);
    inner.appendChild(el("p", "", "Start a conversation to see what it can and cannot do. " +
      "Nothing is shared with any external AI service."));
    e.appendChild(inner);
    box.appendChild(e);
    return;
  }
  if (!state.messages.length) {
    const e = el("div", "empty");
    const inner = el("div");
    inner.appendChild(el("h2", "", "New conversation"));
    inner.appendChild(el("p", "", "Responses are generated by SKYLA's own checkpoint on " +
      "this machine."));
    e.appendChild(inner);
    box.appendChild(e);
    return;
  }
  for (const m of state.messages) box.appendChild(messageNode(m));
  box.scrollTop = box.scrollHeight;
}

function messageNode(m, streaming = false) {
  const wrap = el("div", `msg ${m.role}` + (streaming ? " streaming" : ""));
  wrap.dataset.id = m.id || "";
  wrap.appendChild(el("div", "avatar", m.role === "user" ? "You" : "S"));
  const bubble = el("div", "bubble");
  const text = el("div", "text");
  // Assistant output is model text and is rendered as markdown; user text stays literal
  // so a pasted code block is never reinterpreted as the user's own formatting.
  if (m.role === "assistant" && typeof SKYLA_MD !== "undefined") {
    SKYLA_MD.renderInto(text, m.content);
  } else {
    text.textContent = m.content;
  }
  bubble.appendChild(text);

  const acts = el("div", "msg-actions");
  const copy = el("button", "act", "Copy");
  copy.onclick = () => {
    navigator.clipboard.writeText(m.content)
      .then(() => toast("Copied"))
      .catch(() => toast("Copy failed", true));
  };
  acts.appendChild(copy);

  if (m.role === "user" && !streaming) {
    const edit = el("button", "act", "Edit");
    edit.onclick = () => editMessage(m);
    acts.appendChild(edit);
  }
  if (m.role === "assistant" && !streaming) {
    const regen = el("button", "act", "Regenerate");
    regen.onclick = () => regenerate();
    acts.appendChild(regen);
    for (const [val, label] of [["up", "👍"], ["down", "👎"]]) {
      const b = el("button", "act", label);
      b.title = val === "up" ? "Good response (preference signal)" : "Poor response";
      b.onclick = () => sendFeedback(m.id, val, b);
      acts.appendChild(b);
    }
  }
  bubble.appendChild(acts);

  if (m.telemetry && m.role === "assistant") {
    const t = m.telemetry;
    const meta = el("div", "meta");
    meta.appendChild(el("span", "", `${t.generated_tokens || 0} tok`));
    if (t.tokens_per_second) meta.appendChild(el("span", "", `${t.tokens_per_second} tok/s`));
    if (t.stop_reason) meta.appendChild(el("span", "", t.stop_reason));
    if (t.dropped_context_tokens) {
      const w = el("span", "bad", `${t.dropped_context_tokens} prompt tokens dropped (context limit)`);
      w.title = "The prompt exceeded the model's context window and was truncated from the left.";
      meta.appendChild(w);
    }
    if (t.replacement_chars) {
      meta.appendChild(el("span", "bad", `${t.replacement_chars} undecodable bytes`));
    }
    bubble.appendChild(meta);
  }
  wrap.appendChild(bubble);
  return wrap;
}

/* ----------------------------------------------------------------- streaming */
async function send(text) {
  if (!state.chatId) await newChat();
  if (state.streaming) return;
  const content = (text ?? $("#prompt").value).trim();
  if (!content) return;

  state.streaming = true;
  $("#prompt").value = "";
  autoGrow();
  $("#send").disabled = true;
  $("#stop-row").hidden = false;
  state.controller = new AbortController();

  // optimistic user bubble; replaced by server truth on completion
  const userNode = messageNode({ role: "user", content });
  const streamNode = messageNode({ role: "assistant", content: "" }, true);
  const box = $("#messages");
  if (box.querySelector(".empty")) clear(box);
  box.appendChild(userNode);
  box.appendChild(streamNode);
  box.scrollTop = box.scrollHeight;
  const textEl = streamNode.querySelector(".text");
  let acc = "";
  let gotDone = false;

  try {
    const res = await fetch(`/api/m17/chats/${state.chatId}/messages`, {
      method: "POST",
      headers: { "Content-Type": "application/json",
                 Authorization: "Bearer " + state.token },
      body: JSON.stringify({
        content,
        temperature: parseFloat($("#temperature").value) || 0.8,
        include_memory: $("#use-memory").checked,
      }),
      signal: state.controller.signal,
    });

    if (!res.ok) {
      const d = await res.json().catch(() => ({}));
      const msg = d?.detail?.message || d?.detail || "Request failed";
      throw Object.assign(new Error(msg), { status: res.status });
    }

    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      const parts = buf.split("\n\n");
      buf = parts.pop();
      for (const chunk of parts) {
        let ev = "message", data = "";
        for (const line of chunk.split("\n")) {
          if (line.startsWith("event: ")) ev = line.slice(7).trim();
          else if (line.startsWith("data: ")) data += line.slice(6);
        }
        if (!data) continue;
        const payload = JSON.parse(data);
        if (ev === "token") {
          acc += payload.delta;
          // Re-render the accumulating text as markdown on every chunk. Re-parsing the
          // whole buffer is intentional: markdown is not prefix-stable (an unclosed ```
          // opens a fence), so an incremental DOM patch would show incorrect structure
          // mid-stream. At <=256 tokens per response the cost is negligible.
          if (typeof SKYLA_MD !== "undefined") SKYLA_MD.renderInto(textEl, acc);
          else textEl.textContent = acc;
          box.scrollTop = box.scrollHeight;
        } else if (ev === "error") {
          throw new Error(payload.message);
        } else if (ev === "done") {
          gotDone = true;
          if (typeof SKYLA_MD !== "undefined") SKYLA_MD.renderInto(textEl, payload.text);
          else textEl.textContent = payload.text;
          streamNode.classList.remove("streaming");
          streamNode.dataset.id = payload.message_id;
          acc = payload.text;
        } else if (ev === "start" && payload.memory_used?.length) {
          toast("Using remembered context: " + payload.memory_used.join("; "));
        }
      }
    }
    if (!gotDone) throw new Error("stream ended before completion");
    await openChat(state.chatId);
  } catch (e) {
    streamNode.classList.remove("streaming");
    if (e.name === "AbortError") {
      const stoppedEl = streamNode.querySelector(".text");
      clear(stoppedEl);
      if (acc) {
        if (typeof SKYLA_MD !== "undefined") SKYLA_MD.renderInto(stoppedEl, acc);
        else stoppedEl.textContent = acc;
      } else {
        stoppedEl.textContent = "(stopped)";
      }
      toast("Generation stopped");
      await openChat(state.chatId);
      if (acc) {
        try {
          await api(`/api/m17/chats/${state.chatId}/messages`, { method: "POST",
            body: JSON.stringify({ content: "" }) });
        } catch (_) { /* saving a partial turn is handled server-side on done */ }
      }
    } else {
      // An explicit failure block: never substitute text.
      textEl.textContent = "";
      const err = el("div", "err",
        (e.status === 503 ? "SKYLA's native model is unavailable. " : "Generation failed. ")
        + e.message);
      streamNode.querySelector(".bubble").insertBefore(err, textEl);
      toast(e.status === 503 ? "Model unavailable — no substitute was used." : e.message, true);
    }
  } finally {
    state.streaming = false;
    $("#send").disabled = false;
    $("#stop-row").hidden = true;
    state.controller = null;
  }
}

function stop() {
  if (state.controller) state.controller.abort();
}

async function regenerate() {
  if (!state.chatId || state.streaming) return;
  const lastUser = [...state.messages].reverse().find((m) => m.role === "user");
  if (!lastUser) return toast("Nothing to regenerate", true);
  try {
    await api(`/api/m17/chats/${state.chatId}/regenerate`, {
      method: "POST", body: JSON.stringify({ content: lastUser.content }) });
    await openChat(state.chatId);
  } catch (e) { toast(e.message, true); }
}

function editMessage(m) {
  openModal("Edit message", (body) => {
    const ta = el("textarea", "memo");
    ta.value = m.content;
    body.appendChild(ta);
    const btn = el("button", "btn primary", "Save and resubmit");
    btn.style.marginTop = "8px";
    btn.onclick = async () => {
      try {
        await api(`/api/m17/messages/${m.id}/edit`, {
          method: "POST", body: JSON.stringify({ content: ta.value }) });
        closeModal();
        await openChat(state.chatId);
      } catch (e) { toast(e.message, true); }
    };
    body.appendChild(btn);
  });
}

async function sendFeedback(mid, rating, btn) {
  try {
    await api(`/api/m17/messages/${mid}/feedback`, {
      method: "POST", body: JSON.stringify({ rating }) });
    btn.classList.add("on");
    toast("Feedback recorded — a preference signal, not proof of correctness.");
  } catch (e) { toast(e.message, true); }
}

/* -------------------------------------------------------------------- panels */
function openModal(title, build) {
  $("#modal-title").textContent = title;
  const body = $("#modal-body");
  clear(body);
  if (build) build(body);
  $("#modal-backdrop").hidden = false;
}
function closeModal() { $("#modal-backdrop").hidden = true; }

function toggleRow(label, sub, checked, onChange) {
  const row = el("div", "row");
  const g = el("div", "grow");
  g.appendChild(el("div", "", label));
  if (sub) g.appendChild(el("div", "sub", sub));
  row.appendChild(g);
  const sw = el("label", "switch");
  const inp = el("input"); inp.type = "checkbox"; inp.checked = checked;
  inp.onchange = () => onChange(inp.checked);
  sw.appendChild(inp); sw.appendChild(el("span"));
  row.appendChild(sw);
  return row;
}

function settingsPanel() {
  openModal("Settings and permissions", (body) => {
    body.appendChild(el("h3", "", "This conversation"));
    body.appendChild(toggleRow("Save this conversation",
      "Lets you reopen it later. Separate from training.", state.consent.store,
      (v) => setConsent({ store: v })));
    body.appendChild(toggleRow("Use and store personal memory",
      "Facts you save may be used when relevant to a request.", state.consent.memory,
      (v) => setConsent({ memory: v })));
    body.appendChild(toggleRow("Allow use for model training",
      "Opt-in only. Content enters a future dataset after human review.",
      state.consent.training, (v) => setConsent({ training: v })));
    const w = el("button", "btn danger", "Withdraw from future training datasets");
    w.style.marginTop = "10px";
    w.onclick = withdrawTraining;
    body.appendChild(w);
    body.appendChild(el("p", "hint",
      "These three permissions are independent. Saving a conversation never opts "
      + "it into training, and you can use SKYLA with training participation off."));

    body.appendChild(el("h3", "", "Model"));
    const m = state.model.model || {};
    body.appendChild(el("p", "hint",
      state.model.state === "ready"
        ? `${m.parameters?.toLocaleString()} parameters, ${m.n_layer} layers, `
          + `context ${m.ctx}, vocabulary ${m.vocab_size}. Checkpoint verified by `
          + `SHA-256: ${m.weights_sha256?.slice(0, 32)}…`
        : "No checkpoint loaded: " + (m.error || "unknown")));
    body.appendChild(el("p", "hint", m.limitations || ""));
  });
}

async function setConsent(flags) {
  if (!state.chatId) return toast("Start a conversation first", true);
  try {
    const d = await api(`/api/m17/chats/${state.chatId}/consent`, {
      method: "PUT", body: JSON.stringify(flags) });
    state.consent = d.consent;
    $("#use-memory").checked = !!d.consent.memory;
    toast("Permissions updated");
    if (Object.keys(flags)[0] === "memory") await openChat(state.chatId);
    else settingsPanel();
  } catch (e) { toast(e.message, true); }
}

async function withdrawTraining() {
  if (!state.chatId) return;
  try {
    const d = await api(`/api/m17/chats/${state.chatId}/withdraw-training`,
      { method: "POST" });
    toast(d.already_frozen_into?.length
      ? "Withdrawn from future datasets. Already in: " + d.already_frozen_into.join(", ")
      : "Withdrawn from future training datasets.");
    state.consent.training = false;
    settingsPanel();
  } catch (e) { toast(e.message, true); }
}

async function memoryPanel() {
  openModal("Personal memory", async (body) => {
    body.appendChild(el("p", "hint",
      "Memory is yours alone, used only when relevant, and never created "
      + "automatically from sensitive content."));
    const add = el("div", "row");
    const ta = el("textarea", "memo");
    ta.placeholder = "Something SKYLA should remember, e.g. “I prefer concise answers.”";
    add.appendChild(ta);
    body.appendChild(add);
    const save = el("button", "btn primary", "Save memory");
    save.onclick = async () => {
      if (!ta.value.trim()) return;
      try {
        await api("/api/m17/memory", { method: "POST",
          body: JSON.stringify({ text: ta.value.trim() }) });
        toast("Saved"); memoryPanel();
      } catch (e) { toast(e.message, true); }
    };
    body.appendChild(save);

    const ex = el("button", "btn", "Export all");
    ex.style.marginLeft = "6px";
    ex.onclick = async () => {
      try {
        const d = await api("/api/m17/memory/export");
        const blob = new Blob([JSON.stringify(d, null, 2)], { type: "application/json" });
        const a = el("a"); a.href = URL.createObjectURL(blob);
        a.download = "skyla-memory.json"; a.click();
      } catch (e) { toast(e.message, true); }
    };
    body.appendChild(ex);

    const purge = el("button", "btn danger", "Delete all");
    purge.style.marginLeft = "6px";
    purge.onclick = async () => {
      if (!confirm("Delete every stored memory? This cannot be undone.")) return;
      try {
        const d = await api("/api/m17/memory", { method: "DELETE" });
        toast(`Deleted ${d.purged} memories`); memoryPanel();
      } catch (e) { toast(e.message, true); }
    };
    body.appendChild(purge);

    body.appendChild(el("h3", "", "Stored"));
    try {
      const d = await api("/api/m17/memory");
      if (!d.memories.length) { body.appendChild(el("p", "hint", "Nothing stored yet.")); return; }
      for (const m of d.memories) {
        const row = el("div", "row");
        const g = el("div", "grow");
        g.appendChild(el("div", "", m.text));
        g.appendChild(el("div", "sub", new Date(m.created_at * 1000).toLocaleString()
          + (m.enabled ? "" : " · disabled")));
        row.appendChild(g);
        const sw = el("label", "switch");
        const inp = el("input"); inp.type = "checkbox"; inp.checked = !!m.enabled;
        inp.onchange = async () => {
          await api(`/api/m17/memory/${m.id}`, { method: "PATCH",
            body: JSON.stringify({ enabled: inp.checked }) });
          toast(inp.checked ? "Enabled" : "Disabled");
        };
        sw.appendChild(inp); sw.appendChild(el("span"));
        row.appendChild(sw);
        const del = el("button", "btn danger", "Delete");
        del.onclick = async () => {
          await api(`/api/m17/memory/${m.id}`, { method: "DELETE" });
          toast("Deleted"); memoryPanel();
        };
        row.appendChild(del);
        body.appendChild(row);
      }
    } catch (e) { body.appendChild(el("div", "err", e.message)); }
  });
}

async function arenaPanel() {
  openModal("Preference arena", async (body) => {
    body.appendChild(el("p", "hint",
      "Both responses come from the same SKYLA checkpoint decoded with different "
      + "settings. This collects preferences between configurations — it is not a "
      + "comparison between different models."));
    const ta = el("textarea", "memo");
    ta.placeholder = "Prompt for the battle…";
    body.appendChild(ta);
    const go = el("button", "btn primary", "Generate battle");
    go.style.marginTop = "8px";
    body.appendChild(go);
    const out = el("div");
    body.appendChild(out);

    go.onclick = async () => {
      const prompt = ta.value.trim();
      if (!prompt) return;
      clear(out);
      out.appendChild(el("p", "hint", "Generating two real decodes…"));
      try {
        const b = await api("/api/m17/arena/battle", { method: "POST",
          body: JSON.stringify({ prompt }) });
        clear(out);
        const grid = el("div", "battle");
        for (const s of ["A", "B"]) {
          const side = el("div", "side");
          side.appendChild(el("h4", "", "Response " + s));
          side.appendChild(el("div", "t", b.sides[s].text));
          grid.appendChild(side);
        }
        out.appendChild(grid);
        const votes = el("div", "vote-row");
        for (const [v, label] of [["a", "A better"], ["b", "B better"],
                                  ["tie", "Tie"], ["both_poor", "Both poor"]]) {
          const btn = el("button", "btn", label);
          btn.onclick = async () => {
            try {
              const r = await api(`/api/m17/arena/battle/${b.battle_id}/vote`,
                { method: "POST", body: JSON.stringify({ outcome: v }) });
              toast("Vote recorded — weights are only updated offline.");
              clear(out);
              out.appendChild(el("p", "hint",
                `You chose: ${label}. This was configuration A=${r.reveals_identities.A} `
                + `vs B=${r.reveals_identities.B}.`));
            } catch (e) { toast(e.message, true); }
          };
          votes.appendChild(btn);
        }
        out.appendChild(votes);
        out.appendChild(el("p", "hint", b.note));
      } catch (e) {
        clear(out);
        out.appendChild(el("div", "err", e.message));
      }
    };

    body.appendChild(el("h3", "", "Standings"));
    try {
      const s = await api("/api/m17/arena/standings");
      body.appendChild(el("p", "hint",
        `${s.total_battles} battles (${s.decisive_battles} decisive, `
        + `${s.outcome_counts.tie} ties, ${s.outcome_counts.both_poor} both-poor).`));
      if (s.credible && s.ranking) {
        const t = el("table", "rank-table");
        const hrow = el("tr");
        for (const h of ["#", "Configuration", "Score", "95% CI"]) {
          hrow.appendChild(el("th", "", h));
        }
        t.appendChild(hrow);
        for (const r of s.ranking) {
          const tr = el("tr");
          // Server-supplied strings go through textContent via el(), never into markup.
          tr.appendChild(el("td", "", String(r.rank)));
          tr.appendChild(el("td", "", String(r.variant)));
          tr.appendChild(el("td", "", Number(r.score).toFixed(3)));
          tr.appendChild(el("td", "",
            `[${Number(r.ci95[0]).toFixed(3)}, ${Number(r.ci95[1]).toFixed(3)}]`));
          t.appendChild(tr);
        }
        body.appendChild(t);
        body.appendChild(el("p", "hint", s.note));
      } else {
        const p = el("div", "row");
        const grow = el("div", "grow");
        grow.appendChild(el("div", "", "No leaderboard yet"));
        grow.appendChild(el("div", "sub",
          s.reason || "Collecting credible comparisons."));
        p.appendChild(grow);
        body.appendChild(p);
      }
    } catch (e) { body.appendChild(el("div", "err", e.message)); }
  });
}

/* ------------------------------------------------------------------ composer */
function autoGrow() {
  const p = $("#prompt");
  p.style.height = "auto";
  p.style.height = Math.min(p.scrollHeight, 180) + "px";
}

function closeSidebar() { $("#sidebar").classList.remove("open"); }

/* ------------------------------------------------------------------- wiring */
$("#composer").onsubmit = (e) => { e.preventDefault(); send(); };
$("#prompt").addEventListener("input", () => {
  autoGrow();
  $("#char-count").textContent = `${$("#prompt").value.length} / 4000`;
});
$("#prompt").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
});
$("#stop-btn").onclick = stop;
$("#new-chat").onclick = newChat;
$("#menu-toggle").onclick = () => $("#sidebar").classList.toggle("open");
$("#chat-search").addEventListener("input", (e) => loadChats(e.target.value));
$("#open-settings").onclick = settingsPanel;
$("#open-memory").onclick = memoryPanel;
$("#open-arena").onclick = arenaPanel;
$("#logout").onclick = signOut;
$("#modal-close").onclick = closeModal;
$("#modal-backdrop").addEventListener("click", (e) => {
  if (e.target.id === "modal-backdrop") closeModal();
});
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeModal(); });

$("#rename-chat").onclick = () => {
  if (!state.chatId) return;
  openModal("Rename conversation", (body) => {
    const inp = el("input");
    inp.value = state.chatTitle;
    inp.style.cssText = "width:100%;padding:9px;border-radius:9px;border:1px solid var(--line);background:var(--panel-2)";
    body.appendChild(inp);
    const btn = el("button", "btn primary", "Save");
    btn.style.marginTop = "8px";
    btn.onclick = async () => {
      try {
        await api("/api/m17/chats/" + state.chatId, { method: "PATCH",
          body: JSON.stringify({ title: inp.value }) });
        $("#chat-title").textContent = inp.value;
        state.chatTitle = inp.value;
        closeModal(); await loadChats();
      } catch (e) { toast(e.message, true); }
    };
    body.appendChild(btn);
  });
};

$("#delete-chat").onclick = async () => {
  if (!state.chatId || !confirm("Delete this conversation? This cannot be undone.")) return;
  try {
    await api("/api/m17/chats/" + state.chatId, { method: "DELETE" });
    state.chatId = null; state.messages = [];
    $("#chat-title").textContent = "New chat";
    $("#rename-chat").hidden = true; $("#delete-chat").hidden = true;
    await loadChats(); render(); toast("Deleted");
  } catch (e) { toast(e.message, true); }
};

boot();
