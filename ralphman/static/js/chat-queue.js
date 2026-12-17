"use strict";

// Chat queue strip: the list of messages queued while a turn runs,
// rendered between the transcript and the attachment tray. A send
// while busy enqueues on the server (the same POST /messages route);
// the strip renders the chat record's `queued` list (populated by
// getChat) and each row offers a delete button. Factory style (like
// the other view modules): createChatQueueModule(deps) returns the
// module's functions; chat.js constructs it once and calls into it.
//
// Closure dependencies are explicit parameters (board-helpers
// convention):
//   state     — the chat module's state object, passed by reference.
//               state.selected drives the guards; state.queued holds
//               the rendered list ({ id, text, created } records,
//               oldest first). The fields are NOT duplicated here.
//   api       — for listQueued (the strip refresh) and deleteQueued
//               (the row's delete button).
//   callbacks — { setMessage } — the chat module's error/info line
//               writer, used for delete failures.
//
// Live updates: chat.js / chat-stream.js call refresh() on chat open,
// after a busy send, and on the turn lifecycle events — a dispatch
// drains the WHOLE queue as one turn, so every queued row leaves the
// strip on a single refresh and appears as distinct user messages in
// the thread; keyed rendering (removals only, full re-fetch) handles
// the all-at-once case with no per-row assumptions.
//
// renderList lives in dom.js and truncate in format.js (loaded before
// this file).

function createChatQueueModule(deps) {
  const { state, api, callbacks } = deps;

  // The module's own elements (resolved from the document like the
  // attachments module's): the strip and its row container.
  const strip = {
    root: byId("chat-queue-strip"),
    rows: byId("chat-queue-rows"),
  };

  // Set the queued list and re-render. Used by the chat-open path
  // (the fetched record carries `queued`) and by refresh().
  function setQueued(list) {
    state.queued = Array.isArray(list) ? list : [];
    render();
  }

  // Keyed rendering (dom.js renderList): rows are keyed by the queued
  // message id, so a re-render updates existing rows in place and
  // removes only the dispatched/deleted one. The strip is hidden when
  // the queue is empty (same hidden-attribute pattern as the
  // watch-pending banner).
  function render() {
    if (!strip.root || !strip.rows) return;
    setHidden(strip.root, state.queued.length === 0);
    renderList(strip.rows, state.queued,
      (item) => String(item.id),
      (item) => {
        const text = String(item.text || "");
        // The attachment indicator: queued items may carry image
        // attachments ({name, mime, data} records, same shape as the
        // transcript's). The row shows a small clip + count chip;
        // a legacy/text-only row carries none.
        const attachmentCount = Array.isArray(item.attachments)
          ? item.attachments.length : 0;
        return {
          node: h("div", { class: "chat-queue-row" },
            h("span", {
              class: "chat-queue-text",
              text: truncate(text, 120),
              title: text,
            }),
            ...(attachmentCount > 0
              ? [h("span", {
                  class: "chat-queue-attachments",
                  text: "\ud83d\udcce " + attachmentCount,
                  title: attachmentCount + " attachment"
                    + (attachmentCount === 1 ? "" : "s")
                    + " ride this queued message",
                })]
              : []),
            h("button", {
              class: "chat-queue-delete",
              type: "button",
              title: "Remove from queue",
              "aria-label": "Remove queued message",
              dataset: { messageId: String(item.id) },
              html: icon("x-mark", { size: "sm" }),
            })),
          update: () => {},
        };
      });
  }

  // Re-fetch the queue from the server and re-render. Best-effort:
  // the caller drives this from event handlers, so a transient
  // failure must not surface as a user-facing error — the next event
  // retries. A chat switch (or deletion) while the request is in
  // flight makes the result stale; it is dropped.
  async function refresh() {
    const id = state.selected;
    if (!id) return;
    let data;
    try {
      data = await api.listQueued(id);
    } catch (err) {
      logClientError("chat queue refresh", err);
      return;
    }
    if (state.selected !== id) return;
    setQueued(data.queued || []);
  }

  // Delete one queued message (the row's button). The row's id is
  // read from the dataset so a reused row keeps working across keyed
  // re-renders; the strip refreshes from the server after the delete.
  async function deleteOne(messageId) {
    const id = state.selected;
    if (!id) return;
    try {
      await api.deleteQueued(id, messageId);
    } catch (err) {
      callbacks.setMessage(err.message, "error");
      return;
    }
    await refresh();
  }

  // One delegated listener on the row container: the delete buttons
  // carry their message id in the dataset, so the wiring survives
  // keyed re-renders without per-row listeners.
  function wire() {
    if (!strip.rows) return;
    strip.rows.addEventListener("click", (event) => {
      // The button has no children, so the click target is the button
      // itself; a classList check (rather than closest()) keeps this
      // working for synthetic events as well as real clicks.
      const target = event.target;
      if (!target || !target.classList
          || !target.classList.contains("chat-queue-delete")) return;
      deleteOne(target.dataset.messageId);
    });
  }

  return { setQueued, render, refresh, deleteOne, wire };
}
