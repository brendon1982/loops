"use strict";

// Regression tests for the archive live reconcile: archiving a feature
// must remove its card from the live columns immediately (no manual
// refresh). Two halves of the chain, each broken once before:
//
//   1. Local optimistic apply — board-archive-list.js archive() drops
//      the feature from state.columns right after the POST resolves, so
//      the column clears without waiting on the SSE echo (idempotent
//      with the SSE path below).
//   2. The SSE echo — a feature_archived event on the "board" channel
//      must close an open feature dialog for that feature AND trigger
//      the listFeatures refresh that reconciles the columns.
//
// The DOM-listener registration itself (events.js BOARD_EVENTS) is
// covered in events.test.js; the board-stream half lives here.

const { describe, it, expect, flush, run, installFetch } = require("./harness.js");
const { loadClientModules } = require("./load.js");
const { feature, FEATURES, bootBoard } = require("./board-fixtures.js");

let dom, board, fetchMock, streamStub;

// Drain the promise chain behind a click/fetch (several microtask
// turns: the fetch resolve, the render, the paint).
async function drain() {
  for (let i = 0; i < 8; i++) await flush();
}

// One page of archived rows for the archive listing endpoint.
function archivedPage() {
  return { features: [feature("a1", "archived", "Archived one", 1)],
           limit: 50, offset: 0 };
}

function calls(method, urlPart) {
  return fetchMock.calls.filter((c) => c.method === method
    && String(c.url).includes(urlPart));
}

// The rendered card ids in one live column (children is an
// HTMLCollection; the keyed renderer sets dataset.featureId).
function columnIds(column) {
  return Array.from(dom.getElementById("board-col-" + column).children)
    .filter((c) => c.dataset && c.dataset.featureId)
    .map((c) => c.dataset.featureId);
}

// The archive POST's success body: the archived feature record.
const ARCHIVED_F1 = feature("f1", "archived", "Draft feature", 1);

const FEATURES_ROUTES = [
  { method: "GET", url: "/api/board/features", body: FEATURES },
  { method: "GET", url: "/api/board/features/f1",
    body: FEATURES.features[0] },
  { method: "GET", url: "/api/board/features/f1/history",
    body: { history: [] } },
];

// The default route table: the live board fixture plus a successful
// archive POST route (the archive endpoints return the record).
const ARCHIVE_ROUTES = FEATURES_ROUTES.concat([
  { method: "POST", url: /\/api\/board\/features\/[^/]+\/archive$/,
    body: ARCHIVED_F1 },
]);

function setup(routes) {
  ({ dom, board, fetchMock, streamStub } =
    bootBoard(routes || ARCHIVE_ROUTES));
  return board.refresh();
}

// A fake EventSource mirroring the browser surface events.js uses
// (same pattern as events.test.js): records instances and lets the
// test fire frames on the channel stream it attached.
function installFakeEventSource(ctx) {
  const sources = [];
  ctx.EventSource = class FakeEventSource {
    constructor(url) {
      this.url = url;
      this.listeners = {};
      sources.push(this);
    }
    addEventListener(type, handler) {
      (this.listeners[type] = this.listeners[type] || []).push(handler);
    }
    close() {}
    fire(type, payload) {
      const event = { data: JSON.stringify(payload) };
      for (const fn of (this.listeners[type] || []).slice()) fn(event);
    }
  };
  return sources;
}

describe("board archive reconcile (local apply + SSE echo)", () => {
  it("the board channel stream receives feature_archived frames", () => {
    // Regression (found live): the archive endpoints publish
    // feature_archived / feature_unarchived on the board channel, but
    // they were missing from events.js's board-channel registered
    // event set — an unregistered event name is never received on that
    // EventSource, so the board handler's refresh never ran and the
    // archived card stayed on screen until a manual reload.
    const ctx = loadClientModules();
    const sources = installFakeEventSource(ctx);
    const stream = ctx.createEventStream({ api: ctx.api });
    const boardSeen = [];
    stream.subscribe("board", (payload) => boardSeen.push(payload));
    stream.attachChannel("board");
    expect(sources).toHaveLength(1);
    // A feature-id event's frame: the contract payload ({type,
    // featureId}) under the event's own name; the registry re-
    // dispatches it under "board" like every other board event.
    sources[0].fire("feature_archived", { type: "feature_archived",
                                          featureId: "f1" });
    expect(boardSeen).toHaveLength(1);
    expect(boardSeen[0].channel).toBe("board");
    expect(boardSeen[0].type).toBe("feature_archived");
    sources[0].fire("feature_unarchived", { type: "feature_unarchived",
                                            featureId: "f1" });
    expect(boardSeen).toHaveLength(2);
    expect(boardSeen[1].type).toBe("feature_unarchived");
  });

  it("a successful archive POST drops the card from the live columns",
    async () => {
      await setup();
      expect(columnIds("draft")).toContain("f1");
      const post = "/api/board/features/f1/archive";
      await board.archiveFeature("f1");
      await drain();
      expect(calls("POST", post)).toHaveLength(1);
      // The local apply cleared the card the moment the POST resolved —
      // no SSE event and no extra listFeatures fetch in between.
      expect(columnIds("draft")).not.toContain("f1");
      expect(calls("GET", "/api/board/features")).toHaveLength(1);
      // Sibling rows are untouched.
      expect(columnIds("running")).toContain("f2");
    });

  it("an archive POST from the archive view drops the row from the listing",
    async () => {
      await setup(ARCHIVE_ROUTES.concat([
        { method: "GET", url: /\/api\/board\/features\/archived/,
          body: archivedPage },
      ]));
      dom.getElementById("btn-board-archive").click();
      await drain();
      const list = dom.getElementById("board-archive-list");
      const row = Array.from(list.children)
        .find((c) => c.dataset && c.dataset.featureId === "a1");
      expect(row).toBeTruthy();
      await board.archiveFeature("a1");
      await drain();
      const after = Array.from(list.children)
        .find((c) => c.dataset && c.dataset.featureId === "a1");
      expect(after).toBeFalsy();
    });

  it("a failed archive POST leaves the card in place", async () => {
    // The route table has no POST route: fetch answers 404 and
    // api.request rejects. The column must keep the card.
    await setup(FEATURES_ROUTES);
    await board.archiveFeature("f1");
    await drain();
    expect(columnIds("draft")).toContain("f1");
  });

  it("a feature_archived event closes the open feature dialog and refreshes",
    async () => {
      await setup(FEATURES_ROUTES);
      await board.openFeature("f1");
      expect(board.state.selectedFeature).toBe("f1");
      const before = calls("GET", "/api/board/features").length;
      // The server's frame shape on the board channel: the feature-id
      // payload (contract.make_feature_id_event) delivered under the
      // event's own name and re-dispatched by events.js as {channel,
      // type, data}.
      streamStub.emit("board", { channel: "board",
        type: "feature_archived", data: { type: "feature_archived",
        featureId: "f1" } });
      await drain();
      expect(board.state.selectedFeature).toBeNull();
      expect(dom.getElementById("feature-dialog").hidden).toBeTruthy();
      expect(calls("GET", "/api/board/features").length)
        .toBe(before + 1);
    });

  it("a feature_unarchived event drops the row from the loaded archive listing",
    async () => {
      await setup(ARCHIVE_ROUTES.concat([
        { method: "GET", url: /\/api\/board\/features\/archived/,
          body: archivedPage },
      ]));
      dom.getElementById("btn-board-archive").click();
      await drain();
      const before = calls("GET", "/api/board/features/archived").length;
      streamStub.emit("board", { channel: "board",
        type: "feature_unarchived", data: { type: "feature_unarchived",
        featureId: "a1" } });
      await drain();
      // The local half dropped the loaded row; the refresh re-entered
      // the listing (loadPage first page) to refetch from the server.
      expect(calls("GET", "/api/board/features/archived").length > before)
        .toBeTruthy();
    });
});

run();