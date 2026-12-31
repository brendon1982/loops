"use strict";

// Tests for the chat view's subagents HEADER BUTTON (static/js/
// chat-subagents.js + the chat.js/chat-stream.js wiring): the button's
// visibility rule and the delete button's fixed position in the
// cluster. The dialog itself (run rail, Log / Result / Prompt views,
// live transcript) lives in chat-subagents-dialog.test.js; both files
// share chat-subagents-test-helpers.js.

const { describe, it, expect, flush, run } = require("./harness.js");
const acc = require("./chat-subagents-test-helpers.js");
const { setup, openChat1 } = acc;

describe("Chat subagents: header button visibility", () => {
  it("the delete button keeps its position as the last cluster child with the subagents button present", async () => {
    await setup(acc.subagentRoutes({ runs: [] }));
    await openChat1();
    // The chat header's cluster: the one inside #chat-thread (the
    // dialog's own cluster lives outside the thread, later in the
    // partial). Element-level selectors support simple selectors only.
    const clusters = acc.dom.getElementById("chat-thread")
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

  it("the subagents button is hidden when the chat has no runs", async () => {
    await setup(acc.subagentRoutes({ runs: [] }));
    await openChat1();
    expect(acc.dom.getElementById("btn-subagents-chat").hidden)
      .toBeTruthy();
  });

  it("the subagents button is visible when the chat has at least one run", async () => {
    await setup(acc.subagentRoutes({ runs: [acc.runFixture({})] }));
    await openChat1();
    expect(acc.dom.getElementById("btn-subagents-chat").hidden)
      .toBeFalsy();
  });

  it("the subagents button is hidden again when the selection is cleared", async () => {
    await setup(acc.subagentRoutes({ runs: [acc.runFixture({})] }));
    await openChat1();
    expect(acc.dom.getElementById("btn-subagents-chat").hidden)
      .toBeFalsy();
    const chat = acc.chat;
    chat.state.selected = null;
    chat.state.chats = [];
    chat.renderList();
    // syncPanels runs through the drop path in production; here the
    // selection clear goes through the module's own sync via refresh.
    await chat.refresh();
    expect(acc.dom.getElementById("btn-subagents-chat").hidden)
      .toBeTruthy();
    // The dialog never survives the selection drop.
    expect(acc.dom.getElementById("subagents-dialog").hidden)
      .toBeTruthy();
  });
});

run();
