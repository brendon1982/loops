"use strict";

// Tests for the chat view's subagents dialog (static/js/
// chat-subagents.js + the chat.js/chat-stream.js wiring): the header
// button's visibility rule (and the delete button's fixed position in
// the cluster), the run-rail selection (the goal dialog's iteration-
// rail control), the Log / Result / Prompt view switch (the brief
// rides the Prompt view, the error the Log view, the delivered report
// or the placeholder the Result view), and the live
// `subagent_message` patch path.

const { describe, it, expect, flush, run } = require("./harness.js");
const { CHAT_C1, chatsFixture } = require("./chat-test-helpers.js");

// One run record per the server's shape (chats/subagent_runs.py
// _run_from_row): the list endpoint returns them oldest start first.
function runFixture(overrides) {
  return Object.assign({
    id: "r1", chat_id: "c1", brief: "Investigate the flaky test",
    label: "flaky-hunter", status: "complete", iterations: 3,
    tokens_in: 100, tokens_out: 50,
    report: {
      summary: "The flake was a missing await.",
      files_touched: ["tests/test_x.py"],
      test_results: "all passed",
      open_questions: ["Should we also fix test_y?"],
    },
    error: null, interruptions: 0, tool_call_id: "call_1",
    started: 1000, finished: 2000,
  }, overrides || {});
}

// One projected event row per the server's projection shape
// (chats/subagent_projection.py): {seq, run_id, iteration, kind,
// step: null, payload, created}. The default kind is "tool_result",
// whose payload carries {result} (plus the optional command /
// exit_code): the shared renderer (log-renderer.js buildLogEventNode)
// reads exactly those fields. The projection's vocabulary is
// model_message / tool_result / user_message / system.
function eventFixture(overrides) {
  return Object.assign({
    seq: 1, run_id: "r1", iteration: 1, kind: "tool_result",
    step: null,
    payload: { result: "Looking into it." },
    created: 1000,
  }, overrides || {});
}

const EVENTS_R1 = {
  runId: "r1", chatId: "c1", afterSeq: 0, lastSeq: 1,
  events: [eventFixture({})],
};

function subagentRoutes(runsBody, eventRoutes) {
  return [
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    { method: "GET", url: "/api/chats/c1/subagent-runs", body: runsBody },
    { method: "GET", url: /\/api\/chats\/c1\/subagent-runs\/r1\/events/,
      body: (eventRoutes && eventRoutes.r1) || EVENTS_R1 },
    { method: "GET", url: /\/api\/chats\/c1\/subagent-runs\/r2\/events/,
      body: (eventRoutes && eventRoutes.r2) || {
        runId: "r2", chatId: "c1", afterSeq: 0, lastSeq: 1,
        events: [eventFixture({ seq: 1, run_id: "r2", iteration: 1,
          kind: "tool_result", payload: { result: "r2 row" },
          created: 1000 })],
      } },
  ];
}

describe("Chat subagents: header button, dialog tabs, live transcript", () => {
  // Per-boot accessors: setup() (chat-test-helpers.js) refills the
  // helpers' backing state on every call; openChat1 refreshes these
  // locals on each boot (the getters are only live per setup).
  const acc = require("./chat-test-helpers.js");
  const setup = acc.setup;
  let dom = acc.dom, chat = acc.chat;
  let fetchMock = acc.fetchMock, streamStub = acc.streamStub;

    async function openChat1() {
    dom = acc.dom; chat = acc.chat;
    fetchMock = acc.fetchMock; streamStub = acc.streamStub;
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
  }


  // The run-list fetches recorded so far (the button-visibility check
  // and the dialog open both refetch it; the tests assert deltas).
  function countRunFetches() {
    return fetchMock.calls.filter((c) =>
      /\/api\/chats\/c1\/subagent-runs$/.test(c.url)).length;
  }

  it("the delete button keeps its position as the last cluster child with the subagents button present", async () => {
    await setup(subagentRoutes({ runs: [] }));
    await openChat1();
    // The chat header's cluster: the one inside #chat-thread (the
    // dialog's own cluster lives outside the thread, later in the
    // partial). Element-level selectors support simple selectors only.
    const clusters = dom.getElementById("chat-thread")
      .querySelectorAll(".btn-cluster");
    expect(clusters).toHaveLength(1);
    const cluster = clusters[0];
    // Structural invariant: the Delete button is the cluster's LAST
    // child — the subagents button slots in before it and the meter
    // yields width, but the Delete button never moves.
    const order = Array.prototype.map.call(cluster.children,
      (c) => c.attributes && c.attributes.id);
    expect(order).toEqual(["chat-context-meter", "btn-subagents-chat",
      "btn-delete-chat"]);
  });

  it("the dialog's close button carries the x-mark icon and its labels", async () => {
    await setup(subagentRoutes({ runs: [runFixture({})] }));
    await openChat1();
    const close = dom.getElementById("btn-subagents-close");
    // Icon-only buttons in the app paint a trusted-markup svg into
    // the button (the innerHTML pattern; the partial owns the labels
    // and leaves the content empty). The close button must show the
    // x-mark glyph like the board dialog close buttons.
    const svgs = close.querySelectorAll("svg");
    expect(svgs).toHaveLength(1);
    expect(svgs[0].hasClass("icon")).toBe(true);
    expect(svgs[0].getAttribute("aria-hidden")).toBe("true");
    // Assert through primitives, never expect() on a FakeElement:
    // the failure path formats the value and the node's document
    // back-reference makes the inspection explode (harness-core.js).
    const use = svgs[0].querySelector("use");
    expect(use !== null).toBe(true);
    expect(use.getAttribute("href")).toContain("x-mark");
    // The partial owns the accessibility labels (icon-only buttons
    // need both aria-label and title; the svg itself is aria-hidden).
    expect(close.getAttribute("aria-label")).toBeTruthy();
    expect(close.getAttribute("title")).toBeTruthy();
    // A re-wire must not duplicate the icon (.icon guard).
    dom.getElementById("btn-subagents-chat").click();
    await flush();
    expect(close.querySelectorAll("svg")).toHaveLength(1);
  });

  it("the subagents button is hidden when the chat has no runs", async () => {
    await setup(subagentRoutes({ runs: [] }));
    await openChat1();
    expect(dom.getElementById("btn-subagents-chat").hidden).toBeTruthy();
  });

  it("the subagents button is visible when the chat has at least one run", async () => {
    await setup(subagentRoutes({ runs: [runFixture({})] }));
    await openChat1();
    expect(dom.getElementById("btn-subagents-chat").hidden).toBeFalsy();
  });

  it("the subagents button is hidden again when the selection is cleared", async () => {
    await setup(subagentRoutes({ runs: [runFixture({})] }));
    await openChat1();
    expect(dom.getElementById("btn-subagents-chat").hidden).toBeFalsy();
    chat.state.selected = null;
    chat.state.chats = [];
    chat.renderList();
    // syncPanels runs through the drop path in production; here the
    // selection clear goes through the module's own sync via refresh.
    await chat.refresh();
    expect(dom.getElementById("btn-subagents-chat").hidden).toBeTruthy();
    // The dialog never survives the selection drop.
    expect(dom.getElementById("subagents-dialog").hidden).toBeTruthy();
  });

  it("the dialog opens with one tab per run and renders the latest run's transcript", async () => {
    await setup(subagentRoutes({ runs: [runFixture({}),
      runFixture({ id: "r2", label: null, status: "running",
        brief: "Second run", report: null, started: 1500 })] }));
    await openChat1();
    dom.getElementById("btn-subagents-chat").click();
    await flush();
    const dialog = dom.getElementById("subagents-dialog");
    expect(dialog.hidden).toBeFalsy();
    const tabs = dom.getElementById("subagents-tabs");
    expect(tabs.children).toHaveLength(2);
    // Tab labels: the run's label (or ordinal) + the status.
    expect(tabs.children[0].textContent).toBe("flaky-hunter · complete");
    expect(tabs.children[1].textContent).toBe("Run 2 · running");
    // The latest run (r2) is the default selection and its rows are
    // rendered through the shared log-event renderer: the renderer
    // node carries the log-event family class on itself.
    expect(tabs.children[1].hasClass("selected")).toBeTruthy();
    const events = dom.getElementById("subagent-events");
    expect(events.children).toHaveLength(1);
    // The Log view is the default: the transcript shows, the Result
    // and Prompt views do not.
    expect(dom.getElementById("subagent-events").hidden).toBeFalsy();
    expect(dom.getElementById("subagent-result").hidden).toBeTruthy();
    expect(dom.getElementById("subagent-prompt").hidden).toBeTruthy();
  });

  it("the view switch shows all three tabs and the views are mutually exclusive", async () => {
    await setup(subagentRoutes({ runs: [runFixture({}),
      runFixture({ id: "r2", brief: "Second run" })] }));
    await openChat1();
    dom.getElementById("btn-subagents-chat").click();
    await flush();
    const viewTabs = dom.getElementById("subagent-view-tabs");
    // Three always-present view tabs in order: Log, Result, Prompt.
    const ids = Array.prototype.map.call(viewTabs.children,
      (b) => b.attributes && b.attributes.id);
    expect(ids).toEqual(["subagent-tab-log", "subagent-tab-result",
      "subagent-tab-prompt"]);
    // The Log view is the default view.
    expect(viewTabs.children[0].hasClass("active")).toBeTruthy();
    expect(viewTabs.children[1].hasClass("active")).toBeFalsy();
    expect(viewTabs.children[2].hasClass("active")).toBeFalsy();
    // Switching views toggles exactly the right containers and the
    // active classes: the Result view shows, the others hide.
    dom.getElementById("subagent-tab-result").click();
    await flush();
    expect(dom.getElementById("subagent-events").hidden).toBeTruthy();
    expect(dom.getElementById("subagent-result").hidden).toBeFalsy();
    expect(dom.getElementById("subagent-prompt").hidden).toBeTruthy();
    expect(viewTabs.children[1].hasClass("active")).toBeTruthy();
    expect(viewTabs.children[0].hasClass("active")).toBeFalsy();
    expect(viewTabs.children[2].hasClass("active")).toBeFalsy();
    dom.getElementById("subagent-tab-prompt").click();
    await flush();
    expect(dom.getElementById("subagent-events").hidden).toBeTruthy();
    expect(dom.getElementById("subagent-result").hidden).toBeTruthy();
    expect(dom.getElementById("subagent-prompt").hidden).toBeFalsy();
    expect(viewTabs.children[2].hasClass("active")).toBeTruthy();
    // Switching back to the Log view restores the transcript.
    dom.getElementById("subagent-tab-log").click();
    await flush();
    expect(dom.getElementById("subagent-events").hidden).toBeFalsy();
    expect(dom.getElementById("subagent-result").hidden).toBeTruthy();
    expect(dom.getElementById("subagent-prompt").hidden).toBeTruthy();
    expect(viewTabs.children[0].hasClass("active")).toBeTruthy();
  });

  it("switching run tabs renders that run's rows and the views follow the selection", async () => {
    await setup(subagentRoutes({ runs: [runFixture({}),
      runFixture({ id: "r2", brief: "Second run" })] }));
    await openChat1();
    dom.getElementById("btn-subagents-chat").click();
    await flush();
    const tabs = dom.getElementById("subagents-tabs");
    // Switch to r1: its row renders through the shared renderer.
    tabs.children[0].click();
    await flush();
    const events = dom.getElementById("subagent-events");
    expect(events.children).toHaveLength(1);
    expect(events.textContent).toContain("Looking into it.");
    // The brief rides the Prompt view, never the Log view.
    const prompt = dom.getElementById("subagent-prompt");
    expect(prompt.hidden).toBeTruthy();  // Log view default
    dom.getElementById("subagent-tab-prompt").click();
    await flush();
    expect(prompt.hidden).toBeFalsy();
    expect(dom.getElementById("subagent-events").hidden).toBeTruthy();
    expect(prompt.textContent).toBe("Investigate the flaky test");
    // The delivered report rides the Result view — and ONLY there.
    dom.getElementById("subagent-tab-result").click();
    await flush();
    const result = dom.getElementById("subagent-result");
    const report = dom.getElementById("subagent-result-report");
    expect(result.hidden).toBeFalsy();
    expect(report.hidden).toBeFalsy();
    expect(report.textContent).toContain("The flake was a missing await.");
    expect(report.textContent).toContain("- tests/test_x.py");
    expect(report.textContent).toContain("all passed");
    expect(report.textContent).toContain("- Should we also fix test_y?");
    // The report is not in the transcript container and not in the
    // error line's container (no block renders in two views).
    expect(events.textContent).not.toContain("missing await");
    dom.getElementById("subagent-tab-log").click();
    await flush();
    expect(events.hidden).toBeFalsy();
    expect(result.hidden).toBeTruthy();
    // The cached rows re-render without another events refetch.
    const before = fetchMock.calls.length;
    tabs.children[1].click();
    await flush();
    expect(fetchMock.calls.length).toBe(before);
  });

  it("the Result view shows the placeholder while the run has no result", async () => {
    // A result-less run (status running, no report yet): the Result
    // view shows the centered placeholder, never the report. The
    // emit path cannot swap the run in place by design — the open
    // dialog patches known runs in place and refetches only when the
    // dialog is closed or the chat changed — so the placeholder is
    // exercised through the run's own state.
    const running = runFixture({ status: "running", report: null,
      finished: null });
    await setup(subagentRoutes({ runs: [running] }));
    await openChat1();
    dom.getElementById("btn-subagents-chat").click();
    await flush();
    dom.getElementById("subagent-tab-result").click();
    await flush();
    expect(dom.getElementById("subagent-result").hidden).toBeFalsy();
    expect(dom.getElementById("subagent-result-report").hidden)
      .toBeTruthy();
    expect(dom.getElementById("subagent-result-placeholder").hidden)
      .toBeFalsy();
    expect(dom.getElementById("subagent-result-placeholder").textContent)
      .toContain("No result yet");
  });

  it("the Result view shows the report for a completed run and hides the placeholder", async () => {
    // The completed run's report is the Result view's only content:
    // the placeholder hides and the report block carries the payload.
    await setup(subagentRoutes({ runs: [runFixture({})] }));
    await openChat1();
    dom.getElementById("btn-subagents-chat").click();
    await flush();
    dom.getElementById("subagent-tab-result").click();
    await flush();
    expect(dom.getElementById("subagent-result").hidden).toBeFalsy();
    expect(dom.getElementById("subagent-result-report").hidden)
      .toBeFalsy();
    expect(dom.getElementById("subagent-result-report").textContent)
      .toContain("The flake was a missing await.");
    expect(dom.getElementById("subagent-result-placeholder").hidden)
      .toBeTruthy();
  });

  it("closing the dialog hides it; a fresh open refetches the runs", async () => {
    await setup(subagentRoutes({ runs: [runFixture({})] }));
    await openChat1();
    // The chat-open selection check already refetched the run list.
    const base = countRunFetches();
    dom.getElementById("btn-subagents-chat").click();
    await flush();
    // The dialog open refetched the run list on top of that.
    expect(countRunFetches()).toBe(base + 1);
    expect(dom.getElementById("subagents-dialog").hidden).toBeFalsy();
    dom.getElementById("btn-subagents-close").click();
    await flush();
    expect(dom.getElementById("subagents-dialog").hidden).toBeTruthy();
    // The close path re-checked the run list so the button's
    // visibility follows the fresh state.
    expect(countRunFetches()).toBe(base + 2);
    expect(dom.getElementById("btn-subagents-chat").hidden).toBeFalsy();
    dom.getElementById("btn-subagents-chat").click();
    await flush();
    expect(dom.getElementById("subagents-dialog").hidden).toBeFalsy();
    // And the fresh open refetched it again.
    expect(countRunFetches()).toBe(base + 3);
  });

  it("closing the dialog leaves the button visible for a chat with runs", async () => {
    await setup(subagentRoutes({ runs: [runFixture({})] }));
    await openChat1();
    expect(dom.getElementById("btn-subagents-chat").hidden).toBeFalsy();
    dom.getElementById("btn-subagents-chat").click();
    await flush();
    expect(dom.getElementById("subagents-dialog").hidden).toBeFalsy();
    dom.getElementById("btn-subagents-close").click();
    await flush();
    // The close path re-evaluates the button's visibility: the chat
    // still has a run, so the button stays visible immediately — no
    // chat defocus/refocus needed.
    expect(dom.getElementById("subagents-dialog").hidden).toBeTruthy();
    expect(dom.getElementById("btn-subagents-chat").hidden).toBeFalsy();
  });

  it("closing the dialog leaves the button hidden for a chat with no runs", async () => {
    // The zero-run case of the close path's re-evaluation: the chat
    // has runs, but the dialog was opened while the list endpoint
    // served none (the open guard's auto-close path). Closing must
    // re-check the run list — with the (now empty) response the
    // button stays hidden — proving close re-evaluates rather than
    // blindly hiding from cleared per-open state.
    let serveRuns = false;
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: "/api/chats/c1/subagent-runs",
        body: () => ({ runs: serveRuns ? [runFixture({})] : [] }) },
    ]);
    await openChat1();
    expect(dom.getElementById("btn-subagents-chat").hidden).toBeTruthy();
    // A run appears before the dialog opens: the button's next check
    // (chat re-selection) would see it.
    serveRuns = true;
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(dom.getElementById("btn-subagents-chat").hidden).toBeFalsy();
    // Open -> the endpoint serves no runs -> the open guard
    // auto-closes through the same close path under test.
    serveRuns = false;
    dom.getElementById("btn-subagents-chat").click();
    await flush();
    expect(dom.getElementById("subagents-dialog").hidden).toBeTruthy();
    // The close path re-checked the (empty) list: the button stays
    // hidden until the next check sees the run again.
    expect(dom.getElementById("btn-subagents-chat").hidden).toBeTruthy();
  });

  it("a subagent_message event patches the open tab in place without a refetch", async () => {
    await setup(subagentRoutes({ runs: [runFixture({
      id: "r2", status: "running", brief: "Second run", report: null })] }));
    await openChat1();
    dom.getElementById("btn-subagents-chat").click();
    await flush();
    const events = dom.getElementById("subagent-events");
    const before = events.children.length;
    expect(before).toBe(1);
    const callsBefore = fetchMock.calls.length;
    // The runner appended a row to the running run and published it
    // on the chat's channel: the open tab's thread grows in place —
    // no events refetch, no run-list refetch.
    streamStub.emit("subagent_message", {
      chatId: "c1", runId: "r2",
      event: eventFixture({ seq: 2, run_id: "r2", iteration: 2,
        kind: "tool_result", payload: { result: "ran the tests" } }),
    });
    await flush();
    expect(events.children.length).toBe(2);
    expect(fetchMock.calls.length).toBe(callsBefore);
    // A duplicate seq (overlap between the paged replay and the live
    // channel) is dropped, not appended twice.
    streamStub.emit("subagent_message", {
      chatId: "c1", runId: "r2",
      event: eventFixture({ seq: 2, run_id: "r2", iteration: 2,
        kind: "tool_result", payload: { result: "dupe" } }),
    });
    await flush();
    expect(events.children.length).toBe(2);
  });

  it("the Prompt view shows the selected run's brief and follows rail selection", async () => {
    await setup(subagentRoutes({ runs: [runFixture({}),
      runFixture({ id: "r2", brief: "Second run" })] }));
    await openChat1();
    dom.getElementById("btn-subagents-chat").click();
    await flush();
    const prompt = dom.getElementById("subagent-prompt");
    dom.getElementById("subagent-tab-prompt").click();
    await flush();
    // The default selection is the latest run (r2): its brief shows.
    expect(prompt.textContent).toBe("Second run");
    // Rail selection to r1: the Prompt view re-renders for r1's brief.
    const tabs = dom.getElementById("subagents-tabs");
    tabs.children[0].click();
    await flush();
    expect(prompt.textContent).toBe("Investigate the flaky test");
  });

  it("a subagent_message event for another chat never touches the dialog", async () => {
    await setup(subagentRoutes({ runs: [runFixture({
      id: "r2", status: "running", brief: "Second run", report: null })] }));
    await openChat1();
    dom.getElementById("btn-subagents-chat").click();
    await flush();
    const events = dom.getElementById("subagent-events");
    const callsBefore = fetchMock.calls.length;
    streamStub.emit("subagent_message", {
      chatId: "c2", runId: "r9",
      event: eventFixture({ seq: 7, run_id: "r9" }),
    });
    await flush();
    expect(events.children.length).toBe(1);
    expect(fetchMock.calls.length).toBe(callsBefore);
  });

  it("a subagent_message for a non-selected run is consumed without touching the open tab or refetching", async () => {
    // The live discipline is patch-in-place with refetch only on
    // reconnect: an event for a run the dialog is NOT showing keeps
    // that run's cached transcript in sync (so a later tab switch
    // renders from cache) without touching the open tab and without
    // any refetch.
    await setup(subagentRoutes({ runs: [runFixture({}),
      runFixture({ id: "r2", label: null, status: "running",
        brief: "Second run", report: null, started: 1500 })] }));
    await openChat1();
    dom.getElementById("btn-subagents-chat").click();
    await flush();
    const tabs = dom.getElementById("subagents-tabs");
    const events = dom.getElementById("subagent-events");
    // Visit r1's tab so its transcript is cached, then return to the
    // latest run (r2) — the dialog's default selection.
    tabs.children[0].click();
    await flush();
    tabs.children[1].click();
    await flush();
    expect(events.children).toHaveLength(1);
    const callsBefore = fetchMock.calls.length;
    // The background run appended a row: the open tab is untouched
    // and nothing refetches (the row rides the cache instead).
    streamStub.emit("subagent_message", {
      chatId: "c1", runId: "r1",
      event: eventFixture({ seq: 2, run_id: "r1", iteration: 2,
        kind: "tool_result", payload: { result: "done" } }),
    });
    await flush();
    expect(events.children).toHaveLength(1);
    expect(fetchMock.calls.length).toBe(callsBefore);
    // The cached transcript carries the live row: switching to r1's
    // tab renders both rows without a refetch.
    tabs.children[0].click();
    await flush();
    expect(events.children).toHaveLength(2);
    expect(events.textContent).toContain("done");
    expect(fetchMock.calls.length).toBe(callsBefore);
  });

  it("a subagent_message event for the selected chat while the dialog is closed keeps the button in sync", async () => {
    // A run is created while the dialog is closed: the event's run
    // refresh makes the header button appear without a chat switch.
    await setup(subagentRoutes({ runs: [] }));
    await openChat1();
    expect(dom.getElementById("btn-subagents-chat").hidden).toBeTruthy();
    const before = countRunFetches();
    streamStub.emit("subagent_message", {
      chatId: "c1", runId: "r1",
      event: eventFixture({ seq: 1, kind: "tool_result",
        payload: { result: "first row" } }),
    });
    await flush();
    // The refresh path refetches the (still empty) run list — the
    // button stays hidden.
    expect(dom.getElementById("btn-subagents-chat").hidden).toBeTruthy();
    expect(countRunFetches()).toBe(before + 1);
  });
});

run();