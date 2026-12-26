"use strict";

// Tests for the board view: SSE re-render and keyed rendering.
// Split from the former monolithic board test file by area; shared
// fixtures live in board-fixtures.js. Every test moved verbatim.

const { describe, it, expect, flush, run } = require("./harness.js");
const { feature, goal, FEATURES, EVENTS, eventsPage,
  FEATURE_HISTORY,
  SYSTEM_STOPPED, SYSTEM_RUNNING, SYSTEM_HALTED,
  INDEX_HTML, bootBoard } = require("./board-fixtures.js");

// Per-boot handles; setup() fills them so the test bodies keep the
// exact names from the monolith.
let dom, ctx, board, confirmDialog, fetchMock, streamStub;

function setup(routes) {
  ({ dom, ctx, board, confirmDialog, fetchMock, streamStub } =
    bootBoard(routes));
}

function calls(method, urlPart) {
  return fetchMock.calls.filter((c) => c.method === method
    && String(c.url).includes(urlPart));
}

function featureDiv(column, id) {
  return Array.from(dom.getElementById("board-col-" + column).children)
    .find((c) => c.dataset.featureId === id);
}

function goalRow(container, id) {
  return Array.from(container.children).find((c) => c.dataset.goalId === id);
}

// The card's actions live in its flyout: open the header trigger and
// collect the menu's option labels.
function flyoutOptionLabels(card) {
  const header = Array.from(card.children)
    .find((c) => c.hasClass("board-card-header"));
  const trigger = Array.from(header.children)
    .find((c) => c.hasClass("board-card-flyout-button"));
  trigger.click();
  const menu = dom.getElementById("board-panel")
    .querySelector(".board-card-flyout");
  const labels = [...menu.querySelectorAll(".board-card-flyout-item")]
    .map((el) => el.textContent);
  trigger.click();
  return labels;
}

describe("SSE re-render and keyed rendering", () => {
  // -- SSE re-render ---------------------------------------------------------
  
  it("board SSE events reconcile the board via a refresh", async () => {
    setup();
    await board.refresh();
    const before = calls("GET", "/api/board/features").length;
    streamStub.emit("board", { type: "feature_moved",
      data: { feature: feature("f1", "running", "Draft feature", 1) } });
    await flush();
    expect(calls("GET", "/api/board/features").length).toBe(before + 1);
  });
  
  it("a feature_deleted event closes the feature dialog", async () => {
    setup();
    await board.refresh();
    await board.openFeature("f1");
    streamStub.emit("board", { type: "feature_deleted",
      data: { featureId: "f1" } });
    await flush();
    expect(board.state.selectedFeature).toBeNull();
    expect(dom.getElementById("feature-dialog").hidden).toBeTruthy();
  });
  
  it("a card_deleted event closes the goal dialog", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g3",
        body: Object.assign({}, FEATURES.features[1].cards[0],
          { goal: { title: "Wip goal", body: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    ]);
    await board.refresh();
    await board.openGoal("g3");
    streamStub.emit("board", { type: "card_deleted", data: { cardId: "g3" } });
    await flush();
    expect(board.state.selectedGoal).toBeNull();
    expect(dom.getElementById("goal-dialog").hidden).toBeTruthy();
  });
  
  it("a board-channel event refreshes the board while the goal dialog is open", async () => {
    // The server multiplexes the board base layer onto the card channel,
    // so a board event (e.g. card_moved) arrives on the same stream the
    // goal dialog's card_event rows use. The board handler must still
    // fire refresh() — this is the live-update win over the old
    // "one channel at a time" model.
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g3",
        body: Object.assign({}, FEATURES.features[1].cards[0],
          { goal: { title: "Wip goal", body: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    ]);
    await board.refresh();
    await board.openGoal("g3");
    expect(streamStub.channels).toContain("card-g3");
    const before = calls("GET", "/api/board/features").length;
    streamStub.emit("board", { type: "card_moved",
      data: { card: Object.assign({}, FEATURES.features[1].cards[0],
        { column: "todo" }) } });
    await flush();
    expect(calls("GET", "/api/board/features").length).toBe(before + 1);
    // The dialog stays open: the event is a move, not a delete.
    expect(board.state.selectedGoal).toBe("g3");
    expect(dom.getElementById("goal-dialog").hidden).toBeFalsy();
  });
  
  it("a multiplexed board base-layer event refreshes the board", async () => {
    // On a card-/feature- connection the server wraps each board
    // base-layer event as {channel: "board", type, data}. The board
    // handler must reconcile it exactly like a plain board event.
    setup();
    await board.refresh();
    const before = calls("GET", "/api/board/features").length;
    streamStub.emit("board", { channel: "board", type: "feature_moved",
      data: { feature: feature("f1", "running", "Draft feature", 1) } });
    await flush();
    expect(calls("GET", "/api/board/features").length).toBe(before + 1);
  });
  
  it("a scheduler_status event updates the system controls", async () => {
    setup();
    await board.refresh();
    streamStub.emit("board", { type: "scheduler_status",
      data: SYSTEM_RUNNING });
    await flush();
    expect(dom.getElementById("btn-system-start").disabled).toBe(true);
    expect(dom.getElementById("btn-system-stop").disabled).toBe(false);
    expect(dom.getElementById("system-status").textContent)
      .toContain("Working");
  });
  
  it("the board registration fetches status once per refresh/show and registers no poll", async () => {
    // The 5s system-status poll was dropped: pushed scheduler_status
    // events on the board channel keep the indicator fresh. The registry
    // meta must still call refreshSystem on boot/navigation (the one-shot
    // initial-load path) and must not register any interval.
    setup();
    const entry = ctx.getViewRegistry().find((e) => e.name === "board");
    expect(entry.meta.intervals).toBeUndefined();
    expect(typeof entry.meta.refresh).toBe("function");
    expect(typeof entry.meta.onShow).toBe("function");
    const before = calls("GET", "/api/scheduler/status").length;
    entry.meta.refresh(board);
    entry.meta.onShow(board);
    await flush();
    expect(calls("GET", "/api/scheduler/status").length).toBe(before + 2);
  });
  
  // -- keyed rendering (dom.js renderList) ----------------------------------
  
  it("a re-render triggered by an SSE event preserves card node identity", async () => {
    setup();
    await board.refresh();
    const card = featureDiv("draft", "f1");
    const goals = Array.from(card.children).find((c) => c.hasClass("board-feature-goals"));
    const goalRowNode = goals.children[0];
    // An SSE event refetches and re-renders the board (the trigger is
    // unchanged); the keyed render must reuse the same DOM nodes.
    streamStub.emit("board", { type: "feature_updated",
      data: { featureId: "f1" } });
    await flush();
    expect(featureDiv("draft", "f1")).toBe(card);
    const goalsAfter = Array.from(card.children)
      .find((c) => c.hasClass("board-feature-goals"));
    expect(goalsAfter).toBe(goals);
    expect(goalsAfter.children[0]).toBe(goalRowNode);
  });
  
  it("an updated feature card is mutated in place, not rebuilt", async () => {
    let listBody = { features: [
      feature("f1", "draft", "Draft feature", 1,
        { description: "A draft feature." }),
    ] };
    setup([
      { method: "GET", url: "/api/board/features", body: () => listBody },
      { method: "GET", url: "/api/scheduler/status", body: SYSTEM_STOPPED },
    ]);
    await board.refresh();
    const card = featureDiv("draft", "f1");
    // The server changed the feature: new title, description, attention
    // flag and a goal. The same node must reflect all of it.
    listBody = { features: [
      feature("f1", "draft", "Renamed", 1,
        { description: "Now with a description.", needs_attention: 1,
          cards: [goal("g1", "Backlog goal", "backlog")] }),
    ] };
    await board.refresh();
    expect(featureDiv("draft", "f1")).toBe(card);
    expect(Array.from(Array.from(card.children)
      .find((c) => c.hasClass("board-card-header")).children)
      .find((c) => c.hasClass("board-card-title")).textContent)
      .toBe("Renamed");
    expect(Array.from(card.children).find((c) => c.hasClass("board-card-desc")).textContent)
      .toBe("Now with a description.");
    expect(Array.from(card.children).find(
      (c) => c.hasClass("board-feature-attention")).hidden).toBe(false);
    const goals = Array.from(card.children).find((c) => c.hasClass("board-feature-goals"));
    expect(goals.children).toHaveLength(1);
    expect(goals.children[0].dataset.goalId).toBe("g1");
  });
  
  it("a moved feature appears in the new column and not the old", async () => {
    let listBody = { features: [
      feature("f1", "draft", "Draft feature", 1),
    ] };
    setup([
      { method: "GET", url: "/api/board/features", body: () => listBody },
      { method: "GET", url: "/api/scheduler/status", body: SYSTEM_STOPPED },
    ]);
    await board.refresh();
    const card = featureDiv("draft", "f1");
    // The server moved the feature: the keyed render moves the same node
    // into the running column (and its flyout gains the Stop option).
    listBody = { features: [
      feature("f1", "running", "Draft feature", 1),
    ] };
    await board.refresh();
    // The draft column is empty and the card is now in running.
    expect(dom.getElementById("board-col-draft").children).toHaveLength(0);
    expect(featureDiv("running", "f1")).toBe(card);
    expect(card.dataset.column).toBe("running");
    expect(card.hasClass("board-feature-running")).toBe(true);
    // The moved card's flyout now offers Stop (the running-only
    // option), read live from the node's column dataset.
    expect(flyoutOptionLabels(card)).toEqual(["Archive", "Stop"]);
  });
  
  it("a deleted feature's node is gone after the re-render", async () => {
    let listBody = { features: [
      feature("f1", "draft", "Draft feature", 1),
      feature("f2", "draft", "Running feature", 2),
    ] };
    setup([
      { method: "GET", url: "/api/board/features", body: () => listBody },
      { method: "GET", url: "/api/scheduler/status", body: SYSTEM_STOPPED },
    ]);
    await board.refresh();
    const kept = featureDiv("draft", "f1");
    // f2 is deleted server-side: its node is dropped, f1's survives.
    listBody = { features: [feature("f1", "draft", "Draft feature", 1)] };
    await board.refresh();
    expect(dom.getElementById("board-col-draft").children).toHaveLength(1);
    expect(featureDiv("draft", "f1")).toBe(kept);
  });
  
  it("a nested goal row survives a re-render and updates in place", async () => {
    let listBody = { features: [
      feature("f1", "draft", "Draft feature", 1, {
        cards: [goal("g1", "Backlog goal", "backlog")],
      }),
    ] };
    setup([
      { method: "GET", url: "/api/board/features", body: () => listBody },
      { method: "GET", url: "/api/scheduler/status", body: SYSTEM_STOPPED },
    ]);
    await board.refresh();
    const goals = Array.from(featureDiv("draft", "f1").children)
      .find((c) => c.hasClass("board-feature-goals"));
    const row = goals.children[0];
    // The goal moved to todo and a second goal was added: the first row
    // is the same node, updated in place.
    listBody = { features: [
      feature("f1", "draft", "Draft feature", 1, {
        cards: [goal("g1", "Backlog goal", "todo"),
                goal("g2", "New goal", "backlog")],
      }),
    ] };
    await board.refresh();
    expect(goals.children).toHaveLength(2);
    expect(goals.children[0]).toBe(row);
    expect(row.hasClass("board-goal-todo")).toBe(true);
    expect(goals.children[1].dataset.goalId).toBe("g2");
  });
  
  it("the feature dialog's goal list keeps row identity across re-renders", async () => {
    let listBody = { features: [
      feature("f1", "draft", "Draft feature", 1, {
        cards: [goal("g1", "Backlog goal", "backlog")],
      }),
    ] };
    setup([
      { method: "GET", url: "/api/board/features", body: () => listBody },
      { method: "GET", url: "/api/board/features/f1",
        body: () => listBody.features[0] },
      { method: "GET", url: "/api/board/features/f1/history",
        body: { history: FEATURE_HISTORY } },
      { method: "POST", url: "/api/board/cards/g1/move",
        body: () => listBody.features[0] },
      { method: "GET", url: "/api/scheduler/status", body: SYSTEM_STOPPED },
    ]);
    await board.refresh();
    await board.openFeature("f1");
    const row = goalRow(dom.getElementById("feature-goals"), "g1");
    // The goal moves to todo server-side; clicking the row's Move button
    // exercises the real re-render path (moveGoal -> refresh ->
    // renderFeatureGoals): the row node must survive, updated in place.
    listBody = { features: [
      feature("f1", "draft", "Draft feature", 1, {
        cards: [goal("g1", "Backlog goal", "todo")],
      }),
    ] };
    const moveButton = Array.from(row.children)
      .find((c) => c.hasClass("board-goal-move"));
    moveButton.click();
    await flush();
    expect(calls("POST", "/api/board/cards/g1/move")).toHaveLength(1);
    expect(goalRow(dom.getElementById("feature-goals"), "g1")).toBe(row);
    expect(row.hasClass("board-goal-todo")).toBe(true);
  });

  // -- refresh-failure toast suppression ------------------------------------

  it("repeated refresh failures with the same error toast only once", async () => {
    setup([
      { method: "GET", url: "/api/board/features", status: 500,
        body: { error: "Internal server error" } },
    ]);
    // First refresh fires the error toast.
    await board.refresh();
    const host = dom.querySelector("toast-host");
    expect(host).toBeTruthy();
    const texts = Array.prototype.map.call(
      host.shadowRoot.querySelector(".toast-stack").children,
      (c) => c.querySelector(".toast-text").textContent);
    expect(texts).toContain("Internal server error");
    // Subsequent SSE-triggered refreshes suppress duplicate toasts.
    streamStub.emit("board", { type: "feature_moved", data: {} });
    await flush();
    streamStub.emit("board", { type: "feature_updated", data: {} });
    await flush();
    const textsAfter = Array.prototype.map.call(
      host.shadowRoot.querySelector(".toast-stack").children,
      (c) => c.querySelector(".toast-text").textContent);
    // Still only one "Internal server error" toast (not three).
    const errCount = textsAfter.filter((t) => t === "Internal server error").length;
    expect(errCount).toBe(1);
  });

  it("a changed refresh error toasts again", async () => {
    // Call-count-based route: first call fails with error A, subsequent
    // calls fail with a different error B.
    let callCount = 0;
    setup([
      { method: "GET", url: "/api/board/features", status: 500,
        body: () => {
          callCount++;
          return { error: callCount === 1 ? "First failure" : "Service unavailable" };
        } },
    ]);
    // The fixture boot itself triggers a refresh (via board.refresh()
    // called explicitly below). First call -> "First failure".
    await board.refresh();
    // Trigger another refresh: now call #2 -> "Service unavailable".
    streamStub.emit("board", { type: "feature_moved", data: {} });
    await flush();
    const host = dom.querySelector("toast-host");
    const texts = Array.prototype.map.call(
      host.shadowRoot.querySelector(".toast-stack").children,
      (c) => c.querySelector(".toast-text").textContent);
    expect(texts).toContain("First failure");
    expect(texts).toContain("Service unavailable");
  });
});

run();
