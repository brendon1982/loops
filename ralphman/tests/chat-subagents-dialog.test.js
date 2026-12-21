"use strict";

// Tests for the chat view's subagents DIALOG (static/js/
// chat-subagents.js + the chat.js/chat-stream.js wiring): the header
// button's close-icon paint, the run-rail selection (the goal
// dialog's iteration-rail control), the Log / Result / Prompt view
// switch (the brief rides the Prompt view, the error the Log view,
// the delivered report or the placeholder the Result view), the
// open/close lifecycle, and the live `subagent_message` patch path.
// The header button's visibility rule lives in
// chat-subagents.test.js; both files share
// chat-subagents-test-helpers.js.

const { describe, it, expect, flush, run } = require("./harness.js");
const acc = require("./chat-subagents-test-helpers.js");
const { CHAT_C1, chatsFixture, runFixture, eventFixture, setup,
        openChat1, countRunFetches, subagentRoutes } = acc;

describe("Chat subagents: dialog tabs, views, live transcript", () => {
  it("the dialog's close button carries the x-mark icon and its labels", async () => {
    await setup(subagentRoutes({ runs: [runFixture({})] }));
    await openChat1();
    const close = acc.dom.getElementById("btn-subagents-close");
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
    acc.dom.getElementById("btn-subagents-chat").click();
    await flush();
    expect(close.querySelectorAll("svg")).toHaveLength(1);
  });

  it("the dialog opens with one tab per run and renders the latest run's transcript", async () => {
    await setup(subagentRoutes({ runs: [runFixture({}),
      runFixture({ id: "r2", label: null, status: "running",
        brief: "Second run", report: null, started: 1500 })] }));
    await openChat1();
    acc.dom.getElementById("btn-subagents-chat").click();
    await flush();
    const dialog = acc.dom.getElementById("subagents-dialog");
    expect(dialog.hidden).toBeFalsy();
    const tabs = acc.dom.getElementById("subagents-tabs");
    expect(tabs.children).toHaveLength(2);
    // Two-line entries: line 1 is the run's label (or its 1-based
    // ordinal), line 2 the status.
    const label0 = tabs.children[0]
      .querySelectorAll(".subagent-rail-label")[0];
    const status0 = tabs.children[0]
      .querySelectorAll(".subagent-rail-status")[0];
    expect(label0.textContent).toBe("flaky-hunter");
    expect(status0.textContent).toBe("complete");
    const label1 = tabs.children[1]
      .querySelectorAll(".subagent-rail-label")[0];
    const status1 = tabs.children[1]
      .querySelectorAll(".subagent-rail-status")[0];
    expect(label1.textContent).toBe("Run 2");
    expect(status1.textContent).toBe("running");
    // The latest run (r2) is the default selection and its rows are
    // rendered through the shared log-event renderer: the renderer
    // node carries the log-event family class on itself.
    expect(tabs.children[1].hasClass("selected")).toBeTruthy();
    const events = acc.dom.getElementById("subagent-events");
    expect(events.children).toHaveLength(1);
    // The Log view is the default: the transcript shows, the Result
    // and Prompt views do not.
    expect(acc.dom.getElementById("subagent-events").hidden).toBeFalsy();
    expect(acc.dom.getElementById("subagent-result").hidden).toBeTruthy();
    expect(acc.dom.getElementById("subagent-prompt").hidden).toBeTruthy();
  });

  it("the view switch shows all three tabs and the views are mutually exclusive", async () => {
    await setup(subagentRoutes({ runs: [runFixture({}),
      runFixture({ id: "r2", brief: "Second run" })] }));
    await openChat1();
    acc.dom.getElementById("btn-subagents-chat").click();
    await flush();
    const viewTabs = acc.dom.getElementById("subagent-view-tabs");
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
    acc.dom.getElementById("subagent-tab-result").click();
    await flush();
    expect(acc.dom.getElementById("subagent-events").hidden).toBeTruthy();
    expect(acc.dom.getElementById("subagent-result").hidden).toBeFalsy();
    expect(acc.dom.getElementById("subagent-prompt").hidden).toBeTruthy();
    expect(viewTabs.children[1].hasClass("active")).toBeTruthy();
    expect(viewTabs.children[0].hasClass("active")).toBeFalsy();
    expect(viewTabs.children[2].hasClass("active")).toBeFalsy();
    acc.dom.getElementById("subagent-tab-prompt").click();
    await flush();
    expect(acc.dom.getElementById("subagent-events").hidden).toBeTruthy();
    expect(acc.dom.getElementById("subagent-result").hidden).toBeTruthy();
    expect(acc.dom.getElementById("subagent-prompt").hidden).toBeFalsy();
    expect(viewTabs.children[2].hasClass("active")).toBeTruthy();
    // Switching back to the Log view restores the transcript.
    acc.dom.getElementById("subagent-tab-log").click();
    await flush();
    expect(acc.dom.getElementById("subagent-events").hidden).toBeFalsy();
    expect(acc.dom.getElementById("subagent-result").hidden).toBeTruthy();
    expect(acc.dom.getElementById("subagent-prompt").hidden).toBeTruthy();
    expect(viewTabs.children[0].hasClass("active")).toBeTruthy();
  });

  it("the views are direct children of the dialog panel with no section wrapper", async () => {
    await setup(subagentRoutes({ runs: [runFixture({})] }));
    await openChat1();
    acc.dom.getElementById("btn-subagents-chat").click();
    await flush();
    // The dialog panel is the inner .board-dialog (not the overlay).
    const dialog = acc.dom.getElementById("subagents-dialog");
    const panel = dialog.querySelectorAll(".board-dialog")[0];
    expect(panel).toBeTruthy();
    // No redundant card wrapper remains anywhere in this dialog.
    expect(dialog.querySelectorAll(".board-dialog-section"))
      .toHaveLength(0);
    // Each view is a direct child of the panel: it owns its own
    // surface and scroll container, so nothing paints an inner card
    // frame around it.
    for (const id of ["subagent-run-error", "subagent-result",
      "subagent-events", "subagent-prompt"]) {
      const view = acc.dom.getElementById(id);
      expect(view.parentNode).toBe(panel);
    }
  });

  it("switching run tabs renders that run's rows and the views follow the selection", async () => {
    await setup(subagentRoutes({ runs: [runFixture({}),
      runFixture({ id: "r2", brief: "Second run" })] }));
    await openChat1();
    acc.dom.getElementById("btn-subagents-chat").click();
    await flush();
    const tabs = acc.dom.getElementById("subagents-tabs");
    // Switch to r1: its row renders through the shared renderer.
    tabs.children[0].click();
    await flush();
    const events = acc.dom.getElementById("subagent-events");
    expect(events.children).toHaveLength(1);
    expect(events.textContent).toContain("Looking into it.");
    // The brief rides the Prompt view, never the Log view.
    const prompt = acc.dom.getElementById("subagent-prompt");
    expect(prompt.hidden).toBeTruthy();  // Log view default
    acc.dom.getElementById("subagent-tab-prompt").click();
    await flush();
    expect(prompt.hidden).toBeFalsy();
    expect(acc.dom.getElementById("subagent-events").hidden).toBeTruthy();
    expect(prompt.textContent).toBe("Investigate the flaky test");
    // The delivered report rides the Result view — and ONLY there.
    acc.dom.getElementById("subagent-tab-result").click();
    await flush();
    const result = acc.dom.getElementById("subagent-result");
    const report = acc.dom.getElementById("subagent-result-report");
    expect(result.hidden).toBeFalsy();
    expect(report.hidden).toBeFalsy();
    expect(report.textContent).toContain("The flake was a missing await.");
    expect(report.textContent).toContain("- tests/test_x.py");
    expect(report.textContent).toContain("all passed");
    expect(report.textContent).toContain("- Should we also fix test_y?");
    // The report is not in the transcript container and not in the
    // error line's container (no block renders in two views).
    expect(events.textContent).not.toContain("missing await");
    acc.dom.getElementById("subagent-tab-log").click();
    await flush();
    expect(events.hidden).toBeFalsy();
    expect(result.hidden).toBeTruthy();
    // The cached rows re-render without another events refetch.
    const before = acc.fetchMock.calls.length;
    tabs.children[1].click();
    await flush();
    expect(acc.fetchMock.calls.length).toBe(before);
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
    acc.dom.getElementById("btn-subagents-chat").click();
    await flush();
    acc.dom.getElementById("subagent-tab-result").click();
    await flush();
    expect(acc.dom.getElementById("subagent-result").hidden).toBeFalsy();
    expect(acc.dom.getElementById("subagent-result-report").hidden)
      .toBeTruthy();
    expect(acc.dom.getElementById("subagent-result-placeholder").hidden)
      .toBeFalsy();
    expect(acc.dom.getElementById("subagent-result-placeholder").textContent)
      .toContain("No result yet");
  });

  it("the Result view shows the report for a completed run and hides the placeholder", async () => {
    // The completed run's report is the Result view's only content:
    // the placeholder hides and the report block carries the payload.
    await setup(subagentRoutes({ runs: [runFixture({})] }));
    await openChat1();
    acc.dom.getElementById("btn-subagents-chat").click();
    await flush();
    acc.dom.getElementById("subagent-tab-result").click();
    await flush();
    expect(acc.dom.getElementById("subagent-result").hidden).toBeFalsy();
    expect(acc.dom.getElementById("subagent-result-report").hidden)
      .toBeFalsy();
    expect(acc.dom.getElementById("subagent-result-report").textContent)
      .toContain("The flake was a missing await.");
    expect(acc.dom.getElementById("subagent-result-placeholder").hidden)
      .toBeTruthy();
  });

  it("closing the dialog hides it; a fresh open refetches the runs", async () => {
    await setup(subagentRoutes({ runs: [runFixture({})] }));
    await openChat1();
    // The chat-open selection check already refetched the run list.
    const base = countRunFetches();
    acc.dom.getElementById("btn-subagents-chat").click();
    await flush();
    // The dialog open refetched the run list on top of that.
    expect(countRunFetches()).toBe(base + 1);
    expect(acc.dom.getElementById("subagents-dialog").hidden).toBeFalsy();
    acc.dom.getElementById("btn-subagents-close").click();
    await flush();
    expect(acc.dom.getElementById("subagents-dialog").hidden).toBeTruthy();
    // The close path re-checked the run list so the button's
    // visibility follows the fresh state.
    expect(countRunFetches()).toBe(base + 2);
    expect(acc.dom.getElementById("btn-subagents-chat").hidden).toBeFalsy();
    acc.dom.getElementById("btn-subagents-chat").click();
    await flush();
    expect(acc.dom.getElementById("subagents-dialog").hidden).toBeFalsy();
    // And the fresh open refetched it again.
    expect(countRunFetches()).toBe(base + 3);
  });

  it("closing the dialog leaves the button visible for a chat with runs", async () => {
    await setup(subagentRoutes({ runs: [runFixture({})] }));
    await openChat1();
    expect(acc.dom.getElementById("btn-subagents-chat").hidden).toBeFalsy();
    acc.dom.getElementById("btn-subagents-chat").click();
    await flush();
    expect(acc.dom.getElementById("subagents-dialog").hidden).toBeFalsy();
    acc.dom.getElementById("btn-subagents-close").click();
    await flush();
    // The close path re-evaluates the button's visibility: the chat
    // still has a run, so the button stays visible immediately — no
    // chat defocus/refocus needed.
    expect(acc.dom.getElementById("subagents-dialog").hidden).toBeTruthy();
    expect(acc.dom.getElementById("btn-subagents-chat").hidden).toBeFalsy();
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
    expect(acc.dom.getElementById("btn-subagents-chat").hidden).toBeTruthy();
    // A run appears before the dialog opens: the button's next check
    // (chat re-selection) would see it.
    serveRuns = true;
    acc.dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(acc.dom.getElementById("btn-subagents-chat").hidden).toBeFalsy();
    // Open -> the endpoint serves no runs -> the open guard
    // auto-closes through the same close path under test.
    serveRuns = false;
    acc.dom.getElementById("btn-subagents-chat").click();
    await flush();
    expect(acc.dom.getElementById("subagents-dialog").hidden).toBeTruthy();
    // The close path re-checked the (empty) list: the button stays
    // hidden until the next check sees the run again.
    expect(acc.dom.getElementById("btn-subagents-chat").hidden).toBeTruthy();
  });

  it("a subagent_message event patches the open tab in place without a refetch", async () => {
    await setup(subagentRoutes({ runs: [runFixture({
      id: "r2", status: "running", brief: "Second run", report: null })] }));
    await openChat1();
    acc.dom.getElementById("btn-subagents-chat").click();
    await flush();
    const events = acc.dom.getElementById("subagent-events");
    const before = events.children.length;
    expect(before).toBe(1);
    const callsBefore = acc.fetchMock.calls.length;
    // The runner appended a row to the running run and published it
    // on the chat's channel: the open tab's thread grows in place —
    // no events refetch, no run-list refetch.
    acc.streamStub.emit("subagent_message", {
      chatId: "c1", runId: "r2",
      event: eventFixture({ seq: 2, run_id: "r2", iteration: 2,
        kind: "tool_result", payload: { result: "ran the tests" } }),
    });
    await flush();
    expect(events.children.length).toBe(2);
    expect(acc.fetchMock.calls.length).toBe(callsBefore);
    // A duplicate seq (overlap between the paged replay and the live
    // channel) is dropped, not appended twice.
    acc.streamStub.emit("subagent_message", {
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
    acc.dom.getElementById("btn-subagents-chat").click();
    await flush();
    const prompt = acc.dom.getElementById("subagent-prompt");
    acc.dom.getElementById("subagent-tab-prompt").click();
    await flush();
    // The default selection is the latest run (r2): its brief shows.
    expect(prompt.textContent).toBe("Second run");
    // Rail selection to r1: the Prompt view re-renders for r1's brief.
    const tabs = acc.dom.getElementById("subagents-tabs");
    tabs.children[0].click();
    await flush();
    expect(prompt.textContent).toBe("Investigate the flaky test");
  });

  it("a subagent_message event for another chat never touches the dialog", async () => {
    await setup(subagentRoutes({ runs: [runFixture({
      id: "r2", status: "running", brief: "Second run", report: null })] }));
    await openChat1();
    acc.dom.getElementById("btn-subagents-chat").click();
    await flush();
    const events = acc.dom.getElementById("subagent-events");
    const callsBefore = acc.fetchMock.calls.length;
    acc.streamStub.emit("subagent_message", {
      chatId: "c2", runId: "r9",
      event: eventFixture({ seq: 7, run_id: "r9" }),
    });
    await flush();
    expect(events.children.length).toBe(1);
    expect(acc.fetchMock.calls.length).toBe(callsBefore);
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
    acc.dom.getElementById("btn-subagents-chat").click();
    await flush();
    const tabs = acc.dom.getElementById("subagents-tabs");
    const events = acc.dom.getElementById("subagent-events");
    // Visit r1's tab so its transcript is cached, then return to the
    // latest run (r2) — the dialog's default selection.
    tabs.children[0].click();
    await flush();
    tabs.children[1].click();
    await flush();
    expect(events.children).toHaveLength(1);
    const callsBefore = acc.fetchMock.calls.length;
    // The background run appended a row: the open tab is untouched
    // and nothing refetches (the row rides the cache instead).
    acc.streamStub.emit("subagent_message", {
      chatId: "c1", runId: "r1",
      event: eventFixture({ seq: 2, run_id: "r1", iteration: 2,
        kind: "tool_result", payload: { result: "done" } }),
    });
    await flush();
    expect(events.children).toHaveLength(1);
    expect(acc.fetchMock.calls.length).toBe(callsBefore);
    // The cached transcript carries the live row: switching to r1's
    // tab renders both rows without a refetch.
    tabs.children[0].click();
    await flush();
    expect(events.children).toHaveLength(2);
    expect(events.textContent).toContain("done");
    expect(acc.fetchMock.calls.length).toBe(callsBefore);
  });

  it("a subagent_message event for the selected chat while the dialog is closed keeps the button in sync", async () => {
    // A run is created while the dialog is closed: the event's run
    // refresh makes the header button appear without a chat switch.
    await setup(subagentRoutes({ runs: [] }));
    await openChat1();
    expect(acc.dom.getElementById("btn-subagents-chat").hidden).toBeTruthy();
    const before = countRunFetches();
    acc.streamStub.emit("subagent_message", {
      chatId: "c1", runId: "r1",
      event: eventFixture({ seq: 1, kind: "tool_result",
        payload: { result: "first row" } }),
    });
    await flush();
    // The refresh path refetches the (still empty) run list — the
    // button stays hidden.
    expect(acc.dom.getElementById("btn-subagents-chat").hidden).toBeTruthy();
    expect(countRunFetches()).toBe(before + 1);
  });
});

run();
