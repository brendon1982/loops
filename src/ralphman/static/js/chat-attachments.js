"use strict";

// Chat image attachments (composer side): the pending-attachment tray,
// the three attach paths (paperclip file input, drag-and-drop onto the
// chat pane, clipboard paste), the lightbox preview, and the shared
// thumbnail builder used by the in-thread rendering (chat-messages.js).
// Factory style (like the other view modules): createChatAttachmentsModule(deps)
// returns the module's functions; chat.js constructs it once and passes
// the pieces it needs to the messages module.
//
// There is no upload endpoint: each file is read to a base64 data URL
// immediately via FileReader, and the bytes ride the send POST
// ({ text, attachments: [{name, mime, data}] }). Only image/* files are
// accepted; anything else is rejected with a clear message.
//
// Closure dependencies are explicit parameters (board-helpers
// convention):
//   el        — the chat module's element map (chatThread is the drop
//               target; the tray, overlay, lightbox and file input are
//               resolved from the document by id below).
//   state     — the chat module's state object, passed by reference.
//               state.turnRunning is read only to decide whether the
//               send button should be re-enabled after a tray change;
//               the guard itself stays in chat.js's send().
// Rejection messages surface as toasts (toast.js), not a status line.
//
// h, clear, setHidden and textNode live in dom.js (loaded before this
// file).

function createChatAttachmentsModule(deps) {
  const { el, state } = deps;

  // The pending attachments: [{ name, mime, data }] where data is the
  // base64 payload (no data: prefix). Removable until send.
  const pendingAttachments = [];

  // The module's own elements (resolved from the document like the
  // chat module's el map): the tray strip, the drop overlay, the
  // lightbox, and the hidden file input behind the paperclip button.
  const att = {
    tray: byId("chat-attachment-tray"),
    dropOverlay: byId("chat-drop-overlay"),
    lightbox: byId("chat-lightbox"),
    lightboxImg: byId("chat-lightbox-img"),
    fileInput: byId("chat-file-input"),
    btnAttachFile: byId("btn-attach-file"),
  };

  // -- lightbox ------------------------------------------------------------
  // Full-size overlay showing one attachment at its original size.
  // Clicking anywhere on the overlay (backdrop included) or pressing
  // Escape closes it. The overlay is hidden by default; the image src
  // is the attachment's data URL.
  function openLightbox(attachment) {
    if (!att.lightbox || !att.lightboxImg) return;
    att.lightboxImg.src = "data:" + attachment.mime + ";base64," + attachment.data;
    att.lightboxImg.alt = attachment.name || "attachment";
    setHidden(att.lightbox, false);
  }

  // The URL-backed sibling: the read_image path fallback opens the
  // guarded image route (the bytes were never persisted, so there is
  // no data URL to build). A failed load (the file was deleted after
  // the event was recorded — the best-effort case) closes the
  // lightbox and toasts the unavailable message instead of leaving a
  // broken image on screen.
  function openLightboxUrl(url, name) {
    if (!att.lightbox || !att.lightboxImg) return;
    att.lightboxImg.onerror = () => {
      att.lightboxImg.onerror = null;
      closeLightbox();
      logClientError("chat view-image", new Error(
        "image route refused " + url));
      toast("File no longer available.", "error");
    };
    att.lightboxImg.src = url;
    att.lightboxImg.alt = name || "attachment";
    setHidden(att.lightbox, false);
  }

  function closeLightbox() {
    if (!att.lightbox) return;
    setHidden(att.lightbox, true);
    if (att.lightboxImg) {
      att.lightboxImg.onerror = null;
      att.lightboxImg.src = "";
    }
  }

  // -- tray ----------------------------------------------------------------
  // Re-render the pending tray: one chip per attachment (thumbnail +
  // filename + remove button). The tray is hidden when empty so the
  // composer layout is unchanged with no attachments.
  function renderTray() {
    if (!att.tray) return;
    clear(att.tray);
    for (let i = 0; i < pendingAttachments.length; i++) {
      att.tray.appendChild(buildTrayChip(pendingAttachments[i], i));
    }
    setHidden(att.tray, pendingAttachments.length === 0);
  }

  // One tray chip: a clickable thumbnail (opens the lightbox), the
  // filename, and a remove (×) button. The index is captured at build
  // time; removal re-renders the whole tray so indices stay valid.
  function buildTrayChip(attachment, index) {
    const chip = h("div", { class: "chat-attachment-chip" });
    const thumb = h("img", {
      class: "chat-attachment-thumb",
      src: "data:" + attachment.mime + ";base64," + attachment.data,
      alt: attachment.name || "attachment",
      title: "Click to preview",
      on: { click: () => openLightbox(attachment) },
    });
    chip.appendChild(thumb);
    chip.appendChild(h("span", {
      class: "chat-attachment-name", text: attachment.name || "image",
    }));
    chip.appendChild(h("button", {
      class: "chat-attachment-remove",
      html: icon("x-mark", { size: "sm" }),
      title: "Remove " + (attachment.name || "attachment"),
      "aria-label": "Remove " + (attachment.name || "attachment"),
      on: { click: () => removeAttachment(index) },
    }));
    return chip;
  }

  // Remove the attachment at *index* from the pending list and refresh
  // the tray. No-op for an out-of-range index (a stale chip after a
  // concurrent removal).
  function removeAttachment(index) {
    if (index < 0 || index >= pendingAttachments.length) return;
    pendingAttachments.splice(index, 1);
    renderTray();
  }

  // -- attach paths ---------------------------------------------------------
  // Read one image file to a base64 data URL via FileReader and add it
  // to the pending list. The data URL ("data:<mime>;base64,<data>") is
  // split back into mime + data for the send payload. Non-image files
  // are rejected with a clear message on the chat's error line.
  function addFile(file) {
    if (!file) return;
    const mime = file.type || "";
    if (!mime.startsWith("image/")) {
      toast("Only image files can be attached ('" + (file.name || "file")
        + "' is not an image).", "error");
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const url = String(reader.result || "");
      const comma = url.indexOf(",");
      if (comma === -1) {
        toast("Could not read '" + (file.name || "file")
          + "' as an image.", "error");
        return;
      }
      const header = url.slice(0, comma); // "data:<mime>;base64"
      const data = url.slice(comma + 1);
      pendingAttachments.push({
        name: file.name || "image",
        mime: mime,
        data: data,
      });
      renderTray();
    };
    reader.onerror = () => {
      toast("Could not read '" + (file.name || "file")
        + "' as an image.", "error");
    };
    reader.readAsDataURL(file);
  }

  // Attach a list of File objects (file input change, drop, paste).
  function addFiles(files) {
    for (const file of files || []) addFile(file);
  }

  // -- drag-and-drop ---------------------------------------------------------
  // The chat pane is the drop target. dragenter/dragover show a subtle
  // overlay (only while the drag carries files); dragleave/drop hide
  // it. A drop attaches the carried image files; non-image files are
  // rejected per-file by addFile.
  function hasFiles(event) {
    const dt = event.dataTransfer;
    if (!dt) return false;
    const types = dt.types;
    if (types && typeof types.indexOf === "function") {
      return types.indexOf("Files") !== -1;
    }
    return Boolean(dt.files && dt.files.length);
  }

  function onDragEnter(event) {
    if (!hasFiles(event)) return;
    event.preventDefault();
    if (att.dropOverlay) setHidden(att.dropOverlay, false);
  }

  function onDragOver(event) {
    if (!hasFiles(event)) return;
    event.preventDefault();
    if (event.dataTransfer) {
      try { event.dataTransfer.dropEffect = "copy"; } catch (err) { /* ignore */ }
    }
  }

  function onDragLeave(event) {
    if (!hasFiles(event)) return;
    if (att.dropOverlay) setHidden(att.dropOverlay, true);
  }

  function onDrop(event) {
    if (!hasFiles(event)) return;
    event.preventDefault();
    if (att.dropOverlay) setHidden(att.dropOverlay, true);
    const files = event.dataTransfer && event.dataTransfer.files;
    addFiles(files ? Array.prototype.slice.call(files) : []);
  }

  // -- clipboard paste --------------------------------------------------------
  // Pasting an image into the composer attaches it. Text pastes are
  // left to the browser (no preventDefault). The paste listener lives
  // on the textarea so it only fires while the composer is focused.
  function onPaste(event) {
    const items = event.clipboardData && event.clipboardData.items;
    if (!items) return;
    const files = [];
    for (let i = 0; i < items.length; i++) {
      const item = items[i];
      if (item.kind === "file" && item.type && item.type.startsWith("image/")) {
        const file = item.getAsFile();
        if (file) files.push(file);
      }
    }
    if (files.length) {
      event.preventDefault();
      addFiles(files);
    }
  }

  // -- public surface ----------------------------------------------------------
  // The payload for the send POST: plain {name, mime, data} objects.
  function getAttachments() {
    return pendingAttachments.map((a) => ({
      name: a.name, mime: a.mime, data: a.data,
    }));
  }

  function hasAttachments() {
    return pendingAttachments.length > 0;
  }

  // Clear the tray (after a successful send, or on chat switch).
  function clearAttachments() {
    pendingAttachments.length = 0;
    renderTray();
  }

  // Wire the DOM: the paperclip button opens the file picker, the file
  // input's change event attaches the picked files (and resets the
  // input's value so picking the same file twice still fires change),
  // the chat pane carries the drag-and-drop handlers, the textarea
  // carries the paste handler, and the lightbox closes on click or
  // Escape.
  function wire() {
    if (att.btnAttachFile && att.fileInput) {
      att.btnAttachFile.addEventListener("click", () => att.fileInput.click());
      att.fileInput.addEventListener("change", () => {
        addFiles(Array.prototype.slice.call(att.fileInput.files || []));
        att.fileInput.value = "";
      });
    }
    if (el.chatThread) {
      el.chatThread.addEventListener("dragenter", onDragEnter);
      el.chatThread.addEventListener("dragover", onDragOver);
      el.chatThread.addEventListener("dragleave", onDragLeave);
      el.chatThread.addEventListener("drop", onDrop);
    }
    if (el.chatInput) {
      el.chatInput.addEventListener("paste", onPaste);
    }
    if (att.lightbox) {
      att.lightbox.addEventListener("click", closeLightbox);
    }
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && att.lightbox && !att.lightbox.hidden) {
        closeLightbox();
      }
    });
  }

  return { wire, addFiles, addFile, removeAttachment, clearAttachments,
           getAttachments, hasAttachments, renderTray, openLightbox,
           openLightboxUrl, closeLightbox, pendingAttachments };
}
