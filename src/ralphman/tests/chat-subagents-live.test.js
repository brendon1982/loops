"use strict";

// Tests for the chat view's subagents dialog LIVE EVENT paths
// (static/js/chat-subagents.js + the chat-stream.js wiring): the
// `subagent_message` append-time patches (open-tab in-place growth,
// dedupe, cross-run cache sync, the chat guard, the closed-dialog
// button refresh) and the `subagent_run_status` terminal-status
// refresh (the open dialog's rail flip and Result-view report swap,
// the other-chat drop, the unknown-run safety, the closed-dialog
// button refresh). The dialog chrome (rail, views, open/close
// lifecycle) lives in chat-subagents-dialog.test.js; the header
// button's visibility rule lives in chat-subagents.test.js; all three
// files share chat-subagents-test-helpers.js.

const { describe, it, expect, flush, run } = require("./harness.js");
const acc = require("./chat-subagents-test-helpers.js");
const { CHAT_C1, runFixture, eventFixture, setup, openChat1,
        countRunFetches, subagentRoutes } = acc;

describe("Chat subagents: live event paths", () => {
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

  it("a subagent_run_status event refreshes the open dialog live: the rail flips and the Result view shows the delivered report", async () => {
    // The run finishes while the dialog is open on the Result view:
    // the terminal-status event refetches the run list — the rail's
    // status label flips to "complete" and the delivered report from
    // the refetched record replaces the placeholder, all without
    // closing or reopening the dialog.
    // The list endpoint serves the running record until the finish
    // lands, then the completed one with its report (a fresh copy per
    // response — the client stores the array by reference).
    let finished = false;
    const finishedRun = runFixture({
      id: "r2", label: null, started: 1500,
      report: { summary: "Fixed the flake with a retry wrapper." },
    });
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: acc.chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: "/api/chats/c1/subagent-runs", body: () => ({
          runs: finished ? [finishedRun] : [runFixture({
            id: "r2", label: null, status: "running",
            brief: "Second run", report: null, finished: null })] }) },
      { method: "GET", url: /\/api\/chats\/c1\/subagent-runs\/r2\/events/,
        body: { runId: "r2", chatId: "c1", afterSeq: 0, lastSeq: 1,
          events: [eventFixture({ seq: 1, run_id: "r2", iteration: 1 })] } },
    ]);
    await openChat1();
    acc.dom.getElementById("btn-subagents-chat").click();
    await flush();
    // On the Result view of the running run: the placeholder shows.
    acc.dom.getElementById("subagent-tab-result").click();
    await flush();
    expect(acc.dom.getElementById("subagent-result-report").hidden)
      .toBeTruthy();
    expect(acc.dom.getElementById("subagent-result-placeholder").hidden)
      .toBeFalsy();
    const callsBefore = countRunFetches();
    // The runner's terminal finish publishes the status push hint;
    // the refetch that follows serves the completed record.
    finished = true;
    acc.streamStub.emit("subagent_run_status", {
      chatId: "c1", runId: "r2", status: "complete",
    });
    await flush();
    // Exactly one run-list refetch, and the dialog stayed open.
    expect(countRunFetches()).toBe(callsBefore + 1);
    expect(acc.dom.getElementById("subagents-dialog").hidden)
      .toBeFalsy();
    // The rail's status line flipped for the (single, selected) run.
    const tabs = acc.dom.getElementById("subagents-tabs");
    expect(tabs.children).toHaveLength(1);
    const status0 = tabs.children[0]
      .querySelectorAll(".subagent-rail-status")[0];
    expect(status0.textContent).toBe("complete");
    // The Result view swapped the placeholder for the refetched
    // record's report.
    const report = acc.dom.getElementById("subagent-result-report");
    expect(report.hidden).toBeFalsy();
    expect(report.textContent).toContain("Fixed the flake with a retry wrapper.");
    expect(acc.dom.getElementById("subagent-result-placeholder").hidden)
      .toBeTruthy();
  });

  it("a subagent_run_status event for another chat never triggers a dialog refresh", async () => {
    // The chat guard in chat-stream.js drops other chats' events
    // before any handler runs: no run-list refetch, no re-render.
    await setup(subagentRoutes({ runs: [runFixture({
      id: "r2", status: "running", brief: "Second run", report: null })] }));
    await openChat1();
    acc.dom.getElementById("btn-subagents-chat").click();
    await flush();
    const callsBefore = acc.fetchMock.calls.length;
    acc.streamStub.emit("subagent_run_status", {
      chatId: "c2", runId: "r9", status: "complete",
    });
    await flush();
    expect(acc.fetchMock.calls.length).toBe(callsBefore);
  });

  it("a subagent_run_status event for a run not in the dialog's list refetches without corrupting state", async () => {
    // A stale or foreign run id must not touch the rail or the
    // selection: the refresh runs (the record is the source of
    // truth), the list is re-rendered from the fresh records, and
    // the open tab stays selected.
    await setup(subagentRoutes({ runs: [runFixture({})] }));
    await openChat1();
    acc.dom.getElementById("btn-subagents-chat").click();
    await flush();
    const callsBefore = countRunFetches();
    acc.streamStub.emit("subagent_run_status", {
      chatId: "c1", runId: "r-unknown", status: "complete",
    });
    await flush();
    expect(countRunFetches()).toBe(callsBefore + 1);
    // The dialog stayed open on r1: one rail entry, still selected.
    const tabs = acc.dom.getElementById("subagents-tabs");
    expect(tabs.children).toHaveLength(1);
    expect(tabs.children[0].hasClass("selected")).toBe(true);
    expect(acc.dom.getElementById("subagent-events").textContent)
      .toContain("Looking into it.");
  });

  it("a subagent_run_status event while the dialog is closed keeps the button's run list in sync", async () => {
    // A run finishes while the dialog is closed: the event's refresh
    // refetches the run list for the button check without a chat
    // switch.
    await setup(subagentRoutes({ runs: [] }));
    await openChat1();
    expect(acc.dom.getElementById("btn-subagents-chat").hidden).toBeTruthy();
    const before = countRunFetches();
    acc.streamStub.emit("subagent_run_status", {
      chatId: "c1", runId: "r1", status: "complete",
    });
    await flush();
    // The refresh refetched the run list (still empty here — the
    // button stays hidden), proving the closed-dialog path ran.
    expect(countRunFetches()).toBe(before + 1);
    expect(acc.dom.getElementById("btn-subagents-chat").hidden).toBeTruthy();
  });
});

run();
