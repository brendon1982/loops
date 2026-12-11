"use strict";

const { describe, it, expect, afterEach, buildDom, installFetch, flush, run } = require("./harness.js");
const { loadClientModules, assembleIndexHtml } = require("./load.js");
const fs = require("fs");
const path = require("path");

const INDEX_HTML = assembleIndexHtml();

describe("Goals panel", () => {
  let ctx, dom, fetchMock, goals, confirmDialog;

  function setup(routes) {
    dom = buildDom(INDEX_HTML);
    ctx = loadClientModules();
    ctx.document = dom;
    fetchMock = installFetch(routes || []);
    const el = {
      goalList: dom.getElementById("goal-list"),
      editorPanel: dom.getElementById("editor-panel"),
      editorTitle: dom.getElementById("editor-title"),
      goalName: dom.getElementById("goal-name"),
      goalContent: dom.getElementById("goal-content"),
      editorMessage: dom.getElementById("editor-message"),
    };
    // The confirmation dialogue is a <confirm-dialog> custom element in
    // the assembled page; its internals live in its shadow root.
    confirmDialog = dom.querySelector("confirm-dialog");
    goals = ctx.createGoalsModule({
      api: ctx.api, el,
      confirm: (message, options) => confirmDialog.ask(message, options),
    });
    goals.wire();
  }

  afterEach(() => { if (fetchMock) fetchMock.restore(); });

  it("lists goal files with sizes", async () => {
    setup([{
      method: "GET", url: "/api/goals",
      body: { goals: [{ name: "GOAL.md", size: 2048, modified: 1 },
                      { name: "todo.txt", size: 512, modified: 2 }] },
    }]);
    await goals.refresh();
    const items = dom.getElementById("goal-list").children;
    expect(items).toHaveLength(2);
    expect(items[0].text()).toContain("GOAL.md");
    expect(items[0].text()).toContain("2.0 KB");
    expect(items[1].text()).toContain("todo.txt");
    expect(items[1].text()).toContain("512 B");
  });

  it("shows an empty-state message when there are no goals", async () => {
    setup([{ method: "GET", url: "/api/goals", body: { goals: [] } }]);
    await goals.refresh();
    const list = dom.getElementById("goal-list");
    expect(list.children).toHaveLength(1);
    expect(list.children[0].text()).toContain("No goal files");
  });

  it("opens a goal in the editor when clicked", async () => {
    setup([
      { method: "GET", url: "/api/goals",
        body: { goals: [{ name: "GOAL.md", size: 10, modified: 1 }] } },
      { method: "GET", url: "/api/goals/GOAL.md",
        body: { name: "GOAL.md", size: 10, content: "hello world" } },
    ]);
    await goals.refresh();
    dom.getElementById("goal-list").children[0].children[0].click();
    await flush();
    expect(dom.getElementById("editor-panel").hidden).toBeFalsy();
    expect(dom.getElementById("goal-name").value).toBe("GOAL.md");
    expect(dom.getElementById("goal-content").value).toBe("hello world");
  });

  it("renders each goal as a keyboard-focusable button inside its li", async () => {
    setup([{
      method: "GET", url: "/api/goals",
      body: { goals: [{ name: "GOAL.md", size: 10, modified: 1 }] },
    }]);
    await goals.refresh();
    const li = dom.getElementById("goal-list").children[0];
    const button = li.children[0];
    expect(button.tagName).toBe("BUTTON");
    expect(button.hasClass("item-button")).toBeTruthy();
    expect(button.text()).toContain("GOAL.md");
  });

  it("opens a goal when its button is activated", async () => {
    setup([
      { method: "GET", url: "/api/goals",
        body: { goals: [{ name: "GOAL.md", size: 10, modified: 1 }] } },
      { method: "GET", url: "/api/goals/GOAL.md",
        body: { name: "GOAL.md", size: 10, content: "hello world" } },
    ]);
    await goals.refresh();
    const button = dom.getElementById("goal-list").children[0].children[0];
    button.click();
    await flush();
    expect(dom.getElementById("editor-panel").hidden).toBeFalsy();
    expect(dom.getElementById("goal-name").value).toBe("GOAL.md");
  });

  it("marks the selected goal's li with the selected class", async () => {
    setup([
      { method: "GET", url: "/api/goals",
        body: { goals: [{ name: "GOAL.md", size: 10, modified: 1 }] } },
      { method: "GET", url: "/api/goals/GOAL.md",
        body: { name: "GOAL.md", size: 10, content: "hello" } },
    ]);
    await goals.refresh();
    dom.getElementById("goal-list").children[0].children[0].click();
    await flush();
    const li = dom.getElementById("goal-list").children[0];
    expect(li.hasClass("selected")).toBeTruthy();
  });

  it("creates a new goal when saving in new-goal mode", async () => {
    setup([
      { method: "POST", url: "/api/goals", status: 201, body: { name: "new.txt", size: 5 } },
      { method: "GET", url: "/api/goals", body: { goals: [] } },
    ]);
    dom.getElementById("btn-new").click();
    dom.getElementById("goal-name").value = "new.txt";
    dom.getElementById("goal-content").value = "content";
    await goals.save();
    const post = fetchMock.calls.find((c) => c.method === "POST");
    expect(post).toBeTruthy();
    expect(JSON.parse(post.options.body)).toEqual({ name: "new.txt", content: "content" });
    expect(dom.getElementById("editor-message").text()).toBe("Saved.");
  });

  it("asks for a file name before creating a goal", async () => {
    setup([]);
    dom.getElementById("btn-new").click();
    dom.getElementById("goal-name").value = "  ";
    await goals.save();
    expect(dom.getElementById("editor-message").hasClass("error")).toBeTruthy();
    expect(fetchMock.calls).toHaveLength(0);
  });

  it("renames a goal when the name field changes", async () => {
    setup([
      { method: "PUT", url: "/api/goals/old.txt", body: { name: "new.txt" } },
      { method: "GET", url: "/api/goals", body: { goals: [] } },
    ]);
    dom.getElementById("btn-new").click();
    // simulate an already-open goal by opening the editor via the API path
    goals.state.selected = "old.txt";
    dom.getElementById("goal-name").value = "new.txt";
    await goals.save();
    const put = fetchMock.calls.find((c) => c.method === "PUT");
    expect(put).toBeTruthy();
    expect(JSON.parse(put.options.body)).toEqual({ name: "new.txt" });
  });

  it("deletes the selected goal after confirmation", async () => {
    setup([
      { method: "DELETE", url: "/api/goals/gone.txt", body: { ok: true } },
      { method: "GET", url: "/api/goals", body: { goals: [] } },
    ]);
    goals.state.selected = "gone.txt";
    const removal = goals.remove();
    await flush();
    // The in-app confirmation dialogue is shown, not a browser confirm().
    expect(confirmDialog.shadowRoot.querySelector(".modal-overlay").hidden).toBeFalsy();
    confirmDialog.shadowRoot.querySelector(".modal-ok").click();
    await removal;
    const del = fetchMock.calls.find((c) => c.method === "DELETE");
    expect(del).toBeTruthy();
    expect(del.url).toBe("/api/goals/gone.txt");
  });

  it("keeps the goal when the delete dialogue is cancelled", async () => {
    setup([
      { method: "DELETE", url: /\/api\/goals\//, body: { ok: true } },
    ]);
    goals.state.selected = "keep.txt";
    const removal = goals.remove();
    await flush();
    confirmDialog.shadowRoot.querySelector(".modal-cancel").click();
    await removal;
    const del = fetchMock.calls.find((c) => c.method === "DELETE");
    expect(del).toBeFalsy();
    expect(goals.state.selected).toBe("keep.txt");
  });

  it("pre-populates the goal text area with the template for a new goal", async () => {
    setup([]);
    dom.getElementById("btn-new").click();
    expect(dom.getElementById("goal-content").value).toBe(
      "# Goal\n\nThe goal\n\n## Acceptance criteria\n- ");
  });

  it("saves a new goal with the template text when the user only names it", async () => {
    setup([
      { method: "POST", url: "/api/goals", status: 201, body: { name: "new.txt", size: 40 } },
      { method: "GET", url: "/api/goals", body: { goals: [] } },
    ]);
    dom.getElementById("btn-new").click();
    dom.getElementById("goal-name").value = "new.txt";
    await goals.save();
    const post = fetchMock.calls.find((c) => c.method === "POST");
    expect(JSON.parse(post.options.body)).toEqual({
      name: "new.txt",
      content: "# Goal\n\nThe goal\n\n## Acceptance criteria\n- ",
    });
  });

  it("does not alter an existing goal's text when editing it", async () => {
    const original = "# Goal\n\nMy existing goal\n\n## Acceptance criteria\n- one\n- two\n";
    setup([
      { method: "GET", url: "/api/goals",
        body: { goals: [{ name: "GOAL.md", size: original.length, modified: 1 }] } },
      { method: "GET", url: "/api/goals/GOAL.md",
        body: { name: "GOAL.md", size: original.length, content: original } },
      { method: "PUT", url: "/api/goals/GOAL.md", body: { ok: true } },
      { method: "GET", url: "/api/goals", body: { goals: [] } },
    ]);
    await goals.refresh();
    dom.getElementById("goal-list").children[0].children[0].click();
    await flush();
    // The editor shows the original text, not the template.
    expect(dom.getElementById("goal-content").value).toBe(original);
    await goals.save();
    const put = fetchMock.calls.find((c) => c.method === "PUT");
    expect(JSON.parse(put.options.body)).toEqual({ content: original });
  });

  it("re-render keeps the same goal list item nodes", async () => {
    setup([{
      method: "GET", url: "/api/goals",
      body: { goals: [{ name: "GOAL.md", size: 2048, modified: 1 },
                      { name: "todo.txt", size: 512, modified: 2 }] },
    }]);
    await goals.refresh();
    const before = [...dom.getElementById("goal-list").children];
    // A second refresh with the same catalogue: the keyed render must
    // reuse the existing li nodes (identity preserved), not rebuild them.
    await goals.refresh();
    const after = [...dom.getElementById("goal-list").children];
    expect(after).toHaveLength(2);
    expect(after[0]).toBe(before[0]);
    expect(after[1]).toBe(before[1]);
  });

  it("adding and removing goals reconciles the list by file name", async () => {
    setup([{
      method: "GET", url: "/api/goals",
      body: { goals: [{ name: "GOAL.md", size: 2048, modified: 1 },
                      { name: "todo.txt", size: 512, modified: 2 }] },
    }]);
    await goals.refresh();
    // Removing todo.txt: its li is dropped, GOAL.md's li survives.
    goals.state.goals = [{ name: "GOAL.md", size: 2048, modified: 1 }];
    goals.render();
    let items = dom.getElementById("goal-list").children;
    expect(items).toHaveLength(1);
    expect(items[0].dataset.goalName).toBe("GOAL.md");
    // Adding notes.txt: the new li is appended, GOAL.md's li is kept.
    goals.state.goals = [{ name: "GOAL.md", size: 2048, modified: 1 },
                         { name: "notes.txt", size: 100, modified: 3 }];
    goals.render();
    items = dom.getElementById("goal-list").children;
    expect(items).toHaveLength(2);
    expect(items[0].dataset.goalName).toBe("GOAL.md");
    expect(items[1].dataset.goalName).toBe("notes.txt");
  });

  it("surfaces API errors in the editor message", async () => {
    setup([{ method: "GET", url: "/api/goals/missing.txt", status: 404,
             body: { error: "Goal file not found: missing.txt" } }]);
    await goals.open("missing.txt");
    expect(dom.getElementById("editor-message").hasClass("error")).toBeTruthy();
    expect(dom.getElementById("editor-message").text())
      .toContain("Goal file not found");
  });
});

run();
