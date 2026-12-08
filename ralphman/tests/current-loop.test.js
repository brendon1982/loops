"use strict";

const { describe, it, expect, buildDom, installFetch, run, flush, afterEach } = require("./harness.js");
const { loadClientModules } = require("./load.js");
const fs = require("fs");
const path = require("path");

const INDEX_HTML = fs.readFileSync(
  path.join(__dirname, "..", "static", "index.html"), "utf-8");

const GOAL_BODY = "# Goal\n\nView the current loop.\n";
const PROGRESS_BODY = "# Progress\n\nDone.\n";

describe("Current Loop view", () => {
  let ctx, dom, el, mod, fetchMock;

  function setup(routes) {
    dom = buildDom(INDEX_HTML);
    ctx = loadClientModules();
    ctx.document = dom;
    el = {
      currentLoopGoal: dom.getElementById("current-loop-goal"),
      currentLoopGoalTitle: dom.getElementById("current-loop-goal-title"),
      currentLoopProgress: dom.getElementById("current-loop-progress"),
      currentLoopProgressTitle: dom.getElementById("current-loop-progress-title"),
      currentLoopStatus: dom.getElementById("current-loop-status"),
      currentLoopMessage: dom.getElementById("current-loop-message"),
      btnRefreshCurrentLoop: dom.getElementById("btn-refresh-current-loop"),
    };
    fetchMock = installFetch(routes || [{
      method: "GET",
      url: "/api/current-loop",
      body: {
        goal: { name: "GOAL.md", size: GOAL_BODY.length, content: GOAL_BODY, missing: false },
        progress: { name: "PROGRESS.md", size: PROGRESS_BODY.length, content: PROGRESS_BODY, missing: false },
        loopRunning: false,
      },
    }]);
    mod = ctx.createCurrentLoopModule({ api: ctx.api, el });
    mod.wire();
  }

  afterEach(() => { if (fetchMock) fetchMock.restore(); });

  it("has a side menu item called Current Loop", () => {
    setup();
    const button = dom.querySelectorAll("button")
      .find((b) => b.dataset.view === "current-loop");
    expect(button).toBeTruthy();
    expect(button.textContent.trim()).toBe("Current Loop");
  });

  it("shows the goal and progress contents after a refresh", async () => {
    setup();
    await mod.refresh();
    expect(el.currentLoopGoal.textContent).toBe(GOAL_BODY);
    expect(el.currentLoopProgress.textContent).toBe(PROGRESS_BODY);
    expect(el.currentLoopGoalTitle.textContent).toContain("GOAL.md");
    expect(el.currentLoopProgressTitle.textContent).toContain("PROGRESS.md");
  });

  it("shows the loop status", async () => {
    setup([{
      method: "GET",
      url: "/api/current-loop",
      body: {
        goal: { name: "GOAL.md", size: 1, content: "g", missing: false },
        progress: { name: "PROGRESS.md", size: 1, content: "p", missing: false },
        loopRunning: true,
      },
    }]);
    await mod.refresh();
    expect(el.currentLoopStatus.textContent).toBe("Loop running");
    expect(el.currentLoopStatus.hasClass("running")).toBeTruthy();
    expect(el.currentLoopStatus.dataset.status).toBe("running");
  });

  it("shows stopped status with the stopped data-status", async () => {
    setup();
    await mod.refresh();
    expect(el.currentLoopStatus.textContent).toBe("Loop stopped");
    expect(el.currentLoopStatus.hasClass("stopped")).toBeTruthy();
    expect(el.currentLoopStatus.dataset.status).toBe("stopped");
  });

  it("exposes the status element as an ARIA live region", () => {
    setup();
    expect(el.currentLoopStatus.getAttribute("role")).toBe("status");
    expect(el.currentLoopStatus.getAttribute("aria-live")).toBe("polite");
    expect(el.currentLoopStatus.dataset.status).toBe("stopped");
  });

  it("the refresh button re-fetches the files", async () => {
    let count = 0;
    setup([{
      method: "GET",
      url: "/api/current-loop",
      body: () => {
        count++;
        return {
          goal: { name: "GOAL.md", size: 0, content: "goal v" + count, missing: false },
          progress: { name: "PROGRESS.md", size: 0, content: "progress v" + count, missing: false },
          loopRunning: false,
        };
      },
    }]);
    await mod.refresh();
    expect(el.currentLoopGoal.textContent).toBe("goal v1");
    el.btnRefreshCurrentLoop.click();
    await flush();
    expect(el.currentLoopGoal.textContent).toBe("goal v2");
    expect(el.currentLoopProgress.textContent).toBe("progress v2");
    expect(count).toBe(2);
  });

  it("shows a placeholder when a file is missing", async () => {
    setup([{
      method: "GET",
      url: "/api/current-loop",
      body: {
        goal: { name: "GOAL.md", size: 0, content: "", missing: true },
        progress: { name: "PROGRESS.md", size: 0, content: "", missing: true },
        loopRunning: false,
      },
    }]);
    await mod.refresh();
    expect(el.currentLoopGoal.textContent).toContain("No goal file found.");
    expect(el.currentLoopProgress.textContent).toContain("No progress file found.");
  });

  it("reports API errors in the message line", async () => {
    setup([{ method: "GET", url: "/api/current-loop", status: 500, body: { error: "boom" } }]);
    await mod.refresh();
    expect(el.currentLoopMessage.textContent).toBe("boom");
    expect(el.currentLoopMessage.hasClass("error")).toBeTruthy();
  });
});

describe("Current Loop navigation", () => {
  let ctx, dom, nav;

  function setup() {
    dom = buildDom(INDEX_HTML);
    ctx = loadClientModules();
    ctx.document = dom;
    const el = {
      views: {
        goals: dom.getElementById("goals-view"),
        feeder: dom.getElementById("feeder-view"),
        "current-loop": dom.getElementById("current-loop-view"),
        settings: dom.getElementById("settings-view"),
        chat: dom.getElementById("chat-view"),
        logs: dom.getElementById("logs-view"),
      },
      navButtons: dom.querySelectorAll("button"),
    };
    nav = ctx.createNavModule({ el });
    nav.wire();
  }

  it("switches to the current loop view when its button is clicked", () => {
    setup();
    const button = dom.querySelectorAll("button")
      .find((b) => b.dataset.view === "current-loop");
    expect(button).toBeTruthy();
    button.click();
    expect(nav.active()).toBe("current-loop");
    expect(dom.getElementById("current-loop-view").hidden).toBeFalsy();
    expect(dom.getElementById("goals-view").hidden).toBeTruthy();
    expect(button.hasClass("active")).toBeTruthy();
  });

  it("switches to the settings view when its button is clicked", () => {
    setup();
    const button = dom.querySelectorAll("button")
      .find((b) => b.dataset.view === "settings");
    expect(button).toBeTruthy();
    button.click();
    expect(nav.active()).toBe("settings");
    expect(dom.getElementById("settings-view").hidden).toBeFalsy();
    expect(dom.getElementById("goals-view").hidden).toBeTruthy();
    expect(button.hasClass("active")).toBeTruthy();
  });
});

run();
