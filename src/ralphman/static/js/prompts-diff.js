"use strict";

// prompts-diff.js — the Prompts screen's Diff tab: a word-level diff
// between the kind's current and default renders, with unchanged
// sections rendered as plain muted rows.
//
// Sections pair up by name from the render payloads' per-section
// metadata (``message.sections``); when a payload lacks it (a raw
// text-only render), both sides fall back to splitting the text on
// the recipe's "\n\n" joiner and numbering the sections. Within a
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

// One section's diff row. Identical sections render as a plain muted
// row — no toggle button (there is nothing to expand) and no chevron.
// Changed sections render the word-level diff behind a collapsible
// head.
function buildDiffSection(name, currentText, defaultText) {
  if (currentText === defaultText) {
    return h("div", { class: "prompts-diff-section prompts-diff-unchanged" },
      h("div", { class: "prompts-section-head prompts-diff-unchanged-head",
        text: name + "  (unchanged, " + currentText.length + " chars)" }));
  }
  const body = h("div", { class: "prompts-diff-body", hidden: true });
  body.appendChild(diffPartsNode(wordDiff(defaultText, currentText)));
  const head = h("button", { class: "prompts-section-head prompts-diff-toggle" });
  const paintHead = () => {
    head.textContent = (body.hidden ? "\u25b8 " : "\u25be ")
      + name + "  (" + currentText.length + " chars, changed)";
  };
  // makeToggle keeps aria-expanded in sync; the chevron follows.
  makeToggle(head, body, {});
  head.addEventListener("click", paintHead);
  paintHead();
  return h("div", { class: "prompts-diff-section prompts-diff-changed" },
    head, body);
}

// The paired section list of one message: the payload's per-section
// metadata when both sides carry it (pairing by name — the reliable
// route, since a section's own text may contain blank lines), else
// the "\n\n" fallback with numbered headers. Entries are
// { name, text }; an empty list means the message has no text.
function pairedSections(currentMessage, defaultMessage) {
  const currentSections = currentMessage.sections || [];
  const defaultSections = defaultMessage.sections || [];
  if (currentSections.length > 0 && defaultSections.length > 0) {
    const names = [];
    for (const section of currentSections) {
      if (!names.includes(section.name)) names.push(section.name);
    }
    for (const section of defaultSections) {
      if (!names.includes(section.name)) names.push(section.name);
    }
    return names.map((name) => ({
      name,
      currentText: textOfSection(currentSections, name),
      defaultText: textOfSection(defaultSections, name),
    }));
  }
  const currentText = currentMessage.text || "";
  const defaultText = defaultMessage.text || "";
  if (!currentText && !defaultText) return [];
  const currentParts = splitSections(currentText);
  const defaultParts = splitSections(defaultText);
  const count = Math.max(currentParts.length, defaultParts.length);
  const pairs = [];
  for (let s = 0; s < count; s++) {
    pairs.push({
      name: "section " + (s + 1),
      currentText: currentParts[s] || "",
      defaultText: defaultParts[s] || "",
    });
  }
  return pairs;
}

// The text of one named section, or "" when the section is absent.
// The first entry wins on duplicate names.
function textOfSection(sections, name) {
  const section = sections.find((s) => s.name === name);
  return section ? (section.text || "") : "";
}

// The Diff tab body: the per-message, per-section word-level diff of
// the current render against the default render. Unchanged sections
// render as plain muted rows; when every section is unchanged the tab
// says so in one summary line.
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
  let anyChanged = false;
  for (let index = 0; index < count; index++) {
    const currentMessage = currentMessages[index] || {};
    const defaultMessage = defaultMessages[index] || {};
    const pairs = pairedSections(currentMessage, defaultMessage);
    const message = h("div", { class: "prompts-message prompts-diff-message" },
      h("div", { class: "meta prompts-message-head",
        text: (currentMessage.name || defaultMessage.name || "message")
          + "  vs default" }));
    for (const pair of pairs) {
      if (pair.currentText !== pair.defaultText) anyChanged = true;
      message.appendChild(buildDiffSection(
        pair.name, pair.currentText, pair.defaultText));
    }
    wrap.appendChild(message);
  }
  if (!anyChanged) {
    wrap.appendChild(h("div", { class: "meta prompts-diff-summary",
      text: "No differences between variants." }));
  }
  return wrap;
}

// Split a composed prompt text into its sections on the recipe's
// joiner (a blank line). Sections keep their verbatim text. This is
// the fallback for payloads without per-section metadata; section
// text that itself contains blank lines is split further here.
function splitSections(text) {
  return String(text || "").split("\n\n");
}