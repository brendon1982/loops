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

// isNode(value) — true when the value is a DOM node (element, text
// node, fragment, ...). The append guards use this instead of a falsy
// check: a builder that returns a string or object on an unexpected
// payload shape would otherwise reach appendChild and throw a
// DOMException ("parameter 1 is not of type 'Node'").
function isNode(value) {
  return value instanceof Node;
}

// logClientError(context, err) — the client-side error log. Every
// render/refresh catch site calls this so the full stack trace lands
// in the browser console (the user-facing board message stays one
// line; the stack is console-only). `context` names the operation,
// e.g. "board refresh" or "goal dialog render".
function logClientError(context, err) {
  console.error("[board] " + context, err);
}

// h(tag, props, ...children) — create an element.
// props (optional object):
//   class   string, added to the element's class list
//   text    string, set as textContent
//   html    string, set as innerHTML (trusted static markup only —
//           see the setTemplate note: never pass interpolated user
//           data; the icon() helper's output is trusted markup)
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
      else if (key === "html") el.innerHTML = value;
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
    else if (child != null) {
      // A builder that returned a non-node (string object, plain
      // object, ...) would throw a DOMException here; skip it and log
      // instead so one bad child cannot kill the whole render.
      if (!isNode(child)) {
        logClientError("h() child", new Error(
          "skipped non-Node child of <" + tag + ">: "
          + typeof child));
        continue;
      }
      el.appendChild(child);
    }
  }
  return el;
}

// renderList(container, items, keyFn, buildItem) — keyed list rendering.
// Reconciles container's children against items by key: reused nodes are
// updated in place via their entry's update(item), new keys are built and
// placed, stale keys are removed, and order follows `items`.
//
// Nodes that keep their position are never detached from the container.
// Detaching a child shrinks the container's scrollable content, and a
// real browser clamps scrollTop the moment the shrink is observed —
// so a remove-and-reinsert reconcile would reset the scroll position of
// a scrolled list on every re-render, even though the node objects
// survive. The reconcile therefore walks the desired order in place and
// only touches the DOM where the order genuinely changes (move/insert)
// or a stale key must go.
function renderList(container, items, keyFn, buildItem) {
  // Existing entries, keyed. The container's children are the nodes of
  // these entries; nothing else may live in the container.
  const existing = new Map();
  for (const child of [...container.children]) {
    existing.set(child._domKey, child);
  }
  // The children that are still in the container's DOM, in their
  // current order. `consumed` marks the nodes the walk has claimed, so
  // the position probe below can ask "what is the next child the walk
  // has not placed yet?" without mutating the container.
  const current = [...container.children];
  const consumed = new Set();
  // Walk the desired order. `cursor` is the node after which the next
  // item's node must sit (null = the container's first child). When the
  // node already sits at its demanded position it is left untouched —
  // never detached and re-inserted — so the container's scroll position
  // is not disturbed by the reconcile.
  let cursor = null;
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
    const expected = cursor === null
      ? current.find((n) => !consumed.has(n)) || null
      : cursor.nextSibling;
    if (entry !== expected) {
      // insertBefore moves a misplaced node without an explicit detach
      // and is a no-op when the node is already in the right place.
      container.insertBefore(entry, expected);
    }
    consumed.add(entry);
    cursor = entry;
  }
  // Whatever is left in `existing` is stale: drop it.
  for (const node of existing.values()) node.parentNode && node.parentNode.removeChild(node);
}

// renderListInto(containers, items, keyFn, buildItem, containerOf) — the
// multi-container sibling of renderList. Same keyed reconcile, but the
// items live in SEVERAL containers and `containerOf(item)` says which one
// each item belongs in (e.g. board.js's status columns).
//
// Design note: this is a variant, not a `containerOf` option on
// renderList, because the pool semantics differ — renderList's pool is
// exactly one container's children, while renderListInto's pool is the
// union of all `containers`' children. Sharing the algorithm via an
// option would mean threading pool-collection and placement through the
// hot loop for the single-container case too; instead both functions
// share the same small contract (the _domKey/_domData/_domUpdate stamps
// and the anchor rule below) and the reconcile body stays one shape.
//
// Anchor-ordering semantics across containers: items are reconciled in
// the order given, and each node is placed just before `anchor.nextSibling`
// — the node following the previously placed node in ITS container. This
// is only well-defined when callers pass items grouped by container (in
// container order), which is the contract: within a group each node lands
// before the next already-placed node of the same container, so the group
// ends up in item order; at a group boundary the anchor is the last child
// of the previous container, so `anchor.nextSibling` is null and the node
// is appended to the new container. A node that moves between containers
// is detached from its old parent by insertBefore and lands in the new
// one — its identity (and any in-flight drag/scroll state) survives.
// Stale keys are removed from whichever container still parents them.
//
// Update arguments: an existing entry's update is called with the item's
// `args` array when present (`update(...item.args)`), else with the item
// itself. board.js passes items of shape { feature, column, args: [feature,
// column] } so the card's update(next, nextColumn) signature is preserved.
function renderListInto(containers, items, keyFn, buildItem, containerOf) {
  // The pool: every keyed node currently parented to one of the
  // containers. Nothing else may live in these containers.
  const existing = new Map();
  for (const container of containers) {
    if (!container) continue;
    for (const child of [...container.children]) {
      existing.set(child._domKey, child);
      container.removeChild(child);
    }
  }
  let anchor = null; // next placed node that must be followed in its container
  for (const item of items) {
    const key = String(keyFn(item));
    let entry = existing.get(key);
    if (entry) {
      existing.delete(key);
      entry._domData = item;
      // The update receives the item's arguments (see the contract note
      // above): board.js's card update takes (feature, column).
      entry._domUpdate(...(item.args || [item]));
    } else {
      const built = buildItem(item);
      entry = built.node;
      entry._domKey = key;
      entry._domData = item;
      entry._domUpdate = built.update;
    }
    const container = containerOf(item);
    if (!container) continue;
    // Move the node to just before the next already-placed node of the
    // same container (insertBefore detaches it from a previous parent).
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

// setTemplate(shadowRoot, template) — seed a shadow root with static,
// trusted markup (the innerHTML = TEMPLATE replacement). The template is
// a module constant with no interpolation of user data; this helper is
// the single place view code touches innerHTML. Any previous content is
// replaced.
function setTemplate(shadowRoot, template) {
  shadowRoot.innerHTML = template;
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
// only adds a class when it is "error" or "warning". Empty text hides the
// line (the node carries a `hidden` attribute when present) so an empty
// status line never reserves space or shows a dismiss affordance.
function domSetMessage(node, text, severity) {
  const value = text || "";
  // Structured line (text span + dismiss button): set the text on the
  // span so the button survives. The span is resolved by id, so a plain
  // text-only line (no span child) keeps the simple textContent path.
  const span = node.getElementById ? node.getElementById("chat-message-text") : null;
  if (span) {
    span.textContent = value;
  } else {
    node.textContent = value;
  }
  node.classList.remove("error", "warning");
  if (severity === "error" || severity === "warning") {
    node.classList.add(severity);
  }
  if (node.hidden !== undefined) node.hidden = !value;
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

// createScrollBottomGuard(node, schedule) — keep a scroll container's
// position stable across layout changes that alter its clientHeight
// WITHOUT touching scrollTop.
//
// CURRENT invariant: while a bottom-pinned view (within
// SCROLL_BOTTOM_THRESHOLD of the bottom) stays pinned, it must stay AT
// the bottom; a view that scrolled up to read history keeps its
// distance from the bottom. Re-pinning only ever happens for a view
// that was pinned BEFORE the layout change — a scrolled-up view is
// never yanked anywhere.
//
// The browser keeps a scrolled-up view's position by default (content
// above the viewport anchors scroll anchoring), so the guard's only
// job is the pinned case: a strip inside the scroll area toggling
// visibility (the chat's watch-pending banner) resizes the container
// while scrollTop is untouched, which would leave a pinned view a
// banner-height above the bottom — visually jumped up and, once the
// displacement exceeds SCROLL_BOTTOM_THRESHOLD, logically unpinned so
// the next streamed message is not followed either.
//
// How it works: a ResizeObserver on the container notices each
// observed layout change. "Was pinned before the change" is decided
// from the height the guard last SAW (which is the pre-change
// geometry — the browser delivers the callback before the next
// paint, and re-pins land before the paint after the change):
// distance = scrollHeight - scrollTop - lastClientHeight. The view
// also stays pinned whenever it is at the bottom right now (a
// streamed append while pinned keeps the distance at ~0). A
// scrolled-up view is never touched: it keeps its distance from the
// bottom. Re-pin clamps like a browser's scrollBottom
// (scrollHeight - clientHeight, floored at 0) rather than writing
// scrollHeight blindly, so the pinned position is the real bottom
// even when content overhangs. `schedule` defers the re-pin one
// frame (tests pass a synchronous scheduler); without ResizeObserver
// (none in the container's environment) the guard is a no-op.
// Returns a start() function; call it after the container exists in
// the document.
function createScrollBottomGuard(node, schedule) {
  const defer = typeof schedule === "function" ? schedule
    : (fn) => { if (typeof requestAnimationFrame === "function") {
      requestAnimationFrame(fn);
    } };
  let armed = false;
  let pending = false;
  let lastClientHeight = node.clientHeight;
  function onResize() {
    if (!armed) return;
    const atBottomNow = isAtBottom(node);
    // "At the bottom BEFORE the change": sampled against the last
    // observed clientHeight, the pre-change geometry. When the height
    // is unchanged too (a pure scrollHeight shift, e.g. streamed
    // content), this reduces to the current distance.
    const distanceBefore = node.scrollHeight - node.scrollTop
      - lastClientHeight;
    const pinnedBefore = atBottomNow || distanceBefore <= SCROLL_BOTTOM_THRESHOLD;
    lastClientHeight = node.clientHeight;
    if (!pinnedBefore) { pending = false; return; }
    pending = true;
    defer(() => {
      if (!armed || !pending) return;
      pending = false;
      // Browser-faithful bottom: scrollTop cannot exceed
      // scrollHeight - clientHeight in a real browser.
      node.scrollTop = Math.max(0, node.scrollHeight - node.clientHeight);
    });
  }
  return { start() {
    if (typeof ResizeObserver !== "function") return;
    armed = true;
    new ResizeObserver(onResize).observe(node);
  } };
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
// track-max" pattern shared by the goal dialog's event thread and the
// chat message list. `reset()` clears the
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