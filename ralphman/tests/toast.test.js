"use strict";

// Tests for the app-wide toast notification host: the <toast-host>
// custom element (static/js/toast.js) and the global toast() function.
//
// Timer control: the element resolves its scheduler per toast via the
// window._toastScheduler hook (the scheduleScroll deferral seam
// convention). Each test installs a queue shim before showing any
// toast, so no real timer is ever waited on: "firing" a toast's
// dismissal is a queue drain.

const { describe, it, expect, buildDom, run, flush } = require("./harness.js");
const { loadClientModules, assembleIndexHtml } = require("./load.js");

const INDEX_HTML = assembleIndexHtml();

describe("Toast host", () => {
  let dom, ctx, host, timers;

  // A queue-based timer shim: schedule() records a closure, fire()
  // drains it (like a timer elapsing). cancel() drops a pending entry,
  // mirroring clearTimeout's effect on the queue.
  function makeTimerShim() {
    const queue = [];
    return {
      schedule(fn) { queue.push(fn); },
      cancel(fn) {
        const i = queue.indexOf(fn);
        if (i !== -1) queue.splice(i, 1);
      },
      // Snapshot-based drain: only the callbacks queued at the moment
      // of the fire() run (one "timer elapse"); a callback that schedules
      // a follow-up (e.g. the fade's removal timer) waits for the next
      // fire(), mirroring real timer semantics.
      fire() {
        const batch = queue.splice(0);
        for (const fn of batch) fn();
      },
      pending() { return queue.length; },
    };
  }

  // Installs the shim on the context's window, loads the modules, then
  // builds the DOM: buildDom upgrades the <toast-host> tag, and the
  // element's constructor picks up the shim installed here.
  function setup() {
    timers = makeTimerShim();
    ctx = loadClientModules();
    ctx.window._toastScheduler = timers.schedule;
    ctx.window._toastCanceller = timers.cancel;
    dom = buildDom(INDEX_HTML);
    ctx.document = dom;
    host = dom.querySelector("toast-host");
  }

  // The toast cards live in the element's shadow root.
  function cards() {
    return host.shadowRoot.querySelector(".toast-stack").children;
  }

  function stack() {
    return host.shadowRoot.querySelector(".toast-stack");
  }

  function texts() {
    return Array.prototype.map.call(cards(), (card) =>
      card.querySelector(".toast-text").textContent);
  }

  it("starts with an empty stack", () => {
    setup();
    expect(cards()).toHaveLength(0);
  });

  it("announces toasts politely (role=status, aria-live=polite)", () => {
    setup();
    expect(stack().getAttribute("role")).toBe("status");
    expect(stack().getAttribute("aria-live")).toBe("polite");
  });

  it("appends a toast with the text and default info severity", () => {
    setup();
    host.show("hi");
    expect(cards()).toHaveLength(1);
    expect(cards()[0].querySelector(".toast-text").textContent).toBe("hi");
    expect(cards()[0].hasClass("info")).toBeTruthy();
  });

  it("applies the severity class for warning and error", () => {
    setup();
    host.show("careful", "warning");
    host.show("broken", "error");
    expect(cards()).toHaveLength(2);
    expect(cards()[0].hasClass("warning")).toBeTruthy();
    expect(cards()[1].hasClass("error")).toBeTruthy();
  });

  it("applies the success severity class", () => {
    setup();
    host.show("saved", "success");
    expect(cards()[0].hasClass("success")).toBeTruthy();
  });

  it("normalizes an unknown severity to info", () => {
    setup();
    host.show("weird", "bogus");
    expect(cards()[0].hasClass("info")).toBeTruthy();
  });

  it("writes the toast text as text (never parsed as markup)", () => {
    setup();
    host.show("<script>alert(1)</script>");
    // The text node round-trips verbatim; no element was created from it.
    expect(cards()[0].querySelector(".toast-text").textContent)
      .toBe("<script>alert(1)</script>");
    expect(cards()[0].querySelectorAll("script")).toHaveLength(0);
  });

  it("an info toast disappears once its timer fires", () => {
    setup();
    host.show("hi", "info");
    expect(cards()).toHaveLength(1);
    timers.fire(); // lifetime elapses: fade starts
    expect(cards()[0].hasClass("fading")).toBeTruthy();
    timers.fire(); // fade completes: removed
    expect(cards()).toHaveLength(0);
  });

  it("a success toast disappears once its timer fires", () => {
    setup();
    host.show("saved", "success");
    timers.fire();
    timers.fire();
    expect(cards()).toHaveLength(0);
  });

  it("a warning toast persists past the lifetime and has a close button", () => {
    setup();
    host.show("careful", "warning");
    expect(timers.pending()).toBe(0); // no auto-dismiss timer scheduled
    timers.fire(); // nothing pending: the toast is untouched
    expect(cards()).toHaveLength(1);
    expect(cards()[0].hasClass("warning")).toBeTruthy();
    const close = cards()[0].querySelector(".toast-close");
    expect(close).toBeTruthy();
    expect(close.getAttribute("aria-label")).toBeTruthy();
    expect(close.getAttribute("title")).toBeTruthy();
  });

  it("an error toast dismisses via its close button", () => {
    setup();
    host.show("broken", "error");
    const close = cards()[0].querySelector(".toast-close");
    close.click();
    expect(cards()).toHaveLength(0);
  });

  it("a warning toast dismisses via its close button", () => {
    setup();
    host.show("careful", "warning");
    cards()[0].querySelector(".toast-close").click();
    expect(cards()).toHaveLength(0);
  });

  it("an info toast has no close button (it auto-dismisses)", () => {
    setup();
    host.show("hi", "info");
    expect(cards()[0].querySelector(".toast-close")).toBeFalsy();
  });

  it("stacks toasts in order: oldest first, newest last", () => {
    setup();
    host.show("first", "info");
    host.show("second", "warning");
    host.show("third", "error");
    expect(texts()).toEqual(["first", "second", "third"]);
  });

  it("keeps the order stable when one toast is dismissed", () => {
    setup();
    host.show("first", "warning");
    host.show("second", "error");
    host.show("third", "warning");
    // Dismiss the oldest: the rest keep their relative order.
    cards()[0].querySelector(".toast-close").click();
    expect(texts()).toEqual(["second", "third"]);
  });

  it("a dismissed-in-flight transient toast is not removed twice", () => {
    setup();
    // An info toast cannot be dismissed manually (no close button), but
    // its removal must be idempotent: after the fade completes the card
    // is gone, and draining the queue again is a no-op (a second
    // removeChild on an already-detached card would throw).
    host.show("hi", "info");
    timers.fire(); // lifetime elapses: fade starts
    expect(cards()).toHaveLength(1);
    timers.fire(); // fade completes: removed
    expect(cards()).toHaveLength(0);
    timers.fire(); // empty queue: no-op, nothing throws
    expect(cards()).toHaveLength(0);
  });

  it("the 5th persistent toast drops the oldest persistent card", () => {
    setup();
    host.show("one", "error");
    host.show("two", "warning");
    host.show("three", "error");
    host.show("four", "warning");
    host.show("five", "error");
    // The cap holds at four persistent cards; the OLDEST is dropped
    // immediately (no fade) so the corner never buries under them.
    expect(texts()).toEqual(["two", "three", "four", "five"]);
    // A burst past the cap keeps the stack bounded, not growing.
    host.show("six", "error");
    expect(cards()).toHaveLength(4);
    expect(texts()).toEqual(["three", "four", "five", "six"]);
  });

  it("transient toasts are not capped and survive the persistent cap", () => {
    setup();
    // A transient flood: no cap applies to self-clearing toasts.
    for (let i = 0; i < 8; i++) host.show("hi " + i, "info");
    expect(cards()).toHaveLength(8);
    // Persistent toasts beyond the cap are among THEMSELVES: the
    // transient cards are neither counted by the cap nor dropped for
    // it. Overflow drops the oldest persistent ("warn") only.
    host.show("warn", "warning");
    host.show("err", "error");
    host.show("w2", "warning");
    host.show("e2", "error");
    // The 5th persistent toast overflows the cap: only "warn" (the
    // oldest persistent) is dropped; every transient card stays.
    host.show("e3", "error");
    expect(texts()).toEqual([
      "hi 0", "hi 1", "hi 2", "hi 3", "hi 4", "hi 5", "hi 6", "hi 7",
      "err", "w2", "e2", "e3",
    ]);
  });

  it("the global toast() shows a toast on the mounted host", () => {
    setup();
    const returned = ctx.toast("via global", "info");
    expect(returned).toBe(host);
    expect(cards()).toHaveLength(1);
    expect(cards()[0].querySelector(".toast-text").textContent)
      .toBe("via global");
  });

  it("the host element contributes no layout size", () => {
    setup();
    // The zero-size invariant lives in the shadow CSS (:host width/height
    // 0); the fake DOM ignores CSS, so assert the rule's presence.
    const style = host.shadowRoot.querySelector("style");
    expect(style).toBeTruthy();
    // style.textContent: the fragment parser stores text on _text, not
    // via the innerHTML setter.
    expect(style.textContent).toContain("width: 0");
    expect(style.textContent).toContain("height: 0");
  });

  it("the stack is anchored fixed above the confirm modal", () => {
    setup();
    // z-index ordering invariant: board dialogs 95, confirm modal 100,
    // toasts 110. The fake DOM ignores CSS, so assert the rule text.
    const style = host.shadowRoot.querySelector("style");
    expect(style.textContent).toContain("position: fixed");
    expect(style.textContent).toContain("z-index: 110");
  });
});

run();