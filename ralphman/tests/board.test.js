"use strict";

// Tests for the board view module (static/js/board.js): the five-column
// Kanban rendering, drag-and-drop moves, backlog editing, scheduler
// controls, the chat-style card detail panel (event replay + SSE append
// with seq dedupe) and the movement history section.

const { describe, it, expect, buildDom, installFetch, run, flush } = require("./harness.js");
const { loadClientModules, assembleIndexHtml } = require("./load.js");
const fs = require("fs");
const path = require("path");

const INDEX_HTML = assembleIndexHtml();

function card(id, column, title, position, extra) {
  return Object.assign({
    id, title, description: "", column, position,
    workspace: null, instance: null, goal_db: "goal-" + id + ".db",
    created: 100, updated: 100, started_at: null, finished_at: null,
    exit_status: null, error: null,
  }, extra || {});
}

const BOARD = {
  columns: {
    backlog: [card("b1", "backlog", "Backlog card", 1)],
    todo: [card("t1", "todo", "To-do card", 1)],
    wip: [card("w1", "wip", "Wip card", 1)],
    done: [card("d1", "done", "Done card", 1)],
    failed: [card("f1", "failed", "Failed card", 1)],
  },
};

const CARD_B1 = Object.assign({}, BOARD.columns.backlog[0], {
  goal: { title: "Backlog card", body: "Do the thing.", prompt: "" },
});

const EVENTS = {
  cardId: "w1", afterSeq: 0, lastSeq: 2,
  events: [
    { seq: 1, iteration: 1, kind: "model_message", step: 1,
      payload: { content: "Let me look.", tool_calls: [] }, created: 100 },
    { seq: 2, iteration: 1, kind: "tool_call", step: 2,
      payload: { name: "run_command", arguments: { command: "ls" } },
      created: 101 },
  ],
};

const HISTORY = [
  { id: 1, card_id: "w1", from_column: null, to_column: "backlog",
    reason: "create", exit_status: null, error: null, created: 100 },
  { id: 2, card_id: "w1", from_column: "backlog", to_column: "todo",
    reason: "user", exit_status: null, error: null, created: 200 },
  { id: 3, card_id: "w1", from_column: "todo", to_column: "wip",
    reason: "scheduler", exit_status: null, error: null, created: 300 },
];

describe("Board view", () => {
  let dom, ctx, board, confirmModule, fetchMock, streamStub;

  // A minimal stand-in for events.js's createEventStream(): records the
  // board channels it was attached to and dispatches emitted events to
  // the board module's subscribers, mirroring the real stream's contract.
  function createStreamStub() {
    const handlers = {};
    const channels = [];
    return {
      channels,
      attachChannel(channel) { channels.push(channel); },
      subscribe(type, fn) {
        (handlers[type] = handlers[type] || []).push(fn);
      },
      unsubscribe(type, fn) {
        const list = handlers[type];
        if (!list) return;
        const i = list.indexOf(fn);
        if (i !== -1) list.splice(i, 1);
      },
      emit(type, payload) {
        for (const fn of (handlers[type] || []).slice()) fn(payload);
      },
      close() {},
    };
  }

  function setup(routes) {
    dom = buildDom(INDEX_HTML);
    ctx = loadClientModules();
    ctx.document = dom;
    fetchMock = installFetch(routes || [
      { method: "GET", url: "/api/board", body: BOARD },
      { method: "GET", url: "/api/board/cards/b1", body: CARD_B1 },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
      { method: "GET", url: "/api/board/cards/w1/history", body: { history: HISTORY } },
      { method: "GET", url: "/api/scheduler/status",
        body: { running: false, currentCardId: null } },
    ]);
    const el = {
      boardColumns: {
        backlog: dom.getElementById("board-col-backlog"),
        todo: dom.getElementById("board-col-todo"),
        wip: dom.getElementById("board-col-wip"),
        done: dom.getElementById("board-col-done"),
        failed: dom.getElementById("board-col-failed"),
      },
      boardMessage: dom.getElementById("board-message"),
      boardDetail: dom.getElementById("board-detail"),
      boardDetailEmpty: dom.getElementById("board-detail-empty"),
      boardTitle: dom.getElementById("board-title"),
      boardEditForm: dom.getElementById("board-edit-form"),
      boardEditTitle: dom.getElementById("board-edit-title"),
      boardEditDescription: dom.getElementById("board-edit-description"),
      boardEditGoal: dom.getElementById("board-edit-goal"),
      boardEvents: dom.getElementById("board-events"),
      boardHistory: dom.getElementById("board-history"),
      boardThinking: dom.getElementById("board-thinking"),
      boardTabEvents: dom.getElementById("board-tab-events"),
      boardTabHistory: dom.getElementById("board-tab-history"),
      boardNewTitle: dom.getElementById("board-new-title"),
      boardNewDescription: dom.getElementById("board-new-description"),
      boardNewGoal: dom.getElementById("board-new-goal"),
      btnNewCard: dom.getElementById("btn-new-card"),
      btnEditCard: dom.getElementById("btn-edit-card"),
      btnDeleteCard: dom.getElementById("btn-delete-card"),
      btnSaveCard: dom.getElementById("btn-save-card"),
      btnSchedulerStart: dom.getElementById("btn-scheduler-start"),
      btnSchedulerStop: dom.getElementById("btn-scheduler-stop"),
      schedulerStatus: dom.getElementById("scheduler-status"),
      confirmOverlay: dom.getElementById("confirm-overlay"),
      confirmMessage: dom.getElementById("confirm-message"),
      confirmOk: dom.getElementById("confirm-ok"),
      confirmCancel: dom.getElementById("confirm-cancel"),
    };
    confirmModule = ctx.createConfirmModule({ el });
    confirmModule.wire();
    streamStub = createStreamStub();
    board = ctx.createBoardModule({
      api: ctx.api, el, confirm: confirmModule.ask, stream: streamStub,
    });
    board.wire();
  }

  function calls(method, urlPart) {
    return fetchMock.calls.filter((c) => c.method === method
      && String(c.url).includes(urlPart));
  }

  function cardDiv(column, id) {
    return dom.getElementById("board-col-" + column)
      .children.find((c) => c.dataset.cardId === id);
  }

  // -- rendering -------------------------------------------------------------

  it("renders one card per column, ordered by position", async () => {
    setup();
    await board.refresh();
    expect(dom.getElementById("board-col-backlog").children).toHaveLength(1);
    expect(dom.getElementById("board-col-todo").children).toHaveLength(1);
    expect(dom.getElementById("board-col-wip").children).toHaveLength(1);
    expect(dom.getElementById("board-col-done").children).toHaveLength(1);
    expect(dom.getElementById("board-col-failed").children).toHaveLength(1);
    expect(cardDiv("backlog", "b1").textContent).toContain("Backlog card");
  });

  it("renders cards in position order within a column", async () => {
    const columns = {
      backlog: [], todo: [], wip: [], done: [], failed: [],
    };
    // The server returns each column ordered by position; the module
    // must render in that order.
    columns.todo = [card("t1", "todo", "First", 1), card("t2", "todo", "Second", 2)];
    setup([
      { method: "GET", url: "/api/board", body: { columns } },
    ]);
    await board.refresh();
    const todo = dom.getElementById("board-col-todo").children;
    expect(todo).toHaveLength(2);
    expect(todo[0].dataset.cardId).toBe("t1");
    expect(todo[1].dataset.cardId).toBe("t2");
  });

  it("shows a truncated description on the card", async () => {
    setup([
      { method: "GET", url: "/api/board", body: { columns: {
        backlog: [card("b1", "backlog", "T", 1,
          { description: "x".repeat(300) })],
        todo: [], wip: [], done: [], failed: [],
      } } },
    ]);
    await board.refresh();
    const desc = cardDiv("backlog", "b1").children
      .find((c) => c.hasClass("board-card-desc"));
    expect(desc).toBeTruthy();
    expect(desc.textContent.length <= 160).toBeTruthy();
    expect(desc.textContent.endsWith("\u2026")).toBeTruthy();
  });

  it("only backlog and todo cards are draggable; wip/done/failed are read-only", async () => {
    setup();
    await board.refresh();
    expect(cardDiv("backlog", "b1").draggable).toBe(true);
    expect(cardDiv("todo", "t1").draggable).toBe(true);
    expect(cardDiv("wip", "w1").draggable).toBeFalsy();
    expect(cardDiv("done", "d1").draggable).toBeFalsy();
    expect(cardDiv("failed", "f1").draggable).toBeFalsy();
  });

  it("wip cards get a Stop button, backlog cards a Delete button", async () => {
    setup();
    await board.refresh();
    const wipStop = cardDiv("wip", "w1").children
      .find((c) => c.hasClass("board-card-stop"));
    expect(wipStop).toBeTruthy();
    const backlogDelete = cardDiv("backlog", "b1").children
      .find((c) => c.hasClass("board-card-delete"));
    expect(backlogDelete).toBeTruthy();
    const todoDelete = cardDiv("todo", "t1").children
      .find((c) => c.hasClass("board-card-delete"));
    expect(todoDelete).toBeFalsy();
  });

  // -- drag and drop ----------------------------------------------------------

  it("dragging a card onto another column calls the move endpoint", async () => {
    setup();
    await board.refresh();
    const todoList = dom.getElementById("board-col-todo");
    const dragEvent = { dataTransfer: {}, preventDefault() {} };
    cardDiv("backlog", "b1").listeners.dragstart[0](dragEvent);
    todoList.listeners.dragover[0]({ dataTransfer: {}, preventDefault() {} });
    todoList.listeners.drop[0](dragEvent);
    await flush();
    const moveCalls = calls("POST", "/api/board/cards/b1/move");
    expect(moveCalls).toHaveLength(1);
    expect(JSON.parse(moveCalls[0].options.body)).toEqual({ column: "todo", position: 2 });
  });

  it("dropping a card in its own column does not call the move endpoint", async () => {
    setup();
    await board.refresh();
    const backlogList = dom.getElementById("board-col-backlog");
    const dragEvent = { dataTransfer: {}, preventDefault() {} };
    cardDiv("backlog", "b1").listeners.dragstart[0](dragEvent);
    backlogList.listeners.drop[0](dragEvent);
    await flush();
    expect(calls("POST", "/move")).toHaveLength(0);
  });

  it("a failed move shows the error and refreshes the board", async () => {
    setup([
      { method: "GET", url: "/api/board", body: BOARD },
      { method: "POST", url: /\/move/, status: 409,
        body: { error: "A wip card cannot be moved manually." } },
    ]);
    await board.refresh();
    const wipList = dom.getElementById("board-col-wip");
    const dragEvent = { dataTransfer: {}, preventDefault() {} };
    // Simulate a drag that started from todo but the card is now wip:
    // the drop lands on the wip column, so the server refuses the move.
    board.state.dragging = { id: "w1", from: "todo" };
    wipList.listeners.drop[0](dragEvent);
    await flush();
    expect(dom.getElementById("board-message").textContent)
      .toContain("cannot be moved manually");
    expect(dom.getElementById("board-message").hasClass("error")).toBeTruthy();
  });

  // -- backlog editing ---------------------------------------------------------

  it("opening a backlog card shows the edit form with its values", async () => {
    setup();
    await board.refresh();
    await board.open("b1");
    expect(board.state.selected).toBe("b1");
    expect(dom.getElementById("board-detail").hidden).toBeFalsy();
    expect(dom.getElementById("board-detail-empty").hidden).toBeTruthy();
    expect(dom.getElementById("board-title").textContent).toBe("Backlog card");
    expect(dom.getElementById("board-edit-form").hidden).toBeFalsy();
    expect(dom.getElementById("board-edit-title").value).toBe("Backlog card");
    expect(dom.getElementById("board-edit-goal").value)
      .toBe("Backlog card\nDo the thing.");
  });

  it("opening a non-backlog card hides the edit form", async () => {
    setup([
      { method: "GET", url: "/api/board", body: BOARD },
      { method: "GET", url: "/api/board/cards/t1",
        body: Object.assign({}, BOARD.columns.todo[0],
          { goal: { title: "To-do card", body: "", prompt: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
    ]);
    await board.refresh();
    await board.open("t1");
    expect(dom.getElementById("board-edit-form").hidden).toBeTruthy();
  });

  it("saving the edit form calls PUT with the form values", async () => {
    setup([
      { method: "GET", url: "/api/board", body: BOARD },
      { method: "GET", url: "/api/board/cards/b1", body: CARD_B1 },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
      { method: "PUT", url: "/api/board/cards/b1", body: CARD_B1 },
    ]);
    await board.refresh();
    await board.open("b1");
    dom.getElementById("board-edit-title").value = "Renamed";
    dom.getElementById("board-edit-description").value = "New desc";
    dom.getElementById("btn-save-card").click();
    await flush();
    const putCalls = calls("PUT", "/api/board/cards/b1");
    expect(putCalls).toHaveLength(1);
    // The goal textarea round-trips the raw goal text (title line + body).
    expect(JSON.parse(putCalls[0].options.body)).toEqual({
      title: "Renamed", description: "New desc",
      goal: "Backlog card\nDo the thing.",
    });
  });

  it("saving an empty title shows a client-side error without calling the API", async () => {
    setup();
    await board.refresh();
    await board.open("b1");
    dom.getElementById("board-edit-title").value = "   ";
    dom.getElementById("btn-save-card").click();
    await flush();
    expect(calls("PUT", "/api/board/cards/b1")).toHaveLength(0);
    expect(dom.getElementById("board-message").textContent)
      .toContain("title must not be empty");
  });

  // -- create / delete ----------------------------------------------------------

  it("the new-card button posts to the create endpoint and clears the form", async () => {
    setup([
      { method: "GET", url: "/api/board", body: BOARD },
      { method: "POST", url: "/api/board/cards",
        body: Object.assign({}, CARD_B1, { id: "b2", title: "Fresh" }) },
      { method: "GET", url: "/api/board/cards/b2",
        body: Object.assign({}, CARD_B1, { id: "b2", title: "Fresh" }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
    ]);
    dom.getElementById("board-new-title").value = "Fresh";
    dom.getElementById("board-new-description").value = "desc";
    dom.getElementById("btn-new-card").click();
    await flush();
    const postCalls = calls("POST", "/api/board/cards");
    expect(postCalls).toHaveLength(1);
    expect(JSON.parse(postCalls[0].options.body)).toEqual({
      title: "Fresh", description: "desc", goal: "",
    });
    expect(dom.getElementById("board-new-title").value).toBe("");
  });

  it("deleting a backlog card confirms first, then calls DELETE", async () => {
    setup();
    await board.refresh();
    const deleteButton = cardDiv("backlog", "b1").children
      .find((c) => c.hasClass("board-card-delete"));
    deleteButton.click();
    await flush();
    // The confirm dialogue is open; nothing has been deleted yet.
    expect(calls("DELETE", "/api/board/cards/b1")).toHaveLength(0);
    expect(dom.getElementById("confirm-overlay").hidden).toBeFalsy();
    dom.getElementById("confirm-ok").click();
    await flush();
    expect(calls("DELETE", "/api/board/cards/b1")).toHaveLength(1);
  });

  it("cancelling the confirm dialogue leaves the card alone", async () => {
    setup();
    await board.refresh();
    const deleteButton = cardDiv("backlog", "b1").children
      .find((c) => c.hasClass("board-card-delete"));
    deleteButton.click();
    await flush();
    dom.getElementById("confirm-cancel").click();
    await flush();
    expect(calls("DELETE", "/api/board/cards/b1")).toHaveLength(0);
  });

  // -- scheduler controls --------------------------------------------------------

  it("start/stop buttons reflect the scheduler status", async () => {
    setup();
    await board.refreshScheduler();
    expect(dom.getElementById("btn-scheduler-start").disabled).toBe(false);
    expect(dom.getElementById("btn-scheduler-stop").disabled).toBe(true);
    expect(dom.getElementById("scheduler-status").textContent)
      .toContain("Scheduler stopped");
  });

  it("the start button calls POST /api/scheduler/start", async () => {
    setup([
      { method: "GET", url: "/api/scheduler/status",
        body: { running: false, currentCardId: null } },
      { method: "POST", url: "/api/scheduler/start", body: { ok: true } },
      { method: "GET", url: "/api/scheduler/status",
        body: { running: true, currentCardId: null } },
    ]);
    await board.refreshScheduler();
    dom.getElementById("btn-scheduler-start").click();
    await flush();
    await flush();
    expect(calls("POST", "/api/scheduler/start")).toHaveLength(1);
    expect(dom.getElementById("btn-scheduler-start").disabled).toBe(true);
    expect(dom.getElementById("btn-scheduler-stop").disabled).toBe(false);
    expect(dom.getElementById("scheduler-status").textContent)
      .toContain("Scheduler running");
  });

  it("the stop button calls DELETE /api/scheduler/stop", async () => {
    setup([
      { method: "GET", url: "/api/scheduler/status",
        body: { running: true, currentCardId: null } },
      { method: "DELETE", url: "/api/scheduler/stop", body: { ok: true } },
      { method: "GET", url: "/api/scheduler/status",
        body: { running: false, currentCardId: null } },
    ]);
    await board.refreshScheduler();
    dom.getElementById("btn-scheduler-stop").click();
    await flush();
    await flush();
    expect(calls("DELETE", "/api/scheduler/stop")).toHaveLength(1);
    expect(dom.getElementById("scheduler-status").textContent)
      .toContain("Scheduler stopped");
  });

  it("the wip card's Stop button calls the card stop endpoint", async () => {
    setup();
    await board.refresh();
    const stopButton = cardDiv("wip", "w1").children
      .find((c) => c.hasClass("board-card-stop"));
    stopButton.click();
    await flush();
    expect(calls("POST", "/api/board/cards/w1/stop")).toHaveLength(1);
  });

  // -- card detail: events --------------------------------------------------------

  it("opening a card replays its events into the thread", async () => {
    setup([
      { method: "GET", url: "/api/board", body: BOARD },
      { method: "GET", url: "/api/board/cards/w1",
        body: Object.assign({}, BOARD.columns.wip[0],
          { goal: { title: "Wip card", body: "", prompt: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
    ]);
    await board.refresh();
    await board.open("w1");
    const events = dom.getElementById("board-events").children;
    expect(events).toHaveLength(2);
    expect(events[0].textContent).toContain("Let me look.");
    expect(events[1].textContent).toContain("run_command");
  });

  it("renders distinct styling per event kind", async () => {
    setup([
      { method: "GET", url: "/api/board", body: BOARD },
      { method: "GET", url: "/api/board/cards/w1",
        body: Object.assign({}, BOARD.columns.wip[0],
          { goal: { title: "Wip card", body: "", prompt: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: {
        events: [
          { seq: 1, iteration: 1, kind: "model_message", step: 1,
            payload: { content: "hi", tool_calls: [] }, created: 1 },
          { seq: 2, iteration: 1, kind: "duplicate_warning", step: 2,
            payload: { command: "ls", count: 3 }, created: 2 },
          { seq: 3, iteration: 1, kind: "complete", step: 3,
            payload: { content: "all done" }, created: 3 },
          { seq: 4, iteration: 1, kind: "error", step: 4,
            payload: { error: "boom" }, created: 4 },
        ],
      } },
    ]);
    await board.refresh();
    await board.open("w1");
    const events = dom.getElementById("board-events").children;
    expect(events[0].hasClass("board-event-model_message")).toBeTruthy();
    expect(events[1].hasClass("board-event-warning")).toBeTruthy();
    expect(events[1].textContent).toContain("ls");
    expect(events[2].hasClass("board-event-ok")).toBeTruthy();
    expect(events[3].hasClass("board-event-error")).toBeTruthy();
    expect(events[3].textContent).toContain("boom");
  });

  it("tool calls render as collapsed bubbles that expand on click", async () => {
    setup([
      { method: "GET", url: "/api/board", body: BOARD },
      { method: "GET", url: "/api/board/cards/w1",
        body: Object.assign({}, BOARD.columns.wip[0],
          { goal: { title: "Wip card", body: "", prompt: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
    ]);
    await board.refresh();
    await board.open("w1");
    const bubble = dom.getElementById("board-events").children[1];
    // The bubble is [label, toggle, detail]: buildCollapsible prepends a
    // stable iter/step label line.
    const toggle = bubble.children[1];
    const detail = bubble.children[2];
    expect(toggle.hasClass("board-event-summary")).toBeTruthy();
    expect(detail.hidden).toBe(true);
    toggle.click();
    expect(detail.hidden).toBe(false);
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    toggle.click();
    expect(detail.hidden).toBe(true);
  });

  it("appends live SSE card events and dedupes by seq", async () => {
    setup([
      { method: "GET", url: "/api/board", body: BOARD },
      { method: "GET", url: "/api/board/cards/w1",
        body: Object.assign({}, BOARD.columns.wip[0],
          { goal: { title: "Wip card", body: "", prompt: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
    ]);
    await board.refresh();
    await board.open("w1");
    expect(dom.getElementById("board-events").children).toHaveLength(2);
    // A live event with a new seq is appended.
    streamStub.emit("card_event", { seq: 3, iteration: 1, kind: "tool_result",
      step: 3, payload: { name: "run_command", exit_code: 0, result: "ok" },
      created: 102 });
    expect(dom.getElementById("board-events").children).toHaveLength(3);
    // A duplicate seq (overlap between the SSE channel and the replay)
    // is skipped.
    streamStub.emit("card_event", { seq: 2, iteration: 1, kind: "tool_call",
      step: 2, payload: { name: "run_command" }, created: 101 });
    expect(dom.getElementById("board-events").children).toHaveLength(3);
  });

  it("attaches the card channel while a card is selected and the board channel otherwise", async () => {
    setup([
      { method: "GET", url: "/api/board", body: BOARD },
      { method: "GET", url: "/api/board/cards/w1",
        body: Object.assign({}, BOARD.columns.wip[0],
          { goal: { title: "Wip card", body: "", prompt: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
    ]);
    await board.refresh();
    expect(streamStub.channels).toContain("board");
    await board.open("w1");
    expect(streamStub.channels).toContain("card-w1");
    board.close();
    expect(streamStub.channels).toContain("board");
  });

  it("shows the thinking indicator for running kinds and clears it on terminal kinds", async () => {
    setup([
      { method: "GET", url: "/api/board", body: BOARD },
      { method: "GET", url: "/api/board/cards/w1",
        body: Object.assign({}, BOARD.columns.wip[0],
          { goal: { title: "Wip card", body: "", prompt: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
    ]);
    await board.refresh();
    await board.open("w1");
    expect(dom.getElementById("board-thinking").hidden).toBeTruthy();
    streamStub.emit("card_event", { seq: 3, iteration: 1, kind: "tool_call",
      step: 3, payload: { name: "run_command" }, created: 102 });
    expect(dom.getElementById("board-thinking").hidden).toBeFalsy();
    streamStub.emit("card_event", { seq: 4, iteration: 1, kind: "complete",
      step: 4, payload: { content: "done" }, created: 103 });
    expect(dom.getElementById("board-thinking").hidden).toBeTruthy();
  });

  it("board SSE events reconcile the board via a refresh", async () => {
    setup();
    await board.refresh();
    const before = calls("GET", "/api/board").length;
    streamStub.emit("board", { type: "card_moved",
      data: { card: card("t1", "todo", "To-do card", 1) } });
    await flush();
    expect(calls("GET", "/api/board").length).toBe(before + 1);
  });

  // -- history section -------------------------------------------------------------

  it("the history tab renders transitions, reasons and timestamps", async () => {
    setup([
      { method: "GET", url: "/api/board", body: BOARD },
      { method: "GET", url: "/api/board/cards/w1",
        body: Object.assign({}, BOARD.columns.wip[0],
          { goal: { title: "Wip card", body: "", prompt: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
      { method: "GET", url: "/api/board/cards/w1/history", body: { history: HISTORY } },
    ]);
    await board.refresh();
    await board.open("w1");
    dom.getElementById("board-tab-history").click();
    await flush();
    expect(dom.getElementById("board-history").hidden).toBeFalsy();
    expect(dom.getElementById("board-events").hidden).toBeTruthy();
    const rows = dom.getElementById("board-history").children;
    expect(rows).toHaveLength(3);
    // Newest at the bottom, chat-style: the create row is on top.
    expect(rows[0].textContent).toContain("created");
    expect(rows[0].textContent).toContain("\u2192");
    expect(rows[1].textContent).toContain("moved by user");
    expect(rows[2].textContent).toContain("scheduler");
    // Timestamps are rendered (locale-independent: just check a year).
    expect(/\d{4}/.test(rows[0].textContent)).toBeTruthy();
  });

  it("history rows show exit status and error when present", async () => {
    setup([
      { method: "GET", url: "/api/board", body: BOARD },
      { method: "GET", url: "/api/board/cards/w1",
        body: Object.assign({}, BOARD.columns.wip[0],
          { goal: { title: "Wip card", body: "", prompt: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
      { method: "GET", url: "/api/board/cards/w1/history", body: { history: [
        { id: 1, card_id: "w1", from_column: "todo", to_column: "failed",
          reason: "scheduler", exit_status: "failed", error: "loop crashed",
          created: 400 },
      ] } },
    ]);
    await board.refresh();
    await board.open("w1");
    dom.getElementById("board-tab-history").click();
    await flush();
    const rows = dom.getElementById("board-history").children;
    expect(rows).toHaveLength(1);
    expect(rows[0].textContent).toContain("failed");
    expect(rows[0].textContent).toContain("loop crashed");
  });

  it("an empty history shows a placeholder", async () => {
    setup([
      { method: "GET", url: "/api/board", body: BOARD },
      { method: "GET", url: "/api/board/cards/w1",
        body: Object.assign({}, BOARD.columns.wip[0],
          { goal: { title: "Wip card", body: "", prompt: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
      { method: "GET", url: "/api/board/cards/w1/history", body: { history: [] } },
    ]);
    await board.refresh();
    await board.open("w1");
    dom.getElementById("board-tab-history").click();
    await flush();
    expect(dom.getElementById("board-history").textContent)
      .toContain("No history yet.");
  });

  // -- stop button on the wip card ---------------------------------------------------

  it("the wip card's stop request is reported in the message line", async () => {
    setup([
      { method: "GET", url: "/api/board", body: BOARD },
      { method: "POST", url: "/api/board/cards/w1/stop",
        body: { ok: true, message: "Loop stop requested." } },
    ]);
    await board.refresh();
    const stopButton = cardDiv("wip", "w1").children
      .find((c) => c.hasClass("board-card-stop"));
    stopButton.click();
    await flush();
    expect(dom.getElementById("board-message").textContent)
      .toContain("Loop stop requested.");
  });
});

run();
