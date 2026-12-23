"use strict";

// prompts-diff.js — the Prompts screen's Diff tab: a word-level diff
// between the kind's current and default renders, with sections that
// are unchanged between the variants collapsed.
//
// The diff is computed per message (messages pair up by index; the
// section recipe joins with "\n\n", so each message's text splits into
// sections on the same joiner and diffs section by section). Within a
// section the comparison is word-level: unchanged word runs render
// plain, replaced runs render as a deletion span plus an insertion
// span, insertions/deletions carry their marker classes.

// The LCS-based word diff of two texts. Returns a flat list of parts:
//   { kind: "same" | "del" | "ins", text: string }
// Consecutive parts of the same kind are merged so the markup stays
// small.
function wordDiff(a, b) {
  const wordsA = splitWords(a);
  const wordsB = splitWords(b);
  // The classic LCS table over the word sequences.
  const rows = wordsA.length + 1;
  const cols = wordsB.length + 1;
  const table = [];
  for (let i = 0; i < rows; i++) table.push(new Array(cols).fill(0));
  for (let i = wordsA.length - 1; i >= 0; i--) {
    for (let j = wordsB.length - 1; j >= 0; j--) {
      table[i][j] = wordsA[i] === wordsB[j]
        ? table[i + 1][j + 1] + 1
        : Math.max(table[i + 1][j], table[i][j + 1]);
    }
  }
  // Walk the table forward, emitting same/del/ins runs.
  const parts = [];
  let i = 0;
  let j = 0;
  const emit = (kind, text) => {
    const last = parts[parts.length - 1];
    if (last && last.kind === kind) last.text += text;
    else parts.push({ kind, text });
  };
  while (i < wordsA.length && j < wordsB.length) {
    if (wordsA[i] === wordsB[j]) {
      emit("same", wordsA[i]);
      i += 1;
      j += 1;
    } else if (table[i + 1][j] >= table[i][j + 1]) {
      emit("del", wordsA[i]);
      i += 1;
    } else {
      emit("ins", wordsB[j]);
      j += 1;
    }
  }
  while (i < wordsA.length) { emit("del", wordsA[i]); i += 1; }
  while (j < wordsB.length) { emit("ins", wordsB[j]); j += 1; }
  // Normalize whitespace inside runs: a run may begin/end mid-space;
  // trim only pure-whitespace artifacts between word tokens.
  return parts.map((part) => ({ kind: part.kind, text: part.text }))
    .filter((part) => part.text.length > 0);
}

// Split into word tokens that keep their trailing whitespace attached
// ("hello " is one token), so re-joining the tokens reproduces the
// input exactly and the diff never eats spaces.
function splitWords(text) {
  return String(text || "").match(/\S+\s*|\s+/g) || [];
}

// The parts as inline markup nodes: same runs are plain text, deleted
// runs a <span class="prompts-diff-del">, inserted runs a
// <span class="prompts-diff-ins">.
function diffPartsNode(parts) {
  const wrap = h("div", { class: "prompts-diff-text" });
  for (const part of parts) {
    if (part.kind === "same") {
      wrap.appendChild(document.createTextNode(part.text));
    } else {
      wrap.appendChild(h("span",
        { class: part.kind === "del" ? "prompts-diff-del"
          : "prompts-diff-ins", text: part.text }));
    }
  }
  return wrap;
}

// One section's diff row: identical sections render collapsed (a
// single muted line with the section name and char count); changed
// sections render the word-level diff.
function buildDiffSection(name, currentText, defaultText) {
  if (currentText === defaultText) {
    return h("div", { class: "prompts-diff-section prompts-diff-unchanged" },
      h("button", { class: "prompts-section-head prompts-diff-toggle",
        text: "\u25b8 " + name + "  (unchanged, "
          + currentText.length + " chars)" }));
  }
  const body = h("div", { class: "prompts-diff-body", hidden: true });
  body.appendChild(diffPartsNode(wordDiff(defaultText, currentText)));
  const head = h("button", { class: "prompts-section-head prompts-diff-toggle",
    text: "\u25b8 " + name + "  (" + currentText.length + " chars, changed)" });
  head.addEventListener("click", () => {
    const open = !body.hidden;
    body.hidden = open;
    head.textContent = (open ? "\u25b8 " : "\u25be ")
      + name + "  (" + currentText.length + " chars, changed)";
  });
  return h("div", { class: "prompts-diff-section prompts-diff-changed" },
    head, body);
}

// The Diff tab body: the per-message, per-section word-level diff of
// the current render against the default render. Sections identical
// between the variants render collapsed.
function renderPromptsDiff(current, fallback) {
  const wrap = h("div", { class: "prompts-diff" });
  if (!current || !fallback) {
    wrap.appendChild(h("span", { class: "meta", text: "Not loaded." }));
    return wrap;
  }
  if (current.error || fallback.error) {
    wrap.appendChild(h("span", { class: "meta prompts-render-error",
      text: current.error || fallback.error }));
    return wrap;
  }
  const currentMessages = current.messages || [];
  const defaultMessages = fallback.messages || [];
  const count = Math.max(currentMessages.length, defaultMessages.length);
  if (count === 0) {
    wrap.appendChild(h("span", { class: "meta",
      text: "No renders to compare." }));
    return wrap;
  }
  for (let index = 0; index < count; index++) {
    const currentMessage = currentMessages[index] || {};
    const defaultMessage = defaultMessages[index] || {};
    // Section-by-section: the recipes join sections with a blank line,
    // so both sides split on the same boundary.
    const currentSections = splitSections(currentMessage.text);
    const defaultSections = splitSections(defaultMessage.text);
    const sections = Math.max(currentSections.length, defaultSections.length);
    const message = h("div", { class: "prompts-message prompts-diff-message" },
      h("div", { class: "meta prompts-message-head",
        text: (currentMessage.name || defaultMessage.name || "message")
          + "  vs default" }));
    for (let s = 0; s < sections; s++) {
      message.appendChild(buildDiffSection(
        "section " + (s + 1),
        currentSections[s] || "", defaultSections[s] || ""));
    }
    wrap.appendChild(message);
  }
  return wrap;
}

// Split a composed prompt text into its sections on the recipe's
// joiner (a blank line). Sections keep their verbatim text.
function splitSections(text) {
  return String(text || "").split("\n\n");
}
