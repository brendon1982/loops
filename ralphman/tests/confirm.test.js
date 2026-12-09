"use strict";

// Tests for the in-app confirmation dialogue: the <confirm-dialog>
// custom element (static/js/confirm.js). It replaces the browser's
// blocking confirm() dialog.

const { describe, it, expect, buildDom, run, flush } = require("./harness.js");
const { loadClientModules, assembleIndexHtml } = require("./load.js");

const INDEX_HTML = assembleIndexHtml();

describe("Confirm dialogue", () => {
  let dom, ctx, dialog;

  function setup() {
    ctx = loadClientModules();
    // Load the modules first so the custom element class is registered,
    // then build the DOM: buildDom upgrades <confirm-dialog> tags.
    dom = buildDom(INDEX_HTML);
    ctx.document = dom;
    dialog = dom.querySelector("confirm-dialog");
  }

  // The dialogue's internals live in the element's shadow root.
  function parts() {
    const root = dialog.shadowRoot;
    return {
      overlay: root.querySelector(".modal-overlay"),
      message: root.getElementById("confirm-message"),
      ok: root.querySelector(".modal-ok"),
      cancel: root.querySelector(".modal-cancel"),
    };
  }

  it("is hidden until a confirmation is requested", () => {
    setup();
    expect(parts().overlay.hidden).toBeTruthy();
  });

  it("is marked up as a modal dialog labelled by its message", () => {
    setup();
    const modal = parts().overlay.find((node) => node.hasClass("modal"));
    expect(modal.getAttribute("role")).toBe("dialog");
    expect(modal.getAttribute("aria-modal")).toBe("true");
    expect(modal.getAttribute("aria-labelledby")).toBe("confirm-message");
  });

  it("moves focus to the confirm button when it opens", async () => {
    setup();
    dialog.ask("Delete?");
    await flush();
    expect(parts().ok.focused).toBeTruthy();
  });

  it("returns focus to the opener when it closes", async () => {
    setup();
    const opener = dom.createElement("button");
    opener.focus();
    dialog.ask("Delete?");
    await flush();
    parts().ok.click();
    await flush();
    expect(opener.focused).toBeTruthy();
  });

  it("returns focus to the opener when it is cancelled", async () => {
    setup();
    const opener = dom.createElement("button");
    opener.focus();
    dialog.ask("Delete?");
    await flush();
    parts().cancel.click();
    await flush();
    expect(opener.focused).toBeTruthy();
  });

  it("shows the message and resolves true when confirmed", async () => {
    setup();
    let result = null;
    dialog.ask("Delete this chat?").then((r) => { result = r; });
    await flush();
    expect(parts().overlay.hidden).toBeFalsy();
    expect(parts().message.textContent).toContain("Delete this chat?");
    parts().ok.click();
    await flush();
    expect(result).toBe(true);
    expect(parts().overlay.hidden).toBeTruthy();
  });

  it("resolves false when cancelled", async () => {
    setup();
    let result = null;
    dialog.ask("Delete this goal?").then((r) => { result = r; });
    await flush();
    parts().cancel.click();
    await flush();
    expect(result).toBe(false);
    expect(parts().overlay.hidden).toBeTruthy();
  });

  it("supports a custom confirm button label", async () => {
    setup();
    dialog.ask("Sure?", { confirmLabel: "Yes, do it" });
    await flush();
    expect(parts().ok.textContent).toBe("Yes, do it");
  });

  it("cancels when Escape is pressed while open", async () => {
    setup();
    let result = null;
    dialog.ask("Delete?").then((r) => { result = r; });
    await flush();
    parts().ok.keydown("Escape");
    await flush();
    expect(result).toBe(false);
    expect(parts().overlay.hidden).toBeTruthy();
  });

  it("returns focus to the opener when Escape cancels", async () => {
    setup();
    const opener = dom.createElement("button");
    opener.focus();
    dialog.ask("Delete?");
    await flush();
    parts().ok.keydown("Escape");
    await flush();
    expect(opener.focused).toBeTruthy();
  });

  it("Escape has no effect when the modal is closed", async () => {
    setup();
    parts().ok.keydown("Escape");
    await flush();
    expect(parts().overlay.hidden).toBeTruthy();
  });

  it("keeps Tab focus inside the modal", async () => {
    setup();
    dialog.ask("Delete?");
    await flush();
    // Focus starts on the confirm button; Tab wraps to Cancel.
    parts().ok.keydown("Tab");
    expect(parts().cancel.focused).toBeTruthy();
    // Tab again wraps back to the confirm button.
    parts().cancel.keydown("Tab");
    expect(parts().ok.focused).toBeTruthy();
  });

  it("keeps Shift+Tab focus inside the modal", async () => {
    setup();
    dialog.ask("Delete?");
    await flush();
    // Shift+Tab from the confirm button wraps to Cancel.
    parts().ok.keydown("Tab", { shiftKey: true });
    expect(parts().cancel.focused).toBeTruthy();
    // Shift+Tab again wraps back to the confirm button.
    parts().cancel.keydown("Tab", { shiftKey: true });
    expect(parts().ok.focused).toBeTruthy();
  });

  it("pulls focus back into the modal when it escapes", async () => {
    setup();
    dialog.ask("Delete?");
    await flush();
    // Simulate focus somehow leaving the modal (e.g. via assistive tech).
    const outside = dom.createElement("button");
    outside.focus();
    outside.keydown("Tab");
    // Re-entering the modal lands on the first focusable element (Cancel).
    expect(parts().cancel.focused || parts().ok.focused).toBeTruthy();
  });

  it("cancels a pending request when a new one arrives", async () => {
    setup();
    let first = null;
    dialog.ask("First?").then((r) => { first = r; });
    await flush();
    let second = null;
    dialog.ask("Second?").then((r) => { second = r; });
    await flush();
    expect(first).toBe(false);
    expect(parts().message.textContent).toContain("Second?");
    parts().ok.click();
    await flush();
    expect(second).toBe(true);
  });

  it("does not use the browser confirm() dialog", async () => {
    setup();
    // The loaded module context has no confirm/alert at all: if the app
    // ever fell back to them it would throw here.
    expect(ctx.confirm).toBeUndefined();
    expect(ctx.alert).toBeUndefined();
    let result = null;
    dialog.ask("Delete?").then((r) => { result = r; });
    await flush();
    parts().ok.click();
    await flush();
    expect(result).toBe(true);
  });
});

run();
