"use strict";

// Tests for the shared canonical log-event renderer
// (static/js/log-renderer.js): one implementation behind both log
// surfaces. These tests pin the wire-model contract the Python
// adapters (ralphman/log_events.py) produce: DB-sourced and
// runs-sourced events describing the same loop must render to the
// identical node structure — the consumer cannot tell (or care) which
// storage an event came from.

const { describe, it, expect, buildDom, run } = require("./harness.js");
const { loadClientModules, assembleIndexHtml } = require("./load.js");

const INDEX_HTML = assembleIndexHtml();

describe("Shared log-event renderer", () => {
  let dom, ctx;

  function setup() {
    dom = buildDom(INDEX_HTML);
    ctx = loadClientModules();
    ctx.document = dom;
  }

  // A normalized structural signature of the rendered tree: tag, class
  // list, text, hidden flag. Recurses children, stops at text leaves.
  function signature(node) {
    if (!node) return null;
    const kids = Array.from(node.children || []).map(signature).filter(Boolean);
    return {
      tag: node.tagName,
      cls: (node.classList ? Array.from(node.classList) : []).slice().sort(),
      text: node.textContent,
      hidden: Boolean(node.hidden),
      kids,
    };
  }

  // The same signature for a legacy JSONL event list: fold each line
  // through the runs adapter's contract (assistant -> model_message,
  // OpenAI-shaped calls flattened, seq/created null) exactly as
  // log_events.canonical_jsonl_event does on the server.
  function foldLegacy(lines) {
    return lines.map((line) => {
      const payload = {};
      for (const key of Object.keys(line)) {
        if (["event", "iteration", "step"].includes(key)) continue;
        payload[key] = line[key];
      }
      let kind = line.event;
      if (kind === "assistant") {
        kind = "model_message";
        if (Array.isArray(payload.tool_calls)) {
          payload.tool_calls = payload.tool_calls.map((call) => {
            const fn = call.function || {};
            return { name: fn.name || call.name || "",
              arguments: fn.arguments !== undefined
                ? fn.arguments : call.arguments };
          });
        }
      }
      return { seq: null, iteration: line.iteration, kind,
        step: line.step === undefined ? null : line.step,
        payload, created: null };
    });
  }

  it("renders DB-sourced and runs-sourced events identically", async () => {
    setup();
    // The DB-sourced canonical events, as the goal-DB adapter emits
    // them: embedded OpenAI-shaped call flattened, seq/created kept.
    const dbCanonical = [
      { seq: 1, iteration: 1, kind: "model_message", step: 1,
        payload: { content: "Let me look.", tool_calls: [
          { name: "run_command", arguments: '{"command": "ls"}' }] },
        created: 100 },
      { seq: 2, iteration: 1, kind: "tool_call", step: 2,
        payload: { name: "run_command",
          arguments: '{"command": "ls"}' },
        created: 101 },
    ];
    // The same loop, JSONL-sourced: old-loop naming, OpenAI-shaped
    // calls, no seq/created.
    const runsCanonical = foldLegacy([
      { event: "assistant", iteration: 1, step: 1,
        content: "Let me look.",
        tool_calls: [{ id: "call_1_0", type: "function",
          function: { name: "run_command",
            arguments: '{"command": "ls"}' } }] },
      { event: "tool_call", iteration: 1, step: 2,
        name: "run_command", arguments: { command: "ls" } },
    ]);
    const dbNodes = dbCanonical.map((event) => ctx.buildLogEventNode(event));
    const runsNodes = runsCanonical.map((event) => ctx.buildLogEventNode(event));
    expect(dbNodes.filter(Boolean)).toHaveLength(1);
    expect(runsNodes.filter(Boolean)).toHaveLength(1);
    expect(signature(dbNodes[0])).toEqual(signature(runsNodes[0]));
  });

  it("renders one bubble per tool call, embedded only", async () => {
    setup();
    const node = ctx.buildLogEventNode({
      seq: 1, iteration: 1, kind: "model_message", step: 1,
      payload: { content: "Two calls.", tool_calls: [
        { name: "run_command", arguments: '{"command": "ls"}' },
        { name: "read_file", arguments: '{"path": "a.py"}' }] },
      created: 100,
    });
    const bubbles = node.querySelectorAll(".log-event-collapsible");
    expect(bubbles).toHaveLength(2);
    expect(bubbles[0].children[1].textContent).toContain("run_command");
    expect(bubbles[1].children[1].textContent).toContain("read_file");
    // The standalone executed call renders nothing (dedupe: the call
    // above already renders it).
    expect(ctx.buildLogEventNode({
      seq: 2, iteration: 1, kind: "tool_call", step: 2,
      payload: { name: "run_command", command: "ls" },
      created: 101,
    })).toBeNull();
  });

  it("skips system_prompt and unknown kinds", async () => {
    setup();
    expect(ctx.buildLogEventNode({
      seq: 0, iteration: 0, kind: "system_prompt", step: null,
      payload: { content: "You are Ralph." }, created: 50,
    })).toBeNull();
    expect(ctx.buildLogEventNode({
      seq: 9, iteration: 1, kind: "mystery_kind", step: null,
      payload: {}, created: 99,
    })).toBeNull();
  });

  it("shares one note-text mapping across viewers", async () => {
    setup();
    // Every log-only kind renders through the single logNoteText
    // mapping; both surfaces import the same function (no per-viewer
    // copy left).
    expect(ctx.logNoteText("progress_phase", {}))
      .toBe("Progress phase: updating PROGRESS.md.");
    expect(ctx.logNoteText("step_limit", {})).toBe("Step limit reached.");
    expect(ctx.logNoteText("max_iterations", {}))
      .toBe("Maximum iterations reached.");
    expect(ctx.logNoteText("stopped", { reason: "cancel requested" }))
      .toBe("Loop stopped (cancel requested).");
    expect(ctx.logNoteText("complete_ignored", {}))
      .toBe("Complete marker ignored (not the final step).");
    const node = ctx.buildLogEventNode({
      seq: null, iteration: 2, kind: "step_limit", step: 5,
      payload: {}, created: null,
    });
    expect(node.hasClass("log-event")).toBeTruthy();
    expect(node.hasClass("log-event-note")).toBeTruthy();
    expect(node.textContent).toContain("Step limit reached.");
  });

  it("tracks expansion through deps, keyed by seq", async () => {
    setup();
    const remembered = new Set([7]);
    const deps = {
      isExpanded: (seq) => remembered.has(seq),
      rememberExpanded: (seq) => remembered.add(seq),
    };
    const event = { seq: 7, iteration: 1, kind: "tool_result", step: 1,
      payload: { command: "ls", exit_code: 0, result: "ok" },
      created: 102 };
    const node = ctx.buildLogEventNode(event, deps);
    const detail = node.querySelector(".log-event-detail");
    // Deps say seq 7 was already expanded: the detail renders open.
    expect(detail.hidden).toBeFalsy();
    // A fresh seq renders collapsed, and clicking the summary
    // remembers the expansion through deps.
    const collapsed = ctx.buildLogEventNode(
      Object.assign({}, event, { seq: 8 }), deps);
    const collapsedDetail = collapsed.querySelector(".log-event-detail");
    expect(collapsedDetail.hidden).toBeTruthy();
    // A click on the summary button expands (makeToggle); the deps
    // remember the expansion keyed by seq.
    collapsed.querySelector(".log-event-summary").click();
    expect(collapsedDetail.hidden).toBeFalsy();
    expect(remembered.has(8)).toBe(true);
    // A click on the bubble itself (not the summary button) also
    // expands — the board's whole-bubble click pattern.
    const viaBubble = ctx.buildLogEventNode(
      Object.assign({}, event, { seq: 9 }), deps);
    const viaBubbleDetail = viaBubble.querySelector(".log-event-detail");
    expect(viaBubbleDetail.hidden).toBeTruthy();
    viaBubble.click();
    expect(viaBubbleDetail.hidden).toBeFalsy();
    expect(remembered.has(9)).toBe(true);
    // Without deps, everything starts collapsed and stays that way.
    const plain = ctx.buildLogEventNode(event);
    expect(plain.querySelector(".log-event-detail").hidden).toBeTruthy();
    // Clicking a collapsible that was rendered without deps still
    // toggles locally (the Logs view's fresh-render pattern: no
    // rememberExpanded means a re-render resets, not the click).
    plain.querySelector(".log-event-summary").click();
    expect(plain.querySelector(".log-event-detail").hidden).toBeFalsy();
  });
});

run();
