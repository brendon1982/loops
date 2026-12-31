"use strict";

// The "View image" affordance for read_image events in the shared log
// surfaces (the Logs view's runs.js and the subagents dialog's Log
// view). Loop events never persist image bytes (loop/tool_calls.py
// keeps the payloads in-memory only), so the path from the call's
// arguments is the ONLY source of the image there: this module opens
// the guarded workspace-agnostic image route
// (GET /api/chat-image?path=...) for it — the same guard the
// read_image tool runs, so a stale or tampered path fails gracefully
// instead of leaking anything.
//
// The bytes arrive as a blob (the route answers with the raw image,
// not JSON, so api.request does not fit — this module fetches
// directly), and the viewer is a self-contained overlay built per
// open: the image inside a fixed backdrop, closed by a click anywhere
// or Escape. A non-2xx answer (the file was deleted after the event
// was recorded — the best-effort case) toasts "file no longer
// available" and never opens the overlay.
//
// Plain browser script (no modules): loaded after log-explain.js in
// foot.html / tests/load.js. Factory style like the other view
// modules: createLogImageModule(deps) returns the surface's
// onViewImage hook (passed as buildLogEventNode's deps.onViewImage).

function createLogImageModule() {
  // The overlay currently open, or null. One at a time: opening a
  // second replaces the first (the previous overlay is removed with
  // its object URL released).
  let openOverlay = null;

  // The file name shown in the overlay's alt text: the path's last
  // segment (URL-encoded segments are decoded by the browser before
  // the fetch, but this module never parses the URL — it keeps the
  // raw path for display only).
  function imageBaseName(path) {
    const parts = String(path || "").split("/");
    return parts[parts.length - 1] || "image";
  }

  function closeOverlay() {
    if (!openOverlay) return;
    const overlay = openOverlay;
    openOverlay = null;
    if (overlay.url && typeof URL !== "undefined" && URL.revokeObjectURL) {
      URL.revokeObjectURL(overlay.url);
    }
    if (overlay.node && overlay.node.parentNode) {
      overlay.node.parentNode.removeChild(overlay.node);
    }
  }

  // Build and mount the overlay for one fetched blob URL. Clicking
  // anywhere (backdrop included) or pressing Escape closes it.
  function showOverlay(url, path) {
    closeOverlay();
    const img = h("img", {
      class: "log-image-viewer-img",
      src: url,
      alt: imageBaseName(path),
    });
    const node = h("div", {
      class: "log-image-viewer",
      role: "dialog",
      "aria-label": "Image preview: " + imageBaseName(path),
      title: "Click or press Escape to close",
      on: { click: closeOverlay },
    }, img);
    // The fake DOM's document lacks keydown wiring in some tests; the
    // listener is installed only when the hook exists.
    const onKey = (event) => {
      if (event.key === "Escape") {
        document.removeEventListener("keydown", onKey);
        closeOverlay();
      }
    };
    if (typeof document !== "undefined" && document.addEventListener) {
      document.addEventListener("keydown", onKey);
    }
    const host = (typeof document !== "undefined" && document.body)
      ? document.body : null;
    if (!host) return null;
    host.appendChild(node);
    openOverlay = { node, url };
    return node;
  }

  // The surface's onViewImage hook (buildLogEventNode deps): the
  // renderer passes the read_image call's entry plus an options object
  // carrying the collapsible node. Fetches the guarded route, opens the overlay on
  // success, toasts the server's message (or the generic
  // "file no longer available") on any failure. `opts.node` is the
  // event's node — unused today (the overlay is body-mounted), kept
  // for symmetry with the explain hook's signature.
  async function viewLogImage(event, call, opts) {
    const path = logImageCallPath(call);
    if (!path) return null;
    const url = "/api/chat-image?path=" + encodeURIComponent(path);
    let response;
    try {
      response = await fetch(url);
    } catch (err) {
      // Network-level failure: the generic unavailable message.
      logClientError("log view-image", err);
      toast("File no longer available.", "error");
      return null;
    }
    if (!response || !response.ok) {
      // Best-effort contract: a deleted file is a normal outcome, not
      // a crash. Surface the server's message when there is one.
      let message = "File no longer available.";
      try {
        const data = await response.json();
        if (data && typeof data.error === "string" && data.error) {
          message = data.error;
        }
      } catch (err) { /* keep the generic message */ }
      logClientError("log view-image", new Error(
        "image route refused " + path + ": " + message));
      toast(message, "error");
      return null;
    }
    try {
      const blob = await response.blob();
      const objectUrl = URL.createObjectURL(blob);
      return showOverlay(objectUrl, path);
    } catch (err) {
      logClientError("log view-image", err);
      toast("File no longer available.", "error");
      return null;
    }
  }

  return {
    logImageCallPath,
    viewLogImage,
    closeOverlay,
  };
}

// The image path of one tool-call entry, or null when the entry is
// not a read_image call with a usable path argument. Shared with the
// renderer's affordance check (logCallIsReadImage).
function logImageCallPath(call) {
  if (!call) return null;
  const normalized = normalizeToolCall(call);
  if (normalized.name !== "read_image") return null;
  const args = normalized.args;
  if (!args || typeof args !== "object") return null;
  const path = args.path;
  if (typeof path !== "string" || !path.trim()) return null;
  return path;
}
