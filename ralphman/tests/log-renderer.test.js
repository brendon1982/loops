"use strict";

// Tests for the shared canonical log-event renderer
// (static/js/log-renderer.js): one implementation behind both log
// surfaces. These tests pin the wire-model contract the Python
// adapters (ralphman/events/log_events.py) produce: DB-sourced and
// runs-sourced events describing the same loop must render to the
// identical node structure — the consumer cannot tell (or care) which
// storage an event came from.

const { describe, it, expect, buildDom, flush, run } = require("./harness.js");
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
    // `children` is an HTMLCollection in a browser: neither Array.from
    // nor `|| []` on it is portable (Array.from of a non-iterable
    // collection throws). Index into it directly.
    const kids = [];
    for (let i = 0; i < (node.children ? node.children.length : 0); i++) {
      const sig = signature(node.children[i]);
      if (sig) kids.push(sig);
    }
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

  it("tool summary icons follow the server catalog with wrench fallback", async () => {
    setup();
    const call = { name: "read_file", arguments: '{"path": "a.py"}' };
    // Before the boot catalog lands, every summary renders the wrench.
    expect(ctx.toolCallSummary(call)).toContain("\ud83d\udd27 read_file");
    ctx.setToolIconCatalog({ read_file: "\ud83d\udcc4" });
    expect(ctx.toolCallSummary(call)).toContain("\ud83d\udcc4 read_file");
    // A name the catalog has never seen keeps the wrench fallback.
    expect(ctx.toolCallSummary({ name: "never_seen", arguments: "{}" }))
      .toContain("\ud83d\udd27 never_seen");
    // The shared log renderer routes the same lookup through the
    // collapsed bubble's summary line.
    const node = ctx.buildLogEventNode({
      seq: 1, iteration: 1, kind: "model_message", step: 1,
      payload: { content: "", tool_calls: [call] },
      created: 100,
    });
    const bubbles = node.querySelectorAll(".log-event-collapsible");
    expect(bubbles).toHaveLength(1);
    expect(bubbles[0].children[1].textContent)
      .toContain("\ud83d\udcc4 read_file");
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

  it("tags every node with its step-group key for the spacing rhythm", async () => {
    setup();
    // The model_message wrapper carries its group key ...
    const message = ctx.buildLogEventNode({
      seq: 1, iteration: 2, kind: "model_message", step: 1,
      payload: { content: "Two calls.", tool_calls: [
        { name: "run_command", arguments: '{"command": "ls"}' },
        { name: "read_file", arguments: '{"path": "a.py"}' }] },
      created: 100,
    });
    expect(message.dataset.group).toBe("2:1");
    // ... and so does every nested call bubble: the container CSS hangs
    // the tight-within-group / clear-between-groups rhythm on these.
    const bubbles = message.querySelectorAll(".log-event-collapsible");
    expect(bubbles).toHaveLength(2);
    for (const bubble of bubbles) {
      expect(bubble.dataset.group).toBe("2:1");
    }
    // A result row from the same step joins the same group ...
    const result = ctx.buildLogEventNode({
      seq: 3, iteration: 2, kind: "tool_result", step: 1,
      payload: { command: "ls", exit_code: 0, result: "ok" },
      created: 102,
    });
    expect(result.dataset.group).toBe("2:1");
    // ... while a row from a later step marks the group boundary.
    const nextStep = ctx.buildLogEventNode({
      seq: 4, iteration: 2, kind: "tool_result", step: 2,
      payload: { command: "cat a.py", exit_code: 0, result: "ok" },
      created: 103,
    });
    expect(nextStep.dataset.group).toBe("2:2");
    // An event with no step carries no group key (the container CSS
    // falls back to the uniform spacing).
    const noStep = ctx.buildLogEventNode({
      seq: 5, iteration: 1, kind: "iteration_start", step: null,
      payload: { model: "m", shell: "s" }, created: 104,
    });
    expect(noStep.dataset.group).toBeUndefined();
  });

  it("wraps nodes in a group wrapper only when the step key changes",
    async () => {
      setup();
      // The callers share a one-cell group dep across consecutive
      // build calls for the same container; the wrapper appears only
      // on a group CHANGE (the first node of the stream also counts).
      const group = { value: undefined };
      const deps = { group };
      const model1 = { seq: 1, iteration: 2, kind: "model_message",
        step: 1, payload: { content: "Let me look." }, created: 100 };
      const result1 = { seq: 2, iteration: 2, kind: "tool_result",
        step: 1, payload: { command: "ls", exit_code: 0, result: "ok" },
        created: 101 };
      const model2 = { seq: 3, iteration: 2, kind: "model_message",
        step: 2, payload: { content: "Done." }, created: 102 };
      // First event of step 1: wrapped (the stream starts a new group).
      const first = ctx.buildLogEventNode(model1, deps);
      expect(first.classList.contains("log-event-group")).toBeTruthy();
      expect(first.dataset.group).toBe("2:1");
      expect(first.children).toHaveLength(1);
      expect(first.children[0].classList.contains("log-event")).toBeTruthy();
      // A later event of the SAME step: bare, no wrapper (same-group
      // adjacency is what the tight spacing rule hangs on).
      const second = ctx.buildLogEventNode(result1, deps);
      expect(second.classList.contains("log-event-group")).toBeFalsy();
      expect(second.classList.contains("log-event")).toBeTruthy();
      expect(second.dataset.group).toBe("2:1");
      // The first event of the NEXT step: wrapped again — the wrapper
      // adjacency is what the boundary spacing rule hangs on.
      const third = ctx.buildLogEventNode(model2, deps);
      expect(third.classList.contains("log-event-group")).toBeTruthy();
      expect(third.dataset.group).toBe("2:2");
      expect(third.children).toHaveLength(1);
      expect(third.children[0].classList.contains("log-event")).toBeTruthy();
    });

  it("wraps note kinds too, and stays unwrapped without a group dep",
    async () => {
      setup();
      // Note kinds (iteration_start etc.) carry a step key like every
      // other kind, so they follow the same wrap-on-change rule.
      const group = { value: undefined };
      const note1 = ctx.buildLogEventNode(
        { seq: 1, iteration: 1, kind: "iteration_start", step: 1,
          payload: { model: "m" }, created: 10 },
        { group });
      expect(note1.classList.contains("log-event-group")).toBeTruthy();
      expect(note1.children[0].classList.contains("log-event-note")).toBeTruthy();
      const note2 = ctx.buildLogEventNode(
        { seq: 2, iteration: 1, kind: "progress_phase", step: 1,
          payload: { phase: "coding" }, created: 11 },
        { group });
      expect(note2.classList.contains("log-event-group")).toBeFalsy();
      // Without a group dep every node renders unwrapped (the pattern
      // for callers that do not track groups).
      const bare = ctx.buildLogEventNode(
        { seq: 3, iteration: 1, kind: "iteration_start", step: 1,
          payload: { model: "m" }, created: 12 });
      expect(bare.classList.contains("log-event-group")).toBeFalsy();
      expect(bare.classList.contains("log-event")).toBeTruthy();
      // An event with no step never gets a wrapper even with a dep.
      const noStep = ctx.buildLogEventNode(
        { seq: 4, iteration: 1, kind: "iteration_start", step: null,
          payload: { model: "m" }, created: 13 },
        { group: { value: undefined } });
      expect(noStep.classList.contains("log-event-group")).toBeFalsy();
    });

  it("attaches Explain / View image only to their call types", async () => {
    setup();
    // Both hooks are deps-provided: the renderer decides WHICH call
    // each hook belongs to (run_command -> Explain, read_image with a
    // usable path -> View image) and passes the event, the call entry,
    // and the collapsible node itself to the caller's hook.
    const explainCalls = [];
    const imageCalls = [];
    const deps = {
      onExplain: (...args) => { explainCalls.push(args); },
      onViewImage: (...args) => { imageCalls.push(args); },
    };
    const event = { seq: 1, iteration: 1, kind: "model_message", step: 1,
      payload: { content: "", tool_calls: [
        { name: "run_command", arguments: '{"command": "ls"}' },
        { name: "read_image", arguments: '{"path": "shots/a.png"}' },
        { name: "read_file", arguments: '{"path": "a.py"}' }] },
      created: 100 };
    const node = ctx.buildLogEventNode(event, deps);
    const bubbles = node.querySelectorAll(".log-event-collapsible");
    expect(bubbles).toHaveLength(3);
    // The run_command bubble: Explain yes, View image no.
    expect(bubbles[0].querySelector(".log-event-explain")).toBeTruthy();
    expect(bubbles[0].querySelector(".log-event-view-image")).toBeNull();
    // The read_image bubble: View image yes, Explain no.
    expect(bubbles[1].querySelector(".log-event-view-image")).toBeTruthy();
    expect(bubbles[1].querySelector(".log-event-explain")).toBeNull();
    // Neither tool's action on an unrelated tool.
    expect(bubbles[2].querySelector(".log-event-explain")).toBeNull();
    expect(bubbles[2].querySelector(".log-event-view-image")).toBeNull();
    // A read_image call WITHOUT a usable path gets no View image: the
    // route has nothing to open for it.
    const noPath = ctx.buildLogEventNode({ seq: 2, iteration: 1,
      kind: "model_message", step: 2,
      payload: { content: "", tool_calls: [
        { name: "read_image", arguments: "{}" }] },
      created: 101 }, deps);
    expect(noPath.querySelector(".log-event-view-image")).toBeNull();
    // The hook contract: the click runs the deps hook with the event,
    // the call entry, and an options object carrying the bubble node.
    bubbles[0].querySelector(".log-event-explain").click();
    expect(explainCalls).toHaveLength(1);
    expect(explainCalls[0][0]).toBe(event);
    expect(explainCalls[0][1].name).toBe("run_command");
    expect(explainCalls[0][2].node).toBe(bubbles[0]);
    bubbles[1].querySelector(".log-event-view-image").click();
    expect(imageCalls).toHaveLength(1);
    expect(imageCalls[0][2].node).toBe(bubbles[1]);
  });

  it("disables the action button while its hook promise is pending", async () => {
    setup();
    // The pending marker: the button is disabled for the hook's
    // lifetime and a click while disabled never re-runs the hook.
    let resolveHook;
    const seen = [];
    const deps = {
      onExplain: (...args) => {
        seen.push(args);
        return new Promise((resolve) => { resolveHook = resolve; });
      },
    };
    const node = ctx.buildLogEventNode({ seq: 1, iteration: 1,
      kind: "model_message", step: 1,
      payload: { content: "", tool_calls: [
        { name: "run_command", arguments: '{"command": "ls"}' }] },
      created: 100 }, deps);
    const btn = node.querySelector(".log-event-explain");
    btn.click();
    expect(seen).toHaveLength(1);
    expect(btn.disabled).toBeTruthy();
    // A second click while pending: the guard drops it.
    btn.click();
    expect(seen).toHaveLength(1);
    resolveHook();
    await flush();
    expect(btn.disabled).toBeFalsy();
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
