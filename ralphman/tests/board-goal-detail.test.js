"use strict";

const assert = require("assert");
const { describe, it, expect, flush, run } = require("./harness.js");
const { feature, goal, FEATURES, CARD_G1, EVENTS, ITERATIONS, HISTORY,
  FEATURE_HISTORY, SYSTEM_STOPPED, SYSTEM_RUNNING, eventsPage, bootBoard } =
  require("./board-fixtures.js");
const helpers = require("./board-goal-dialog-test-helpers.js");

describe("Board view: goal dialog", () => {
  // Per-boot handles; setup()/setupTwoRuns() capture them so the test
  // bodies keep the exact names from the monolith.
  let dom, ctx, board, confirmDialog, fetchMock, streamStub;

  function capture(handles) {
    ({ dom, ctx, board, confirmDialog, fetchMock, streamStub } = handles);
  }

  function setup(routes) {
    capture(helpers.setup(routes));
  }

  function setupTwoRuns() {
    capture(helpers.setupTwoRuns());
  }

  const { calls, featureDiv, goalRow, railEntries, pagedEvents,
    RUN_EVENTS, RUN_ITERATIONS } = helpers;
it("the goal dialog's history tab renders transitions, reasons and timestamps", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g3/history", body: { history: HISTORY } },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  dom.getElementById("goal-tab-history").click();
  await flush();
  expect(dom.getElementById("goal-history").hidden).toBeFalsy();
  expect(dom.getElementById("goal-events-wrap").hidden).toBeTruthy();
  const rows = dom.getElementById("goal-history").children;
  expect(rows).toHaveLength(3);
  // Newest at the bottom, chat-style: the create row is on top.
  expect(rows[0].textContent).toContain("created");
  expect(rows[0].textContent).toContain("\u2192");
  expect(rows[1].textContent).toContain("moved by user");
  expect(rows[2].textContent).toContain("scheduler");
  // Timestamps are rendered (locale-independent: just check a year).
  expect(/\d{4}/.test(rows[0].textContent)).toBeTruthy();
});
it("history rows label agent moves as moved by agent", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g3/history", body: { history: [
      { id: 1, card_id: "g3", from_column: "todo", to_column: "wip",
        reason: "agent", exit_status: null, error: null, created: 400 },
    ] } },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  dom.getElementById("goal-tab-history").click();
  await flush();
  const rows = dom.getElementById("goal-history").children;
  expect(rows).toHaveLength(1);
  expect(rows[0].textContent).toContain("moved by agent");
});
it("history rows show exit status and error when present", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g3/history", body: { history: [
      { id: 1, card_id: "g3", from_column: "todo", to_column: "failed",
        reason: "scheduler", exit_status: "failed", error: "loop crashed",
        created: 400 },
    ] } },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  dom.getElementById("goal-tab-history").click();
  await flush();
  const rows = dom.getElementById("goal-history").children;
  expect(rows).toHaveLength(1);
  expect(rows[0].textContent).toContain("failed");
  expect(rows[0].textContent).toContain("loop crashed");
});
it("an empty history shows a placeholder", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g3/history", body: { history: [] } },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  dom.getElementById("goal-tab-history").click();
  await flush();
  expect(dom.getElementById("goal-history").textContent)
    .toContain("No history yet.");
});
it("closing the goal dialog hides it", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  dom.getElementById("btn-goal-close").click();
  expect(board.state.selectedGoal).toBeNull();
  expect(dom.getElementById("goal-dialog").hidden).toBeTruthy();
});
it("opening a goal shows the Goal tab by default with the full body", async () => {
  setup();
  await board.refresh();
  await board.openGoal("g1");
  expect(dom.getElementById("goal-detail").hidden).toBeFalsy();
  expect(dom.getElementById("goal-events-wrap").hidden).toBeTruthy();
  expect(dom.getElementById("goal-history").hidden).toBeTruthy();
  expect(dom.getElementById("goal-tab-goal").hasClass("active")).toBe(true);
  expect(dom.getElementById("goal-tab-events").hasClass("active")).toBe(false);
  const body = dom.getElementById("goal-detail-body");
  expect(body.textContent).toContain("Do the thing.");
  // Every card field gets a labelled block. The Goal text
  // heading sits above the body; the Description block renders with
  // its heading and the empty-state message (CARD_G1 has no
  // description).
  expect(body.textContent).toContain("Goal text");
  const description = dom.getElementById("goal-detail-description");
  expect(description.textContent).toContain("Description");
  expect(description.textContent).toContain("No description.");
  const title = dom.getElementById("goal-detail-title");
  expect(title.textContent).toContain("Title");
  expect(title.textContent).toContain("Backlog goal");
});
it("the Goal tab renders the progress record and its timestamp", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" },
          progress: { text: "Halfway there.", updated: 500 } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  const progress = dom.getElementById("goal-detail-progress");
  expect(progress.textContent).toContain("Latest progress");
  expect(progress.textContent).toContain("Halfway there.");
  expect(/\d{4}/.test(progress.textContent)).toBeTruthy();
});
it("an empty progress record shows the empty state", async () => {
  setup();
  await board.refresh();
  await board.openGoal("g1");
  expect(dom.getElementById("goal-detail-progress").textContent)
    .toContain("No progress recorded yet.");
});
it("the Goal tab loads tags, links and comments on activation", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g3/tags", body: { tags: ["ui", "bug"] } },
    { method: "GET", url: "/api/board/cards/g3/links", body: { links: [
      { id: 1, from_id: "g3", to_id: "g1", kind: "depends_on",
        created: 100, direction: "out",
        card: { id: "g1", title: "Backlog goal", column: "backlog" } },
    ] } },
    { method: "GET", url: "/api/board/cards/g3/comments", body: { comments: [
      { id: 1, card_id: "g3", author: "user", text: "First note.", created: 100 },
    ] } },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  // Not fetched yet: the tab is the default, but the extras load on
  // activation (setGoalTab("goal") on open triggers the load).
  await flush();
  const tags = dom.getElementById("goal-detail-tags");
  expect(tags.textContent).toContain("ui");
  expect(tags.textContent).toContain("bug");
  const links = dom.getElementById("goal-detail-links");
  expect(links.textContent).toContain("depends on");
  expect(links.textContent).toContain("Backlog goal");
  const comments = dom.getElementById("goal-detail-comments");
  expect(comments.textContent).toContain("user");
  expect(comments.textContent).toContain("First note.");
});
it("backlog cards get editable tag chips; other columns are read-only", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g1", body: CARD_G1 },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g1/tags", body: { tags: ["ui"] } },
    { method: "GET", url: "/api/board/cards/g1/links", body: { links: [] } },
    { method: "GET", url: "/api/board/cards/g1/comments", body: { comments: [] } },
    { method: "POST", url: "/api/board/cards/g1/tags",
      body: (url) => ({ cardId: "g1", tags: ["ui", "new"] }) },
  ]);
  await board.refresh();
  await board.openGoal("g1");
  await flush();
  const tags = dom.getElementById("goal-detail-tags");
  const chip = tags.children[1].children[0];
  expect(chip.hasClass("board-goal-tag-chip")).toBe(true);
  const remove = Array.from(chip.children).find((c) => c.hasClass("board-goal-tag-remove"));
  expect(remove).toBeTruthy();
  const input = Array.from(tags.children[1].children)
    .find((c) => c.hasClass("board-goal-tag-input"));
  expect(input).toBeTruthy();
  // The tag input also carries the shared .input-field class: the
  // board-events.css delta rule assumes it is composed with the
  // shared resting box (background, border, focus treatment).
  expect(input.hasClass("input-field")).toBe(true);
  // The Add control is an icon-only plus button: no text, an svg
  // glyph, and a title + aria-label carrying the accessible name.
  const addButton = Array.from(tags.children[1].children)
    .find((c) => c.hasClass("board-goal-tag-add"));
  expect(addButton).toBeTruthy();
  expect(addButton.hasClass("icon-only")).toBe(true);
  expect(addButton.title).toBe("Add this tag");
  expect(addButton.attributes["aria-label"]).toBe("Add this tag");
  expect(addButton.find((c) => c.tagName === "SVG")).toBeTruthy();
  expect(addButton.textContent).toBe("");
  // Adding via the input calls the tags endpoint with the new name.
  input.value = "new";
  input.click(); // no-op; the Add button above is the real trigger
  addButton.click();
  await flush();
  const postCalls = calls("POST", "/api/board/cards/g1/tags");
  expect(postCalls).toHaveLength(1);
  expect(JSON.parse(postCalls[0].options.body)).toEqual({ add: ["new"] });
  expect(dom.getElementById("goal-detail-tags").textContent).toContain("new");
});
it("removing a tag chip calls the tags endpoint with remove", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g1", body: CARD_G1 },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g1/tags", body: { tags: ["ui"] } },
    { method: "GET", url: "/api/board/cards/g1/links", body: { links: [] } },
    { method: "GET", url: "/api/board/cards/g1/comments", body: { comments: [] } },
    { method: "POST", url: "/api/board/cards/g1/tags",
      body: () => ({ cardId: "g1", tags: [] }) },
  ]);
  await board.refresh();
  await board.openGoal("g1");
  await flush();
  const chip = dom.getElementById("goal-detail-tags").children[1].children[0];
  Array.from(chip.children).find((c) => c.hasClass("board-goal-tag-remove")).click();
  await flush();
  const postCalls = calls("POST", "/api/board/cards/g1/tags");
  expect(postCalls).toHaveLength(1);
  expect(JSON.parse(postCalls[0].options.body)).toEqual({ remove: ["ui"] });
});
it("inbound link rows flip their label: depended on by, not depends on", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g3/tags", body: { tags: [] } },
    { method: "GET", url: "/api/board/cards/g3/links", body: { links: [
      // g1 depends_on g3: seen from g3's card this row is INBOUND —
      // the label must read "depended on by", never "depends on".
      { id: 1, from_id: "g1", to_id: "g3", kind: "depends_on",
        created: 100, direction: "in",
        card: { id: "g1", title: "Backlog goal", column: "backlog" } },
      // The same kind, outbound, keeps the original label.
      { id: 2, from_id: "g3", to_id: "g2", kind: "depends_on",
        created: 101, direction: "out",
        card: { id: "g2", title: "Todo goal", column: "todo" } },
    ] } },
    { method: "GET", url: "/api/board/cards/g3/comments", body: { comments: [] } },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  await flush();
  const rows = Array.from(dom.getElementById("goal-detail-links").children)
    .filter((c) => c.hasClass("board-goal-link-row"));
  expect(rows).toHaveLength(2);
  expect(rows[0].textContent).toContain("\u2190 depended on by Backlog goal");
  expect(rows[0].textContent).not.toContain("depends on");
  expect(rows[1].textContent).toContain("depends on \u2192 Todo goal");
});
it("clicking a link row opens the linked goal's dialog", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g3/tags", body: { tags: [] } },
    { method: "GET", url: "/api/board/cards/g3/links", body: { links: [
      { id: 1, from_id: "g3", to_id: "g1", kind: "depends_on",
        created: 100, direction: "out",
        card: { id: "g1", title: "Backlog goal", column: "backlog" } },
    ] } },
    { method: "GET", url: "/api/board/cards/g3/comments", body: { comments: [] } },
    { method: "GET", url: "/api/board/cards/g1", body: CARD_G1 },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  await flush();
  const row = dom.getElementById("goal-detail-links").children[1].children[0];
  row.click();
  await flush();
  expect(board.state.selectedGoal).toBe("g1");
  expect(dom.getElementById("goal-dialog-title").textContent)
    .toBe("Backlog goal");
});
it("adding a comment posts to the comments endpoint and refreshes the thread", async () => {
  let commentRows = [
    { id: 1, card_id: "g3", author: "user", text: "First note.", created: 100 },
  ];
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g3/tags", body: { tags: [] } },
    { method: "GET", url: "/api/board/cards/g3/links", body: { links: [] } },
    { method: "GET", url: "/api/board/cards/g3/comments",
      body: () => ({ comments: commentRows }) },
    { method: "POST", url: "/api/board/cards/g3/comments",
      // The harness passes only (url) to body functions, so read the
      // posted text from the recorded fetch calls instead.
      body: () => {
        const post = fetchMock.calls.filter((c) => c.method === "POST"
          && c.url === "/api/board/cards/g3/comments");
        const text = JSON.parse(post[post.length - 1].options.body).text;
        commentRows = commentRows.concat([
          { id: 2, card_id: "g3", author: "user", text, created: 200 },
        ]);
        return { id: 2, card_id: "g3", author: "user", text, created: 200 };
      } },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  await flush();
  const comments = dom.getElementById("goal-detail-comments");
  const box = comments.children[comments.children.length - 1];
  const textarea = box.children[0];
  // The textarea carries the shared .input-field class (composed
  // with the board-events.css padding/resize deltas); a refactor
  // must not silently strip it back to browser-default styling.
  expect(textarea.hasClass("input-field")).toBe(true);
  // The submit control: a small icon-only plus button, no full-width
  // text button.
  const submit = box.children[1];
  expect(submit.hasClass("icon-only")).toBe(true);
  expect(submit.title).toBe("Add comment");
  expect(submit.attributes["aria-label"]).toBe("Add comment");
  expect(submit.find((c) => c.tagName === "SVG")).toBeTruthy();
  expect(submit.textContent).toBe("");
  textarea.value = "Second note.";
  submit.click();
  await flush();
  const postCalls = calls("POST", "/api/board/cards/g3/comments");
  expect(postCalls).toHaveLength(1);
  expect(JSON.parse(postCalls[0].options.body)).toEqual({ text: "Second note." });
  // The thread refreshed: both comments render, oldest first.
  const text = dom.getElementById("goal-detail-comments").textContent;
  assert.ok(text.indexOf("First note.") < text.indexOf("Second note."),
    "expected the older comment to render before the newer one");
  expect(textarea.value).toBe("");
});
it("the send-to-loop checkbox renders checked and posts the toggle", async () => {
  let commentRows = [
    { id: 7, card_id: "g3", author: "user", text: "Steer left.",
      created: 100, send_to_loop: 1 },
  ];
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g3/tags", body: { tags: [] } },
    { method: "GET", url: "/api/board/cards/g3/links", body: { links: [] } },
    { method: "GET", url: "/api/board/cards/g3/comments",
      body: () => ({ comments: commentRows }) },
    { method: "POST", url: "/api/board/cards/g3/comments/7/send-to-loop",
      body: () => {
        const post = fetchMock.calls.filter((c) => c.method === "POST"
          && c.url === "/api/board/cards/g3/comments/7/send-to-loop");
        const send = JSON.parse(post[post.length - 1].options.body).send;
        commentRows = commentRows.map((c) => Object.assign({}, c,
          { send_to_loop: send ? 1 : 0 }));
        return commentRows[0];
      } },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  await flush();
  const row = dom.getElementById("goal-detail-comments").children[1];
  const label = row.children[2];
  expect(label.hasClass("board-goal-comment-send")).toBe(true);
  const checkbox = label.children[0];
  expect(checkbox.checked).toBe(true);
  expect(checkbox.disabled).toBeFalsy();
  // Unchecking posts send=false and refreshes the thread.
  checkbox.checked = false;
  checkbox.dispatchEvent({ type: "change" });
  await flush();
  const postCalls = calls("POST", "/api/board/cards/g3/comments/7/send-to-loop");
  expect(postCalls).toHaveLength(1);
  expect(JSON.parse(postCalls[0].options.body)).toEqual({ send: false });
  // The refetch re-rendered the row with the box unchecked.
  const rerendered = dom.getElementById("goal-detail-comments").children[1];
  expect(rerendered.children[2].children[0].checked).toBe(false);
});
it("the send-to-loop checkbox is disabled outside wip", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g1", body: CARD_G1 },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g1/tags", body: { tags: [] } },
    { method: "GET", url: "/api/board/cards/g1/links", body: { links: [] } },
    { method: "GET", url: "/api/board/cards/g1/comments", body: { comments: [
      { id: 3, card_id: "g1", author: "user", text: "Old note.",
        created: 100, send_to_loop: 0 },
    ] } },
  ]);
  await board.refresh();
  await board.openGoal("g1");
  await flush();
  const row = dom.getElementById("goal-detail-comments").children[1];
  const checkbox = row.children[2].children[0];
  expect(checkbox.disabled).toBe(true);
  expect(checkbox.checked).toBe(false);
});

});

run();
