# Getting Started with the SKYLA Assistant

This guide is for someone who wants to use the assistant. It takes about ten
minutes. Administrative setup is in `ADMIN_GUIDE.md`.

---

## What you are about to use

SKYLA is a **small language model trained from scratch** on this project's own
corpus: roughly 3 MB of English biology, algorithms and geometry, plus multilingual
dialogue data. It runs entirely on the machine it is installed on. Nothing is sent
to OpenAI, Google, Anthropic, or any other service, and there is no fallback to one.

What that means in practice:

| It can | It cannot |
|---|---|
| Continue text in a locally plausible way | Answer factual questions reliably |
| Match the style and formatting of its training text | Do arithmetic or multi-step reasoning |
| Run offline, privately, deterministically when temperature is 0 | Write working code, or hold a conversation about a topic it was not trained on |
| Show you exactly what it produced, token by token | Know anything outside its tiny corpus |

The interface states this permanently at the top of the conversation. That is not
disclaimer furniture — it is the honest capability classification, and the model is
labelled **limited research alpha** for that reason.

---

## 1. Open the assistant

The assistant is served by the same application as the operations dashboard:

```
http://<host>:<port>/chat/
```

If you have not used SKYLA before, ask your administrator for a username and
password. Sign-in uses the same credentials as the operations console.

---

## 2. Your first conversation

1. Type a message and press **Enter** (or **Shift+Enter** for a new line).
2. Text appears **as the model produces it**. Each token is a real decode step; the
   counter under the message shows how many were generated and how fast.
3. Press **Stop** if you want to end generation early. The partial text is kept and
   marked as stopped.
4. Use **Copy** to take the text elsewhere, **Regenerate** to try again, and
   👍 / 👎 to record whether you found the response useful.

Above the composer you can set **temperature**. At `0` the output is fully
deterministic: the same prompt always produces the same text. Higher values sample
more widely and produce more variety, and more nonsense.

---

## 3. Finding your conversations

- The left panel lists conversations, newest first, with a message count and
  timestamp.
- **Search** matches both conversation titles and message text.
- **Rename** (pencil) and **Delete** (bin) act on the open conversation.
- Deleting is permanent and removes any training contribution derived from it.

On a narrow screen the panel collapses behind the ☰ button.

---

## 4. Permissions — the three switches

Open **Settings** at the bottom of the left panel. There are three independent
switches. They are separate on purpose, and flipping one never moves another.

| Switch | Default | What it does |
|---|---|---|
| **Save this conversation** | On | Stores this chat so you can reopen it |
| **Use and store personal memory** | Off | Lets SKYLA remember facts you save, and use them when relevant |
| **Allow use for model training** | Off | Allows this conversation to enter a *future* training dataset, after human review |

**Using SKYLA does not enrol you in training.** Saving a conversation and training
on it are different permissions with different defaults, and you can use every
feature with training switched off.

### Withdrawing from training

If you turn training off, or press **Withdraw from future training datasets**, your
conversation is excluded from every dataset built from that moment on. If it had
already been included in a frozen dataset, the response tells you which snapshot it
was in — and says plainly that removing it from a frozen snapshot requires
rebuilding the dataset and is not claimed. We would rather tell you what we cannot
undo than imply it is gone.

---

## 5. Personal memory

Open **Memory**. Memory is a list of statements *you* choose to save, for example
"prefers concise answers" or "working on a biology project".

- SKYLA uses a memory only when your request shares words with it. Unrelated facts
  are not injected into every prompt.
- You can **disable** a memory (kept, not used), **delete** it, **export all** as
  JSON, or **delete all**.
- Nothing is added to memory automatically from a conversation. If SKYLA inferred
  something about you, you would never know; so it does not do that.

---

## 6. The preference arena

Open **Arena**. You give it a prompt and it generates **two real responses** from
the same SKYLA checkpoint using different decoding settings. You then choose
*Response A better*, *Response B better*, *Tie*, or *Both poor*. Identities stay
hidden until you vote.

Two things to know:

1. This compares **settings**, not models. There is only one model.
2. **There is no leaderboard yet.** A ranking built from a handful of votes would be
   noise presented as a result, so the panel says "collecting comparisons" and shows
   how many more are needed. When enough independent votes exist, a ranking appears
   with confidence intervals.

Your vote never changes the model's weights. It is recorded, and any weight update
happens offline, in a versioned candidate, after human review.

---

## 7. When things go wrong

| What you see | What it means | What to do |
|---|---|---|
| "The native SKYLA checkpoint is unavailable" | No model is loaded. Generation is refused rather than replaced. | Ask your administrator to check `SKYLA_M17_CHECKPOINT` |
| "N prompt tokens dropped (context limit)" | Your conversation exceeded the model's context window and the oldest text was dropped | Start a new chat for a fresh context |
| "Generation failed" | The request errored | Retry; if it persists, check the server log |
| Output is repetitive or meaningless | The model is small and this is expected for many prompts | Rephrase using vocabulary from its training domains, or accept the limitation |
| Nothing happens after Send | The engine serves one request at a time | Wait; the second request queues |

---

## 8. What SKYLA does not do

To save you time:

- It does not browse the web or call any external API.
- It does not run code you give it.
- It does not have general knowledge.
- It does not get better because you used it — improvement requires an explicit,
  reviewed training cycle, not conversation.
- It cannot tell you whether its own output is correct. Nothing here should be
  relied on without verification.
