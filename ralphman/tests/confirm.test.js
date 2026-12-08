"use strict";

// Tests for the in-app confirmation dialogue (static/js/confirm.js):
// it replaces the browser's blocking confirm() dialog.

const { describe, it, expect, buildDom, run, flush } = require("./harness.js");
const { loadClientModules, assembleIndexHtml } = require("./load.js");
const fs = require("fs");
const path = require("path");

const INDEX_HTML = assembleIndexHtml();

describe("Confirm dialogue", () => {
  let dom, ctx, confirmModule;

  function setup() {
    dom = buildDom(INDEX_HTML);
    ctx = loadClientModules();
    ctx.document = dom;
    const el = {
      confirmOverlay: dom.getElementById("confirm-overlay"),
      confirmMessage: dom.getElementById("confirm-message"),
      confirmOk: dom.getElementById("confirm-ok"),
      confirmCancel: dom.getElementById("confirm-cancel"),
    };
    confirmModule = ctx.createConfirmModule({ el });
    confirmModule.wire();
  }

  it("is hidden until a confirmation is requested", () => {
    setup();
    expect(dom.getElementById("confirm-overlay").hidden).toBeTruthy();
  });

  it("is marked up as a modal dialog labelled by its message", () => {
    setup();
    const modal = dom.getElementById("confirm-overlay")
      .find((node) => node.hasClass("modal"));
    expect(modal.getAttribute("role")).toBe("dialog");
    expect(modal.getAttribute("aria-modal")).toBe("true");
    expect(modal.getAttribute("aria-labelledby")).toBe("confirm-message");
  });

  it("moves focus to the confirm button when it opens", async () => {
    setup();
    confirmModule.ask("Delete?");
    await flush();
    expect(dom.getElementById("confirm-ok").focused).toBeTruthy();
  });

  it("returns focus to the opener when it closes", async () => {
    setup();
    const opener = dom.createElement("button");
    dom.activeElement = opener;
    confirmModule.ask("Delete?");
    await flush();
    dom.getElementById("confirm-ok").click();
    await flush();
    expect(opener.focused).toBeTruthy();
  });

  it("returns focus to the opener when it is cancelled", async () => {
    setup();
    const opener = dom.createElement("button");
    dom.activeElement = opener;
    confirmModule.ask("Delete?");
    await flush();
    dom.getElementById("confirm-cancel").click();
    await flush();
    expect(opener.focused).toBeTruthy();
  });

  it("shows the message and resolves true when confirmed", async () => {
    setup();
    let result = null;
    confirmModule.ask("Delete this chat?").then((r) => { result = r; });
    await flush();
    expect(dom.getElementById("confirm-overlay").hidden).toBeFalsy();
    expect(dom.getElementById("confirm-message").textContent)
      .toContain("Delete this chat?");
    dom.getElementById("confirm-ok").click();
    await flush();
    expect(result).toBe(true);
    expect(dom.getElementById("confirm-overlay").hidden).toBeTruthy();
  });

  it("resolves false when cancelled", async () => {
    setup();
    let result = null;
    confirmModule.ask("Delete this goal?").then((r) => { result = r; });
    await flush();
    dom.getElementById("confirm-cancel").click();
    await flush();
    expect(result).toBe(false);
    expect(dom.getElementById("confirm-overlay").hidden).toBeTruthy();
  });

  it("supports a custom confirm button label", async () => {
    setup();
    confirmModule.ask("Sure?", { confirmLabel: "Yes, do it" });
    await flush();
    expect(dom.getElementById("confirm-ok").textContent)
      .toBe("Yes, do it");
  });

  it("cancels when Escape is pressed while open", async () => {
    setup();
    let result = null;
    confirmModule.ask("Delete?").then((r) => { result = r; });
    await flush();
    dom.getElementById("confirm-ok").keydown("Escape");
    await flush();
    expect(result).toBe(false);
    expect(dom.getElementById("confirm-overlay").hidden).toBeTruthy();
  });

  it("returns focus to the opener when Escape cancels", async () => {
    setup();
    const opener = dom.createElement("button");
    opener.focus();
    confirmModule.ask("Delete?");
    await flush();
    dom.getElementById("confirm-ok").keydown("Escape");
    await flush();
    expect(opener.focused).toBeTruthy();
  });

  it("Escape has no effect when the modal is closed", async () => {
    setup();
    dom.getElementById("confirm-ok").keydown("Escape");
    await flush();
    expect(dom.getElementById("confirm-overlay").hidden).toBeTruthy();
  });

  it("keeps Tab focus inside the modal", async () => {
    setup();
    confirmModule.ask("Delete?");
    await flush();
    // Focus starts on the confirm button; Tab wraps to Cancel.
    dom.getElementById("confirm-ok").keydown("Tab");
    expect(dom.getElementById("confirm-cancel").focused).toBeTruthy();
    // Tab again wraps back to the confirm button.
    dom.getElementById("confirm-cancel").keydown("Tab");
    expect(dom.getElementById("confirm-ok").focused).toBeTruthy();
  });

  it("keeps Shift+Tab focus inside the modal", async () => {
    setup();
    confirmModule.ask("Delete?");
    await flush();
    // Shift+Tab from the confirm button wraps to Cancel.
    dom.getElementById("confirm-ok").keydown("Tab", { shiftKey: true });
    expect(dom.getElementById("confirm-cancel").focused).toBeTruthy();
    // Shift+Tab again wraps back to the confirm button.
    dom.getElementById("confirm-cancel").keydown("Tab", { shiftKey: true });
    expect(dom.getElementById("confirm-ok").focused).toBeTruthy();
  });

  it("pulls focus back into the modal when it escapes", async () => {
    setup();
    confirmModule.ask("Delete?");
    await flush();
    // Simulate focus somehow leaving the modal (e.g. via assistive tech).
    const outside = dom.createElement("button");
    outside.focus();
    outside.keydown("Tab");
    expect(dom.getElementById("confirm-ok").focused).toBeTruthy();
  });

  it("does not use the browser confirm() dialog", async () => {
    setup();
    // The loaded module context has no confirm/alert at all: if the app
    // ever fell back to them it would throw here.
    expect(ctx.confirm).toBeUndefined();
    expect(ctx.alert).toBeUndefined();
    let result = null;
    confirmModule.ask("Delete?").then((r) => { result = r; });
    await flush();
    dom.getElementById("confirm-ok").click();
    await flush();
    expect(result).toBe(true);
  });
});

run();
