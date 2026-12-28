/* SKYLA — safe renderer for model output.
 *
 * SECURITY MODEL (this is the whole point of the file)
 * ----------------------------------------------------
 * Model output is UNTRUSTED. So is anything a user pastes in. This renderer therefore
 * NEVER produces HTML from a string and never assigns to innerHTML. Every node is built
 * with document.createElement / createTextNode, so a response containing
 * `<img src=x onerror=alert(1)>` is displayed as those literal characters — it cannot
 * execute, and there is no sanitiser to get subtly wrong because HTML is never parsed.
 *
 * That is why markdown support here is a *parser to DOM nodes*, not "regex to HTML
 * string". The usual implementation calls innerHTML and then a sanitizer, and the
 * sanitizer is where real products get XSS. This approach trades a little completeness
 * for the property that a rendering bug can garble text but cannot run code.
 *
 * Supported: fenced code blocks (with language label), inline code, bold, italic,
 * headings, unordered/ordered lists, blockquotes, horizontal rules, pipe tables,
 * links (http/https/mailto only, opened with rel=noopener), display and inline math
 * ($...$ and $$...$$) rendered as styled monospace, and line breaks.
 *
 * Deliberately NOT supported: raw HTML, images, iframes, script, style, and any
 * autolinking that would turn a bare string into a navigation target.
 *
 * Math is rendered as text, not typeset. There is no KaTeX here because adding a
 * third-party renderer for a model that has never emitted a correct formula would be
 * cosmetic. It is labelled honestly in the UI.
 */
"use strict";

const SKYLA_MD = (() => {
  const SAFE_LINK = /^(https?:\/\/|mailto:)/i;

  function text(s) { return document.createTextNode(s); }

  /* ---------------------------------------------------------------- inline */
  // Inline parsing: code spans, bold, italic, links. Order matters; code wins.
  function inline(src, into) {
    let i = 0;
    while (i < src.length) {
      // inline code
      if (src[i] === "`") {
        const end = src.indexOf("`", i + 1);
        if (end > i) {
          const c = document.createElement("code");
          c.textContent = src.slice(i + 1, end);
          into.appendChild(c);
          i = end + 1;
          continue;
        }
      }
      // math $...$
      if (src[i] === "$") {
        const end = src.indexOf("$", i + 1);
        if (end > i + 1) {
          const m = document.createElement("span");
          m.className = "math";
          m.textContent = src.slice(i, end + 1);
          into.appendChild(m);
          i = end + 1;
          continue;
        }
      }
      // bold **...**
      if (src.startsWith("**", i)) {
        const end = src.indexOf("**", i + 2);
        if (end > i + 2) {
          const b = document.createElement("strong");
          inline(src.slice(i + 2, end), b);
          into.appendChild(b);
          i = end + 2;
          continue;
        }
      }
      // bold __...__
      if (src.startsWith("__", i)) {
        const end = src.indexOf("__", i + 2);
        if (end > i + 2) {
          const b = document.createElement("strong");
          inline(src.slice(i + 2, end), b);
          into.appendChild(b);
          i = end + 2;
          continue;
        }
      }
      // italic *...* (require a non-space after the opener)
      if (src[i] === "*" && i + 1 < src.length && src[i + 1] !== " ") {
        const end = src.indexOf("*", i + 1);
        if (end > i + 1) {
          const em = document.createElement("em");
          inline(src.slice(i + 1, end), em);
          into.appendChild(em);
          i = end + 1;
          continue;
        }
      }
      // link [text](url) — scheme-restricted
      if (src[i] === "[") {
        const close = src.indexOf("](", i);
        if (close > i) {
          const end = src.indexOf(")", close);
          if (end > close) {
            const label = src.slice(i + 1, close);
            const href = src.slice(close + 2, end).trim();
            if (SAFE_LINK.test(href)) {
              const a = document.createElement("a");
              a.href = href;
              a.target = "_blank";
              a.rel = "noopener noreferrer nofollow";
              inline(label, a);
              into.appendChild(a);
              i = end + 1;
              continue;
            }
            // Unsafe scheme: render the literal text. Never make it clickable.
            into.appendChild(text(src.slice(i, end + 1)));
            i = end + 1;
            continue;
          }
        }
      }
      // plain run up to the next special character
      let j = i;
      while (j < src.length && !"`$*_[".includes(src[j])) j++;
      if (j === i) j = i + 1;
      into.appendChild(text(src.slice(i, j)));
      i = j;
    }
    return into;
  }

  /* ----------------------------------------------------------------- block */
  function render(source) {
    const lines = String(source == null ? "" : source).split("\n");
    const root = document.createDocumentFragment();
    let i = 0;

    const flushPara = (buf) => {
      if (!buf.length) return;
      const p = document.createElement("p");
      buf.forEach((line, k) => {
        if (k) p.appendChild(document.createElement("br"));
        inline(line, p);
      });
      root.appendChild(p);
      buf.length = 0;
    };

    let para = [];

    while (i < lines.length) {
      const line = lines[i];

      // fenced code block
      const fence = line.match(/^\s*```(\w*)\s*$/);
      if (fence) {
        flushPara(para);
        const lang = fence[1] || "";
        const body = [];
        i++;
        while (i < lines.length && !/^\s*```\s*$/.test(lines[i])) {
          body.push(lines[i]);
          i++;
        }
        i++; // closing fence
        const pre = document.createElement("pre");
        if (lang) {
          const tag = document.createElement("span");
          tag.className = "lang";
          tag.textContent = lang;
          pre.appendChild(tag);
        }
        const code = document.createElement("code");
        code.textContent = body.join("\n");
        pre.appendChild(code);
        root.appendChild(pre);
        continue;
      }

      // display math $$...$$ on its own line
      if (/^\s*\$\$/.test(line)) {
        flushPara(para);
        const buf = [line];
        const closesOnSameLine = line.trim().length > 4 &&
          line.trim().endsWith("$$") && line.trim().indexOf("$$", 2) !== -1;
        if (!closesOnSameLine) {
          i++;
          while (i < lines.length) {
            buf.push(lines[i]);
            if (/\$\$\s*$/.test(lines[i])) break;
            i++;
          }
        }
        i++;
        const div = document.createElement("div");
        div.className = "math-block";
        div.textContent = buf.join("\n");
        root.appendChild(div);
        continue;
      }

      // heading
      const h = line.match(/^(#{1,6})\s+(.*)$/);
      if (h) {
        flushPara(para);
        const hn = document.createElement("h" + h[1].length);
        inline(h[2], hn);
        root.appendChild(hn);
        i++;
        continue;
      }

      // horizontal rule
      if (/^\s*([-*_])\1{2,}\s*$/.test(line)) {
        flushPara(para);
        root.appendChild(document.createElement("hr"));
        i++;
        continue;
      }

      // table: a pipe row followed by a separator row
      if (line.includes("|") && i + 1 < lines.length &&
          /^\s*\|?[\s:-]*\|[\s:|-]*$/.test(lines[i + 1]) && lines[i + 1].includes("-")) {
        flushPara(para);
        const split = (r) => r.replace(/^\s*\|/, "").replace(/\|\s*$/, "").split("|")
          .map((c) => c.trim());
        const head = split(line);
        i += 2;
        const table = document.createElement("table");
        const thead = document.createElement("thead");
        const hr = document.createElement("tr");
        head.forEach((c) => {
          const th = document.createElement("th");
          inline(c, th);
          hr.appendChild(th);
        });
        thead.appendChild(hr);
        table.appendChild(thead);
        const tbody = document.createElement("tbody");
        while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
          const tr = document.createElement("tr");
          split(lines[i]).forEach((c) => {
            const td = document.createElement("td");
            inline(c, td);
            tr.appendChild(td);
          });
          tbody.appendChild(tr);
          i++;
        }
        table.appendChild(tbody);
        const wrap = document.createElement("div");
        wrap.className = "table-wrap";
        wrap.appendChild(table);
        root.appendChild(wrap);
        continue;
      }

      // blockquote
      if (/^\s*>\s?/.test(line)) {
        flushPara(para);
        const buf = [];
        while (i < lines.length && /^\s*>\s?/.test(lines[i])) {
          buf.push(lines[i].replace(/^\s*>\s?/, ""));
          i++;
        }
        const bq = document.createElement("blockquote");
        buf.forEach((l, k) => {
          if (k) bq.appendChild(document.createElement("br"));
          inline(l, bq);
        });
        root.appendChild(bq);
        continue;
      }

      // unordered list
      if (/^\s*[-*+]\s+/.test(line)) {
        flushPara(para);
        const ul = document.createElement("ul");
        while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) {
          const li = document.createElement("li");
          inline(lines[i].replace(/^\s*[-*+]\s+/, ""), li);
          ul.appendChild(li);
          i++;
        }
        root.appendChild(ul);
        continue;
      }

      // ordered list
      if (/^\s*\d+[.)]\s+/.test(line)) {
        flushPara(para);
        const ol = document.createElement("ol");
        while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) {
          const li = document.createElement("li");
          inline(lines[i].replace(/^\s*\d+[.)]\s+/, ""), li);
          ol.appendChild(li);
          i++;
        }
        root.appendChild(ol);
        continue;
      }

      // blank line ends a paragraph
      if (!line.trim()) {
        flushPara(para);
        i++;
        continue;
      }

      para.push(line);
      i++;
    }
    flushPara(para);
    return root;
  }

  /* Render into an existing element, replacing its children. */
  function renderInto(node, source) {
    while (node.firstChild) node.removeChild(node.firstChild);
    node.appendChild(render(source));
    return node;
  }

  /* Plain text, for tests and for the copy button. */
  function toText(source) { return String(source == null ? "" : source); }

  return { render, renderInto, toText };
})();

if (typeof module !== "undefined" && module.exports) module.exports = SKYLA_MD;
