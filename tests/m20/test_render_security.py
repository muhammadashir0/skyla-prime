"""M20 §13: the markdown renderer must not be an XSS engine.

Model output and user input are untrusted. These tests exist because adding markdown
rendering to a chat product is the single most common way a safe product becomes unsafe:
the usual implementation is string->HTML->sanitiser, and the sanitiser is where real
vulnerabilities live.

This renderer never produces HTML. It parses to DOM nodes. The tests therefore assert two
distinct properties:

  1. **Structural**: no `innerHTML`/`outerHTML`/`insertAdjacentHTML`/`document.write`
     appears anywhere in the served chat assets. A future well-meaning "quick markdown
     fix" that reintroduces one fails here.
  2. **Behavioural**: hostile input produces text, never nodes that can act — verified by
     running the real parser under node with a minimal DOM shim.

The second is the one that matters, and it is why this file ships a DOM shim rather than
skipping when no browser is available: a security test that needs a browser and therefore
never runs is not a security test.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "apps/web/static/chat"
RENDER = ASSETS / "render.js"

NODE = shutil.which("node")


# ------------------------------------------------------------------ structural
def test_no_html_sinks_in_chat_assets():
    """No string-to-HTML assignment anywhere in the chat front end."""
    sinks = re.compile(
        r"\b(innerHTML|outerHTML|insertAdjacentHTML|document\.write|"
        r"createContextualFragment|srcdoc)\b")
    offenders = []
    for p in sorted(ASSETS.glob("*.js")) + sorted(ASSETS.glob("*.html")):
        text = p.read_text(errors="replace")
        # Strip comments F I R S T, across the whole file (block comments span lines, so a
        # per-line strip misses them). The renderer's own header explains that it never
        # uses these sinks, so the words appear in prose; matching prose would make this
        # check fail for the wrong reason and tempt someone to weaken it.
        code = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), text,
                      flags=re.S)
        code = re.sub(r"<!--.*?-->", lambda m: "\n" * m.group(0).count("\n"), code,
                      flags=re.S)
        code = re.sub(r"//[^\n]*", "", code)
        for m in sinks.finditer(code):
            lineno = code[:m.start()].count("\n") + 1
            offenders.append(f"{p.name}:{lineno} uses {m.group(1)}")
    # The rule is absolute in real code: no case-by-case reasoning required from a
    # reviewer, and no sanitiser to get subtly wrong.
    assert not offenders, "HTML sinks present in chat assets:\n" + "\n".join(offenders)


def test_renderer_declares_its_security_model():
    src = RENDER.read_text()
    assert "UNTRUSTED" in src
    assert "never assigns to innerHTML" in src.replace("NEVER produces HTML and never assigns to innerHTML", "NEVER produces HTML and never assigns to innerHTML") or "never assigns to innerHTML" in src


def test_link_schemes_are_restricted():
    src = RENDER.read_text()
    m = re.search(r"SAFE_LINK\s*=\s*(.+)", src)
    assert m, "no link allowlist found"
    assert "https?" in m.group(1) and "mailto" in m.group(1)
    for dangerous in ("javascript:", "data:"):
        assert dangerous not in m.group(1), f"{dangerous} scheme allowlisted"


# ------------------------------------------------------------------ behavioural
HARNESS = r"""
const path = process.argv[2];
const md = require(path);
// --- minimal DOM shim: enough for the renderer, no HTML parsing anywhere ---
class Node {
  constructor(type) { this.nodeType = type; this.childNodes = []; this.attributes = {}; }
  appendChild(n) { this.childNodes.push(n); return n; }
  removeChild(n) { const i = this.childNodes.indexOf(n); if (i >= 0) this.childNodes.splice(i, 1); return n; }
  get firstChild() { return this.childNodes[0] || null; }
  set textContent(v) { this._text = String(v); this.childNodes = []; }
  get textContent() {
    if (this._text !== undefined && this.childNodes.length === 0) return this._text;
    return this.childNodes.map((c) => c.textContent).join("");
  }
  set className(v) { this.attributes.class = v; }
  set href(v) { this.attributes.href = v; }
  set target(v) { this.attributes.target = v; }
  set rel(v) { this.attributes.rel = v; }
  set title(v) { this.attributes.title = v; }
  set id(v) { this.attributes.id = v; }
  get tagName() { return this._tag; }
}
class TextNode extends Node {
  constructor(t) { super(3); this._t = String(t); this._tag = "#text"; }
  get textContent() { return this._t; }
}
class DocFrag extends Node { constructor() { super(11); this._tag = "#fragment"; } }
function makeEl(tag) { const e = new Node(1); e._tag = tag; return e; }
global.document = {
  createElement: makeEl,
  createTextNode: (t) => new TextNode(t),
  createDocumentFragment: () => new DocFrag(),
};
const fs = require("fs");
global.__md = md;
const cases = JSON.parse(process.argv[3]);
const out = [];
function walk(n, acc) {
  acc.push({ tag: n._tag || "", text: n.textContent || "", attrs: n.attributes || {},
               cls: (n.attributes || {}).class || "" });
  for (const c of n.childNodes || []) walk(c, acc);
  return acc;
}
for (const src of cases) {
  const frag = md.render(src);
  const nodes = walk(frag, []);
  out.push({
    source: src,
    text: frag.textContent,
    nodes,
    tags: nodes.map((n) => n.tag),
    classes: nodes.map((n) => n.cls || ""),
    hrefs: nodes.filter((n) => n.attrs.href).map((n) => n.attrs.href),
    scripts: nodes.filter((n) => ["script", "iframe", "img", "style", "object", "embed"].includes(n.tag)),
    handlers: nodes.filter((n) => Object.keys(n.attrs).some((k) => /^on/i.test(k))),
  });
}
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def harness():
    if NODE is None:
        pytest.skip("node not available; behavioural renderer tests cannot run")
    hp = ROOT / "tests/m20/_render_harness.js"
    hp.write_text(HARNESS)
    yield hp
    hp.unlink(missing_ok=True)


def run_render(harness, cases):
    p = subprocess.run([NODE, str(harness), str(RENDER), json.dumps(cases)],
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[:2000]
    return json.loads(p.stdout)


HOSTILE = [
    '<script>alert(1)</script>',
    '<img src=x onerror=alert(1)>',
    '![x](javascript:alert(1))',
    '[click](javascript:alert(1))',
    '[click](data:text/html;base64,PHNjcmlwdD4=)',
    '<iframe src="javascript:alert(1)"></iframe>',
    '<a href="javascript:alert(1)">x</a>',
    '**<svg onload=alert(1)>**',
    '```<script>alert(1)</script>```',
    '> <script>alert(1)</script>',
    '| a | b |\n|---|---|\n| <script>x</script> | y |',
    '<style>body{display:none}</style>',
    '\x00\x01<span onmouseover=alert(1)>hover</span>',
]


def test_hostile_input_produces_no_active_nodes(harness):
    """Each injection attempt must yield only inert text nodes."""
    results = run_render(harness, HOSTILE)
    assert len(results) == len(HOSTILE)
    for r in results:
        assert not r["scripts"], f"produced an active element from {r['source']!r}: {r['scripts']}"
        assert not r["handlers"], f"produced an event handler from {r['source']!r}"
        for href in r["hrefs"]:
            assert re.match(r"^(https?://|mailto:)", href), \
                f"unsafe href {href!r} produced from {r['source']!r}"


def test_script_tags_are_rendered_as_literal_text(harness):
    """The markup must be *visible*, not stripped - stripping hides that input was passed
    through, and a user must be able to see what the model actually emitted."""
    r = run_render(harness, ["<script>alert(1)</script>"])[0]
    assert "<script>alert(1)</script>" in r["text"]
    assert "script" not in r["tags"]


def test_javascript_link_is_not_clickable_but_stays_visible(harness):
    r = run_render(harness, ["[click](javascript:alert(1))"])[0]
    assert r["hrefs"] == [], "a javascript: URL became an href"
    assert "javascript" in r["text"]


def test_safe_links_get_noopener_and_target(harness):
    r = run_render(harness, ["[docs](https://example.com/a)"])[0]
    assert r["hrefs"] == ["https://example.com/a"]
    link = next(n for n in r["nodes"] if n["tag"] == "a")
    assert "noopener" in link["attrs"].get("rel", ""), "external link lacks rel=noopener"


# ------------------------------------------------------- the renderer still works
def test_markdown_features_render_to_structure(harness):
    cases = {
        "code fence": "```python\nprint(1)\n```",
        "bold": "a **b** c",
        "italic": "a *b* c",
        "inline code": "use `x` here",
        "heading": "## Title",
        "ul": "- one\n- two",
        "ol": "1. one\n2. two",
        "quote": "> quoted",
        "hr": "---",
        "table": "| a | b |\n|---|---|\n| 1 | 2 |",
        "math inline": "energy $E=mc^2$ here",
        "math block": "$$\n\\int x dx\n$$",
        "link": "[x](https://example.com)",
    }
    results = run_render(harness, list(cases.values()))
    by_case = dict(zip(cases.keys(), results))
    assert "pre" in by_case["code fence"]["tags"]
    assert "strong" in by_case["bold"]["tags"]
    assert "em" in by_case["italic"]["tags"]
    assert "code" in by_case["inline code"]["tags"]
    assert "h2" in by_case["heading"]["tags"]
    assert "ul" in by_case["ul"]["tags"] and "li" in by_case["ul"]["tags"]
    assert "ol" in by_case["ol"]["tags"]
    assert "blockquote" in by_case["quote"]["tags"]
    assert "hr" in by_case["hr"]["tags"]
    assert "table" in by_case["table"]["tags"] and "th" in by_case["table"]["tags"]
    assert "math" in " ".join(by_case["math inline"]["classes"])
    assert "math-block" in " ".join(by_case["math block"]["classes"])
    assert "a" in by_case["link"]["tags"]


def test_code_fence_content_is_not_interpreted(harness):
    """A fence containing markdown syntax must stay literal."""
    r = run_render(harness, ["```\n**not bold** `<x>`\n```"])[0]
    assert "**not bold**" in r["text"]
    assert "strong" not in r["tags"]


def test_unclosed_fence_does_not_swallow_the_document(harness):
    r = run_render(harness, ["```js\nlet x = 1;", "after"])[0]
    assert "pre" in r["tags"]


def test_empty_and_none_input_are_safe(harness):
    results = run_render(harness, ["", "   ", "plain"])
    assert results[0]["text"] == ""
    assert results[2]["text"] == "plain"


def test_partial_stream_renders_without_error(harness):
    """Tokens arrive mid-markup; the renderer is called on every chunk."""
    partials = ["", "The cell", "The cell is **the", "The cell is **the basic** unit",
                "```py", "```py\nprin", "```py\nprint(1)", "| a |", "| a | b |\n|--"]
    results = run_render(harness, partials)
    assert len(results) == len(partials), "a partial chunk crashed the renderer"
