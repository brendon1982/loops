"use strict";

// Tests for the board view's core rendering (static/js/board.js): the
// four status columns with FEATURE cards, the nested goal lists,
// drag-and-drop of features, the single Start work / Stop work system
// switch, the absence of manual creation controls, SSE re-render, and
// keyed rendering (dom.js renderList). Split out of board.test.js.

const { describe, it, expect, flush, run } = require("./harness.js");
const { feature, goal, FEATURES, CARD_G1, EVENTS, HISTORY,
  FEATURE_HISTORY, SYSTEM_STOPPED, SYSTEM_RUNNING, SYSTEM_HALTED,
  INDEX_HTML, eventsPage, bootBoard } = require("./board-fixtures.js");

describe("Board view: rendering, drag-and-drop, system controls", () => {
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

  // The card's header row holds the title and the Stop control; look
  // there for the stop button instead of flat-scanning card children.
  function stopButton(card) {
    const header = Array.from(card.children)
      .find((c) => c.hasClass("board-card-header"));
    return Array.from(header.children)
      .find((c) => c.hasClass("board-card-stop"));
  }

// -- rendering -------------------------------------------------------------

it("renders one feature card per status column", async () => {
  setup();
  await board.refresh();
  expect(dom.getElementById("board-col-draft").children).toHaveLength(1);
  expect(dom.getElementById("board-col-running").children).toHaveLength(1);
  expect(dom.getElementById("board-col-complete").children).toHaveLength(1);
  expect(dom.getElementById("board-col-attention").children).toHaveLength(2);
  expect(featureDiv("draft", "f1").textContent).toContain("Draft feature");
});

it("renders features in server order within a column", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: { features: [
      feature("f1", "draft", "First", 1),
      feature("f2", "draft", "Second", 2),
    ] } },
  ]);
  await board.refresh();
  const draft = dom.getElementById("board-col-draft").children;
  expect(draft).toHaveLength(2);
  expect(draft[0].dataset.featureId).toBe("f1");
  expect(draft[1].dataset.featureId).toBe("f2");
});

it("shows a truncated description on the feature card", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: { features: [
      feature("f1", "draft", "T", 1, { description: "x".repeat(300) }),
    ] } },
  ]);
  await board.refresh();
  const desc = Array.from(featureDiv("draft", "f1").children)
    .find((c) => c.hasClass("board-card-desc"));
  expect(desc).toBeTruthy();
  expect(desc.textContent.length <= 160).toBeTruthy();
  expect(desc.textContent.endsWith("\u2026")).toBeTruthy();
});

it("shows the needs-attention indicator", async () => {
  setup();
  await board.refresh();
  const attention = Array.from(featureDiv("attention", "f5").children)
    .find((c) => c.hasClass("board-feature-attention"));
  expect(attention).toBeTruthy();
  expect(attention.textContent).toContain("needs attention");
  // Keyed rendering keeps the node and hides it instead of removing it.
  const none = Array.from(featureDiv("draft", "f1").children)
    .find((c) => c.hasClass("board-feature-attention"));
  expect(none.hidden).toBe(true);
});

it("shows the goal count and per-column summary", async () => {
  setup();
  await board.refresh();
  const summary = Array.from(featureDiv("draft", "f1").children)
    .find((c) => c.hasClass("board-feature-summary"));
  expect(summary.textContent).toBe("2 goals: 1 backlog, 1 todo");
  const empty = featureDiv("complete", "f4");
  const emptySummary = Array.from(empty.children)
    .find((c) => c.hasClass("board-feature-summary"));
  expect(emptySummary.textContent).toBe("1 goal: 1 done");
});

it("shows 'No goals' for a feature without goals", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: { features: [
      feature("f1", "draft", "Empty", 1),
    ] } },
  ]);
  await board.refresh();
  const summary = Array.from(featureDiv("draft", "f1").children)
    .find((c) => c.hasClass("board-feature-summary"));
  expect(summary.textContent).toBe("No goals");
});

it("nests the feature's goals as compact rows with column state", async () => {
  setup();
  await board.refresh();
  const card = featureDiv("draft", "f1");
  const goals = Array.from(card.children).find((c) => c.hasClass("board-feature-goals"));
  expect(goals).toBeTruthy();
  expect(goals.children).toHaveLength(2);
  const row = goals.children[0];
  expect(row.dataset.goalId).toBe("g1");
  expect(row.textContent).toContain("Backlog goal");
  expect(row.textContent).toContain("backlog");
});

it("marks failed goals with a failed indicator", async () => {
  setup();
  await board.refresh();
  const goals = Array.from(featureDiv("attention", "f5").children)
    .find((c) => c.hasClass("board-feature-goals"));
  const failed = Array.from(goals.children[0].children)
    .find((c) => c.hasClass("board-goal-failed"));
  expect(failed).toBeTruthy();
  expect(failed.textContent).toContain("failed");
});

it("every feature card is draggable", async () => {
  setup();
  await board.refresh();
  for (const column of ["draft", "running", "complete", "attention"]) {
    const card = dom.getElementById("board-col-" + column).children[0];
    expect(card.draggable).toBe(true);
  }
});

it("running features get a Stop button, other columns do not", async () => {
  setup();
  await board.refresh();
  const stop = stopButton(featureDiv("running", "f2"));
  expect(stop).toBeTruthy();
  // Keyed rendering keeps the node and hides it instead of removing it.
  const draftStop = stopButton(featureDiv("draft", "f1"));
  expect(draftStop.hidden).toBe(true);
});

it("the feature card's Stop button lives in the card's header row", async () => {
  setup();
  await board.refresh();
  for (const [column, id] of [["running", "f2"], ["draft", "f1"]]) {
    const card = featureDiv(column, id);
    const header = Array.from(card.children)
      .find((c) => c.hasClass("board-card-header"));
    expect(header).toBeTruthy();
    // The header row carries the card title and the Stop control;
    // the Stop button is no longer a card-level child.
    const title = Array.from(header.children)
      .find((c) => c.hasClass("board-card-title"));
    expect(title).toBeTruthy();
    const stop = Array.from(header.children)
      .find((c) => c.hasClass("board-card-stop"));
    expect(stop).toBeTruthy();
    expect(stop.hasClass("danger")).toBe(true);
    expect(stop.hasClass("icon-only")).toBe(true);
    expect(Array.from(card.children)
      .some((c) => c.hasClass("board-card-stop"))).toBe(false);
  }
});

// Regression: icon() returns an HTML string. Passing it as a direct h()
// child would make h() create a TEXT node, rendering the raw <svg>
// markup as visible text. Icons must render via the html: prop (a real
// element tree, no text leak).
it("icon sites render real svg elements, never raw markup text", async () => {
  setup();
  await board.refresh();
  // Collect every icon-bearing site on the running feature card: the
  // Stop button's icon span, plus the attention card's needs-attention
  // indicator and nested failed-goal indicator (the other sites built
  // the same way).
  const stop = stopButton(featureDiv("running", "f2"));
  const attention = Array.from(featureDiv("attention", "f5").children)
    .find((c) => c.hasClass("board-feature-attention"));
  const goals = Array.from(featureDiv("attention", "f5").children)
    .find((c) => c.hasClass("board-feature-goals"));
  const failed = Array.from(goals.children[0].children)
    .find((c) => c.hasClass("board-goal-failed"));
  for (const site of [stop, attention, failed]) {
    expect(site).toBeTruthy();
    // The icon position holds a real <svg> element (innerHTML-built),
    // not a text node of raw markup.
    const svg = site.find((node) => node.tagName === "SVG");
    expect(svg).toBeTruthy();
    expect(svg.hasClass("icon")).toBe(true);
    // The labeled sites (attention, failed) carry visible text, and
    // the icon-only Stop button carries none. Either way, no visible
    // text node may contain raw markup ("<svg" would be the leak;
    // "icon-" catches attribute fragments).
    const textNodes = site.findAll((node) => node.tagName === "#TEXT");
    if (site === stop) {
      expect(textNodes).toHaveLength(0);
      expect(stop.title).toContain("Stop");
    } else {
      expect(textNodes.length > 0).toBe(true);
    }
    for (const text of textNodes) {
      expect(text.textContent).not.toContain("<svg");
      expect(text.textContent).not.toContain("icon-");
    }
  }
});

// -- drag and drop ----------------------------------------------------------

it("dragging a feature onto another column calls the move endpoint", async () => {
  setup();
  await board.refresh();
  const runningList = dom.getElementById("board-col-running");
  const dragEvent = { dataTransfer: {}, preventDefault() {} };
  featureDiv("draft", "f1").listeners.dragstart[0](dragEvent);
  runningList.listeners.dragover[0]({ dataTransfer: {}, preventDefault() {} });
  runningList.listeners.drop[0](dragEvent);
  await flush();
  const moveCalls = calls("POST", "/api/board/features/f1/move");
  expect(moveCalls).toHaveLength(1);
  expect(JSON.parse(moveCalls[0].options.body)).toEqual({ status: "running", position: 3 });
});

it("dropping a feature in its own column does not call the move endpoint", async () => {
  setup();
  await board.refresh();
  const draftList = dom.getElementById("board-col-draft");
  const dragEvent = { dataTransfer: {}, preventDefault() {} };
  featureDiv("draft", "f1").listeners.dragstart[0](dragEvent);
  draftList.listeners.drop[0](dragEvent);
  await flush();
  expect(calls("POST", "/move")).toHaveLength(0);
});

it("a refused move (loop in flight) shows the error and refreshes", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "POST", url: /\/move/, status: 409,
      body: { error: "Cannot move a feature out of running while one of its goal loops is in flight; stop the feature first." } },
  ]);
  await board.refresh();
  const draftList = dom.getElementById("board-col-draft");
  const dragEvent = { dataTransfer: {}, preventDefault() {} };
  // Simulate a drag that started from running but the drop lands on
  // draft: the server refuses the move while the loop is in flight.
  board.state.dragging = { id: "f2", from: "running" };
  draftList.listeners.drop[0](dragEvent);
  await flush();
  expect(dom.getElementById("board-message").textContent)
    .toContain("Cannot move a feature out of running");
  expect(dom.getElementById("board-message").hasClass("error")).toBeTruthy();
});

// -- system controls ---------------------------------------------------------

it("start/stop buttons reflect the system status", async () => {
  setup();
  await board.refreshSystem();
  expect(dom.getElementById("btn-system-start").disabled).toBe(false);
  expect(dom.getElementById("btn-system-stop").disabled).toBe(true);
  // Show/hide contract: the Stop button is hidden while stopped ...
  expect(dom.getElementById("btn-system-stop").hidden).toBe(true);
  expect(dom.getElementById("system-status").textContent)
    .toContain("Stopped");
});

it("the stop button is visible (not hidden) while the system runs", async () => {
  setup([
    { method: "GET", url: "/api/scheduler/status", body: SYSTEM_RUNNING },
  ]);
  await board.refreshSystem();
  // ... and visible + enabled while running. Regression: the partial
  // ships the button with the `hidden` attribute and no render path
  // ever cleared it, so the square stop icon never appeared.
  expect(dom.getElementById("btn-system-stop").hidden).toBe(false);
  expect(dom.getElementById("btn-system-stop").disabled).toBe(false);
});

it("the start button calls POST /api/system/start", async () => {
  // installFetch returns the first matching route, so the status route
  // is stateful: flip the body after the start click.
  let status = SYSTEM_STOPPED;
  setup([
    { method: "GET", url: "/api/scheduler/status", body: () => status },
    { method: "POST", url: "/api/system/start", body: { ok: true } },
  ]);
  await board.refreshSystem();
  dom.getElementById("btn-system-start").click();
  status = SYSTEM_RUNNING;
  await flush();
  await flush();
  expect(calls("POST", "/api/system/start")).toHaveLength(1);
  expect(dom.getElementById("btn-system-start").disabled).toBe(true);
  expect(dom.getElementById("btn-system-stop").disabled).toBe(false);
  expect(dom.getElementById("system-status").textContent)
    .toContain("Working");
});

it("the stop button calls DELETE /api/system/stop", async () => {
  // Stateful status route (see the start test): flip after the stop click.
  let status = SYSTEM_RUNNING;
  setup([
    { method: "GET", url: "/api/scheduler/status", body: () => status },
    { method: "DELETE", url: "/api/system/stop", body: { ok: true } },
  ]);
  await board.refreshSystem();
  dom.getElementById("btn-system-stop").click();
  status = SYSTEM_STOPPED;
  await flush();
  await flush();
  expect(calls("DELETE", "/api/system/stop")).toHaveLength(1);
  expect(dom.getElementById("system-status").textContent)
    .toContain("Stopped");
});

// -- halted system-status line ---------------------------------------------

it("a halted payload renders the halt wording instead of Working", async () => {
  setup([
    { method: "GET", url: "/api/scheduler/status", body: SYSTEM_HALTED },
  ]);
  await board.refreshSystem();
  // The halt outranks "Working" even though a loop is in flight
  // (currentCardId is set and the system is running).
  expect(dom.getElementById("system-status").textContent)
    .toBe('Halted: "Attention feature 3" needs attention');
});

it("Stopped wins over the halted wording when the system is not running", async () => {
  setup([
    { method: "GET", url: "/api/scheduler/status",
      body: Object.assign({}, SYSTEM_HALTED, { running: false }) },
  ]);
  await board.refreshSystem();
  expect(dom.getElementById("system-status").textContent)
    .toContain("Stopped");
});

it("a scheduler_status event carries the halted state live", async () => {
  setup();
  await board.refresh();
  streamStub.emit("board", { type: "scheduler_status",
    data: SYSTEM_HALTED });
  await flush();
  expect(dom.getElementById("system-status").textContent)
    .toBe('Halted: "Attention feature 3" needs attention');
});

it("the running feature's Stop button calls the feature stop endpoint", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "POST", url: "/api/board/features/f2/stop",
      body: { ok: true, message: "Loop stop requested." } },
  ]);
  await board.refresh();
  stopButton(featureDiv("running", "f2")).click();
  await flush();
  expect(calls("POST", "/api/board/features/f2/stop")).toHaveLength(1);
  expect(dom.getElementById("board-message").textContent)
    .toContain("Loop stop requested.");
});

// -- manual creation is gone ---------------------------------------------------

it("the board has no manual creation controls", () => {
  setup();
  // No "new card"/"new feature" buttons or inputs anywhere in the view.
  expect(dom.getElementById("btn-new-card")).toBeNull();
  expect(dom.getElementById("board-new-title")).toBeNull();
  expect(dom.getElementById("board-new-description")).toBeNull();
  expect(dom.getElementById("board-new-goal")).toBeNull();
  expect(INDEX_HTML).not.toContain("btn-new-card");
  expect(INDEX_HTML).not.toContain("board-new-title");
  expect(INDEX_HTML).not.toContain("New Card");
  expect(INDEX_HTML).not.toContain("New Feature");
});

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
  // into the running column (and the Stop button appears on it).
  listBody = { features: [
    feature("f1", "running", "Draft feature", 1),
  ] };
  await board.refresh();
  // The draft column is empty and the card is now in running.
  expect(dom.getElementById("board-col-draft").children).toHaveLength(0);
  expect(featureDiv("running", "f1")).toBe(card);
  expect(card.dataset.column).toBe("running");
  expect(card.hasClass("board-feature-running")).toBe(true);
  expect(stopButton(card).hidden).toBe(false);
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
});

run();
