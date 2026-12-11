"use strict";

// dom.js — a tiny DOM helper layer for the client. No dependencies, no
// build step, no reactivity: plain globals, like every other module here.
//
// renderList contract (design note — follow this in later goals):
//   buildItem(item) returns { key, node, update(item) }.
//   - First render of a key: buildItem is called; its `node` is inserted.
//   - Later renders: for a key already in the container, `update(item)`
//     is called on the existing entry to mutate its node in place — the
//     node object is never replaced, so scroll position, hover state and
//     in-flight drags survive re-renders.
//   - Keys are strings from keyFn(item); items without a stable key must
//     not be passed to renderList.

// h(tag, props, ...children) — create an element.
// props (optional object):
//   class   string, added to the element's class list
//   text    string, set as textContent
//   hidden  boolean
//   dataset object of key/value pairs
//   on      object of event-name -> handler, wired with addEventListener
//   any other key is set as a property on the element (draggable, type,
//   disabled, value, ... just work)
// Children may be nodes or strings (strings become text nodes).
function h(tag, props, ...children) {
  const el = document.createElement(tag);
  if (props) {
    for (const [key, value] of Object.entries(props)) {
      if (key === "class") el.className = value;
      else if (key === "text") el.textContent = value;
      else if (key === "hidden") el.hidden = value;
      else if (key === "dataset") Object.assign(el.dataset, value);
      else if (key === "on") {
        for (const [event, handler] of Object.entries(value)) {
          el.addEventListener(event, handler);
        }
      } else el[key] = value;
    }
  }
  for (const child of children) {
    if (typeof child === "string") el.appendChild(document.createTextNode(child));
    else if (child != null) el.appendChild(child);
  }
  return el;
}

// renderList(container, items, keyFn, buildItem) — keyed list rendering.
// Reconciles container's children against items by key: reused nodes are
// updated in place via their entry's update(item), new keys are built and
// appended, stale keys are removed, and order follows `items`.
function renderList(container, items, keyFn, buildItem) {
  // Existing entries, keyed. The container's children are the nodes of
  // these entries; nothing else may live in the container.
  const existing = new Map();
  for (const child of [...container.children]) {
    existing.set(child._domKey, child);
    container.removeChild(child);
  }
  let anchor = null; // next container child that must follow the new order
  for (const item of items) {
    const key = String(keyFn(item));
    let entry = existing.get(key);
    if (entry) {
      existing.delete(key);
      entry._domData = item;
      entry._domUpdate(item);
    } else {
      const built = buildItem(item);
      entry = built.node;
      entry._domKey = key;
      entry._domData = item;
      entry._domUpdate = built.update;
    }
    // Move the node to just before the next already-placed node.
    const next = anchor ? anchor.nextSibling : null;
    if (entry !== next) container.insertBefore(entry, next);
    anchor = entry;
  }
  // Whatever is left in `existing` is stale: drop it.
  for (const node of existing.values()) node.parentNode && node.parentNode.removeChild(node);
}

// clear(container) — remove all children (the innerHTML = "" replacement
// where a full wipe is genuinely wanted).
function clear(container) {
  for (const child of [...container.children]) container.removeChild(child);
}

// byId(id) — resolve an element by id. View modules use this to resolve
// their own elements at construction time instead of receiving them via a
// shared el map in main.js.
function byId(id) {
  return document.getElementById(id);
}

// domSetMessage(node, text, severity) — set a status line's text and its
// severity class. Any previous "error"/"warning" class is removed first,
// so a later call can never leave a stale severity behind; `severity`
// only adds a class when it is "error" or "warning".
function domSetMessage(node, text, severity) {
  node.textContent = text || "";
  node.classList.remove("error", "warning");
  if (severity === "error" || severity === "warning") {
    node.classList.add(severity);
  }
}

// Distance (px) from the bottom that still counts as "at the bottom",
// so sub-pixel rounding or a small scrollbar nudge does not unpin a
// stick-to-bottom view while new content streams in.
const SCROLL_BOTTOM_THRESHOLD = 40;

// isAtBottom(node) — true when the scroll container is at (or within
// SCROLL_BOTTOM_THRESHOLD px of) the bottom.
function isAtBottom(node) {
  return node.scrollHeight - node.scrollTop - node.clientHeight
    <= SCROLL_BOTTOM_THRESHOLD;
}

// scrollBottom(node) — pin the scroll container to the bottom.
function scrollBottom(node) {
  node.scrollTop = node.scrollHeight;
}

// textNode(className, text) — a <pre> with a class and text content.
function textNode(className, text) {
  const node = document.createElement("pre");
  node.className = className;
  node.textContent = text;
  return node;
}

// renderEmpty(container, className, text) — wipe the container and put a
// single empty-placeholder <pre> in its place.
function renderEmpty(container, className, text) {
  clear(container);
  container.appendChild(textNode(className, text));
}

// renderEmptyItem(container, className, text) — the <ul> sibling of
// renderEmpty: wipe the container and put a single empty-placeholder
// <li> in its place (CSS targets `.empty` inside lists, so the tag must
// stay <li>). `className` is a class list, e.g. "empty error".
function renderEmptyItem(container, className, text) {
  clear(container);
  const li = document.createElement("li");
  li.className = className;
  li.textContent = text;
  container.appendChild(li);
}

// makeToggle(trigger, body, opts) — wire a button (trigger) to show/hide
// a body element, keeping aria-expanded in sync. opts (optional):
//   expanded  boolean, initial state (default false)
//   onExpand  function, called after the body becomes visible
// Returns the click handler (also attached to the trigger).
function makeToggle(trigger, body, opts) {
  opts = opts || {};
  const expanded = Boolean(opts.expanded);
  body.hidden = !expanded;
  trigger.setAttribute("aria-expanded", expanded ? "true" : "false");
  const toggle = () => {
    body.hidden = !body.hidden;
    trigger.setAttribute("aria-expanded", body.hidden ? "false" : "true");
    if (!body.hidden && opts.onExpand) opts.onExpand();
  };
  trigger.addEventListener("click", toggle);
  return toggle;
}

// setHidden(node, bool) — thin wrapper over toggleAttribute("hidden", ...).
function setHidden(node, bool) {
  node.toggleAttribute("hidden", Boolean(bool));
}

// Seq-dedupe tracker: the "seenSeqs Set + lastSeq + skip-if-seen +
// track-max" pattern shared by the goal dialog's event thread, the
// pipeline transcripts and the chat message list. `reset()` clears the
// tracker (full re-render / dialog close); `shouldProcess(item)`
// returns false when the item's seq was already seen (the caller
// skips it) and otherwise records the seq and returns true. Items
// without a seq always pass.
function createSeqTracker() {
  return {
    seenSeqs: new Set(),
    lastSeq: 0,
    reset() {
      this.seenSeqs.clear();
      this.lastSeq = 0;
    },
    shouldProcess(item) {
      if (item.seq === undefined) return true;
      if (this.seenSeqs.has(item.seq)) return false;
      this.seenSeqs.add(item.seq);
      if (item.seq > this.lastSeq) this.lastSeq = item.seq;
      return true;
    },
  };
}

// Stale-guarded loader: fetch, then check `isStale()` (the selection
// may have changed while the request was in flight), apply the result
// to state and render. On failure the same guard runs before the
// fallback apply; when an `onError(err)` callback is given it runs
// instead of the fallback apply (the caller owns the error display,
// e.g. the logs panel's config pane). Returns whether the result was
// applied.
async function loadGuarded(fetcher, apply, isStale, onError) {
  try {
    const data = await fetcher();
    if (isStale()) return false;
    apply(data);
    return true;
  } catch (err) {
    if (isStale()) return false;
    if (onError) {
      onError(err);
    } else {
      apply(null);
    }
    return true;
  }
}