"use strict";

// Tests for the per-call tool-action affordance the shared log
// renderer draws on tool-call bubbles (static/js/log-renderer.js):
// the three-dots gating on the call's type actions, the menu opening
// from a dots click and from a right-click at the cursor, and the
// row-run contract through the surface hooks. Split out of
// log-renderer.test.js (the wire-model contract suite stays there).

const { describe, it, expect, buildDom, run } = require("./harness.js");
const { loadClientModules, assembleIndexHtml } = require("./load.js");

const INDEX_HTML = assembleIndexHtml();

describe("Log renderer: per-call action affordance", () => {
  let dom, ctx;

  function setup() {
    dom = buildDom(INDEX_HTML);
    ctx = loadClientModules();
    ctx.document = dom;
  }

  it("gates the per-call affordance on the call's type actions", async () => {
    setup();
    // The affordance is deps-driven: a bubble carries the three-dots
    // marker only when the caller supplied the hook for that call's
    // type (run_command + onExplain, read_image with a usable path +
    // onViewImage). An unsupported tool, a hookless render, or a
    // read_image with no path gets NO dead affordance.
    const deps = { onExplain: () => {}, onViewImage: () => {},
      openCallMenu: () => {} };
    const event = { seq: 1, iteration: 1, kind: "model_message", step: 1,
      payload: { content: "", tool_calls: [
        { name: "run_command", arguments: '{"command": "ls"}' },
        { name: "read_image", arguments: '{"path": "shots/a.png"}' },
        { name: "read_file", arguments: '{"path": "a.py"}' }] },
      created: 100 };
    const node = ctx.buildLogEventNode(event, deps);
    const bubbles = node.querySelectorAll(".log-event-collapsible");
    expect(bubbles).toHaveLength(3);
    // A supported call: the dots marker leads the children and the
    // bubble is marked so the CSS can reserve space for it.
    for (const idx of [0, 1]) {
      const dots = bubbles[idx].querySelector(".log-call-dots");
      expect(dots).toBeTruthy();
      expect(bubbles[idx].children[0]).toBe(dots);
      expect(bubbles[idx].classList.contains("has-call-actions")).toBeTruthy();
      expect(dots.getAttribute("aria-label")).toBe("Tool actions");
      expect(dots.getAttribute("title")).toBe("Tool actions");
    }
    // An unsupported tool: no dots, no class marker.
    expect(bubbles[2].querySelector(".log-call-dots")).toBeNull();
    expect(bubbles[2].classList.contains("has-call-actions")).toBeFalsy();
    // A read_image call WITHOUT a usable path: the route has nothing
    // to open for it, so no affordance.
    const noPath = ctx.buildLogEventNode({ seq: 2, iteration: 1,
      kind: "model_message", step: 2,
      payload: { content: "", tool_calls: [
        { name: "read_image", arguments: "{}" }] },
      created: 101 }, deps);
    expect(noPath.querySelector(".log-call-dots")).toBeNull();
    // A hookless render never draws dots, even for a supported call.
    const hookless = ctx.buildLogEventNode({ seq: 3, iteration: 1,
      kind: "model_message", step: 3,
      payload: { content: "", tool_calls: [
        { name: "run_command", arguments: '{"command": "ls"}' }] },
      created: 102 });
    expect(hookless.querySelector(".log-call-dots")).toBeNull();
    // A tool_result event is not a call bubble: no affordance.
    const result = ctx.buildLogEventNode({ seq: 4, iteration: 1,
      kind: "tool_result", step: 3,
      payload: { command: "ls", exit_code: 0, result: "ok" },
      created: 103 }, deps);
    expect(result.querySelector(".log-call-dots")).toBeNull();
  });

  it("the dots open the type-actions menu without toggling expansion", async () => {
    setup();
    // The dots' click contract: the caller's menu seam receives the
    // dots as the anchor plus the call's rows, the event stops there
    // (it must not toggle expansion nor reach the document-level menu
    // dismissal), and the bubble's detail stays collapsed.
    const opens = [];
    const deps = { onExplain: () => {}, onViewImage: () => {},
      openCallMenu: (anchor, actions) => { opens.push([anchor, actions]); } };
    const node = ctx.buildLogEventNode({ seq: 1, iteration: 1,
      kind: "model_message", step: 1,
      payload: { content: "", tool_calls: [
        { name: "run_command", arguments: '{"command": "ls"}' },
        { name: "read_image", arguments: '{"path": "shots/a.png"}' }] },
      created: 100 }, deps);
    const bubbles = node.querySelectorAll(".log-event-collapsible");
    // The harness's click() builds its own event object (internal to
    // the call), so stopPropagation is observed through propagation:
    // a spy on the bubble must NOT fire, while the document-level
    // spy (the menu-dismissal seam) must.
    let bubbleFired = 0;
    let documentFired = 0;
    bubbles[0].addEventListener("click", () => { bubbleFired += 1; });
    dom.addEventListener("click", () => { documentFired += 1; });
    const dots = bubbles[0].querySelector(".log-call-dots");
    dots.click();
    expect(opens).toHaveLength(1);
    expect(opens[0][0]).toBe(dots);
    expect(opens[0][1].map((r) => r.label).join(",")).toBe("Explain");
    expect(bubbleFired).toBe(0);
    expect(documentFired).toBe(0);
    expect(bubbles[0].querySelector(".log-event-detail").hidden).toBeTruthy();
    // The image call's menu carries its own row.
    bubbles[1].querySelector(".log-call-dots").click();
    expect(opens).toHaveLength(2);
    expect(opens[1][1].map((r) => r.label).join(",")).toBe("View image");
  });

  it("right-click opens the same menu at the cursor", async () => {
    setup();
    // The contextmenu contract on a call bubble: the native menu is
    // suppressed (defaultPrevented), the event does not bubble to the
    // document dismissal, and the menu seam receives a {x, y} point
    // from the cursor. An action-less bubble never wires the handler:
    // its right-click stays native.
    const opens = [];
    const deps = { onExplain: () => {},
      openCallMenu: (anchor, actions) => { opens.push([anchor, actions]); } };
    const node = ctx.buildLogEventNode({ seq: 1, iteration: 1,
      kind: "model_message", step: 1,
      payload: { content: "", tool_calls: [
        { name: "run_command", arguments: '{"command": "ls"}' },
        { name: "read_file", arguments: '{"path": "a.py"}' }] },
      created: 100 }, deps);
    const bubbles = node.querySelectorAll(".log-event-collapsible");
    // The harness dispatchEvent takes the event object itself (with a
    // `type`), not a (type, event) pair: preventDefault/stopPropagation
    // are the test's own (the shim fills neither), defaultPrevented is
    // what the renderer's preventDefault flips.
    const menu = { type: "contextmenu", clientX: 120, clientY: 240,
      defaultPrevented: false, _stopped: false,
      preventDefault: () => { menu.defaultPrevented = true; },
      stopPropagation: () => { menu._stopped = true; } };
    bubbles[0].dispatchEvent(menu);
    expect(opens).toHaveLength(1);
    expect(typeof opens[0][0].x).toBe("number");
    expect(opens[0][0].x).toBe(120);
    expect(opens[0][0].y).toBe(240);
    expect(opens[0][1].map((r) => r.label).join(",")).toBe("Explain");
    expect(menu.defaultPrevented).toBe(true);
    expect(menu._stopped).toBe(true);
    // The unsupported tool's bubble: no handler wired, nothing opens,
    // and the native menu is not suppressed. dispatchEvent takes one
    // event object (the `type` travels inside it).
    const menu2 = { type: "contextmenu", clientX: 120, clientY: 240,
      defaultPrevented: false, _stopped: false,
      preventDefault: () => { menu2.defaultPrevented = true; },
      stopPropagation: () => { menu2._stopped = true; } };
    bubbles[1].dispatchEvent(menu2);
    expect(opens).toHaveLength(1);
    expect(menu2.defaultPrevented).toBe(false);
    expect(menu2._stopped).toBeFalsy();
  });

  it("a menu row runs its action with the event, call, and bubble node", async () => {
    setup();
    // The row-run contract: each row closes through the surface's
    // hook with the event, the call entry, and an options object
    // carrying the collapsible node — the node the affordance was
    // built around (the renderer fills the self box before any
    // handler can run, so the hook never sees a null node).
    const explainCalls = [];
    const imageCalls = [];
    const deps = {
      onExplain: (...args) => { explainCalls.push(args); },
      onViewImage: (...args) => { imageCalls.push(args); },
    };
    const opens = [];
    deps.openCallMenu = (anchor, actions) => { opens.push(actions); };
    const event = { seq: 1, iteration: 1, kind: "model_message", step: 1,
      payload: { content: "", tool_calls: [
        { name: "run_command", arguments: '{"command": "ls"}' },
        { name: "read_image", arguments: '{"path": "shots/a.png"}' }] },
      created: 100 };
    const node = ctx.buildLogEventNode(event, deps);
    const bubbles = node.querySelectorAll(".log-event-collapsible");
    bubbles[0].querySelector(".log-call-dots").click();
    opens[0][0].run();
    expect(explainCalls).toHaveLength(1);
    expect(explainCalls[0][0]).toBe(event);
    expect(explainCalls[0][1].name).toBe("run_command");
    expect(explainCalls[0][2].node).toBe(bubbles[0]);
    bubbles[1].querySelector(".log-call-dots").click();
    opens[1][0].run();
    expect(imageCalls).toHaveLength(1);
    expect(imageCalls[0][0]).toBe(event);
    expect(imageCalls[0][1].name).toBe("read_image");
    expect(imageCalls[0][2].node).toBe(bubbles[1]);
  });
});

run();
