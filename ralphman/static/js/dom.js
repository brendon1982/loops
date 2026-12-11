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