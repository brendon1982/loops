"use strict";


// Tests for the watch-pending banner and stick-to-bottom scroll:
// a bottom-pinned view must stay pinned when the banner or the
// queue strip / attachment tray toggles (static/js/chat.js
// scroll wiring, dom.js createScrollBottomGuard).

const { describe, it, expect, flush, run } =
  require("./harness.js");
const { CHAT_C1, CHATS, chatsFixture, messageDivs } =
  require("./chat-test-helpers.js");

describe("Chat watch-banner scroll behavior", () => {
  let setup = require("./chat-test-helpers.js").setup;
  // Per-boot accessors: setup() (chat-test-helpers.js) refills these
  // getters' backing state on every call; reading them inside each
  // test (not at import time) is what keeps them in sync with boot.
  const acc = require("./chat-test-helpers.js");
  let dom = acc.dom, ctx = acc.ctx, chat = acc.chat;
  let confirmDialog = acc.confirmDialog, fetchMock = acc.fetchMock,
    streamStub = acc.streamStub;
  const _setup = setup;
  setup = (routes) => {
    const p = _setup(routes);
    // Refresh synchronously: _setup() reassigns the backing state
    // before its first await, so callers that do not await setup
    // still see the new module before touching the DOM (matches
    // the original single-file semantics).
    dom = acc.dom; ctx = acc.ctx; chat = acc.chat;
    confirmDialog = acc.confirmDialog; fetchMock = acc.fetchMock;
    streamStub = acc.streamStub;
    return p;
  };

  // -- Watch-pending banner and stick-to-bottom scroll ----------------------
  // The chat is parked on a watch (chat parks on a watch of a feature or
  // goal): the engine publishes watch_parked and setWatchPending(true)
  // shows the waiting banner. The banner #chat-watch-pending is a
  // SIBLING of the scroll container #chat-messages inside .chat-scroll,
  // a fixed-height flex column; #chat-messages is flex: 1; min-height: 0.
  // Showing the banner therefore SHRINKS #chat-messages's clientHeight
  // by the banner's box height while scrollTop is untouched — a pure
  // layout shift no script causes. Before the scroll guard existed
  // (dom.js createScrollBottomGuard), a bottom-pinned view rode the
  // banner's height above the bottom and stayed unpinned, so the next
  // streamed message was not followed either.
  //
  // The harness's fake DOM ignores CSS (no automatic reflow), so the
  // test applies the browser's layout delta by hand at the moment the
  // banner toggles: clientHeight changes by the banner's box height.
  describe("watch-pending banner does not unpin a bottom-pinned view", () => {
    // Layout the fake DOM would never compute on its own (it ignores
    // CSS), so the wrapper applies it by hand:
    //   - AREA_HEIGHT: the container's clientHeight with the banner
    //     hidden.
    //   - BANNER_HEIGHT: the banner's box height when shown (the
    //     wrapper fires the recorded ResizeObserver alongside the
    //     delta, like a browser). .chat-watch-pending is padding
    //     6px+6px + 1px border top+bottom + the 0.8rem line box
    //     (~15px), plus the Cancel-watch button that pairs with it
    //     (un-hidden by the same toggle). Its text wraps on a narrow
    //     chat column, so the line + button stack: ~30px of content
    //     + 12px padding + 2px border ≈ 44px. That exceeds
    //     SCROLL_BOTTOM_THRESHOLD (40px), so without a re-pin the
    //     pinned view is pushed OUT of the "at the bottom" band and
    //     the next streamed message is not followed either.
    //
    // Baseline fire: a real browser delivers one observer callback
    // right after observe() (initial observation), which is what
    // records the container's pre-banner height as the guard's
    // baseline. Tests fire that initial callback (fireBaseline())
    // after setting up the pinned geometry and before any toggle, so
    // the guard compares against the correct pre-change height.
    const AREA_HEIGHT = 100;
    const BANNER_HEIGHT = 44;
    // A 300px-tall transcript in a 100px window: pinned at scrollTop
    // 200. Bubbles are 60px each so appends grow scrollHeight by 60.
    function pinToBottom(area) {
      area._childHeight = 60;
      area.clientHeight = AREA_HEIGHT;
      area.scrollHeight = 300;
      area.scrollTop = 200;
      fireBaseline(area);
    }

    // The browser's initial observer callback after observe(): lets
    // the guard record the pre-change clientHeight as its baseline.
    function fireBaseline(area) {
      if (area._resizeObserver) area._resizeObserver.fire();
    }

    // The banner's hidden-attribute toggle, wrapped with the layout
    // consequence a real browser computes at the exact moment the
    // attribute flips: clientHeight changes by the banner's box
    // height; scrollHeight and scrollTop are untouched. The wrapper
    // is the seam the fix hooks: after the hand-applied delta lands,
    // it fires the container's ResizeObserver (harness seam — the
    // fake records it on the element during observe()), which is the
    // hook the production scroll guard (dom.js createScrollBottom-
    // Guard) uses to re-pin a view that was at the bottom beforehand.
    function withBannerLayout(banner, area, fn) {
      const before = banner.hidden;
      fn();
      if (banner.hidden !== before) {
        area.clientHeight = banner.hidden
          ? AREA_HEIGHT
          : AREA_HEIGHT - BANNER_HEIGHT;
        if (area._resizeObserver) area._resizeObserver.fire();
      }
    }

    async function setupPinnedChat() {
      await setup([
        { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
        { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      ]);
      await chat.refresh();
      dom.getElementById("chat-list").children[0].children[0].click();
      await flush();
      const area = dom.getElementById("chat-messages");
      pinToBottom(area);
      return area;
    }

    it("keeps the view pinned to the bottom when the banner appears on watch_parked", async () => {
      const area = await setupPinnedChat();
      expect(ctx.isAtBottom(area)).toBeTruthy();
      const banner = dom.getElementById("chat-watch-pending");
      // The production path: the engine parks the turn on a watch and
      // publishes watch_parked; setWatchPending(true) shows the banner.
      // The emit runs inside the layout wrapper so the container-height
      // delta lands at the exact moment the attribute flips — which is
      // when a browser recomputes the flex layout.
      withBannerLayout(banner, area, () => {
        streamStub.emit("watch_parked", {
          chatId: "c1", name: "goal_watch", target: "g9", until: "done",
        });
      });
      expect(banner.hidden).toBeFalsy();
      // The view must remain at the bottom of the (now shorter)
      // container: the guard re-pins on the container resize, so the
      // distance from the bottom is zero rather than BANNER_HEIGHT px
      // above it (the old break).
      const distanceFromBottom = area.scrollHeight - area.scrollTop
        - area.clientHeight;
      if (distanceFromBottom !== 0) {
        throw new Error(
          "watch-pending banner unpinned the bottom-pinned view: distance "
          + "from bottom is " + distanceFromBottom + "px after the banner "
          + "appeared (threshold " + ctx.SCROLL_BOTTOM_THRESHOLD
          + "px); no code re-pins on the banner's layout shift");
      }
    });

    it("keeps the view pinned when the banner appears on chat open with a parked chat", async () => {
      // The same break on the other production entry point: opening a
      // chat whose server record carries watchPending=true shows the
      // banner through open()'s setWatchPending(chat.watchPending),
      // right after renderMessages's land-at-bottom.
      await setup([
        { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
        { method: "GET", url: "/api/chats/c1", body: {
          ...CHAT_C1, watchPending: true,
        } },
      ]);
      await chat.refresh();
      const banner = dom.getElementById("chat-watch-pending");
      const area = dom.getElementById("chat-messages");
      // The open click drives the real path: open() fetches the
      // record, renderMessages lands the view at the bottom, and
      // setWatchPending(chat.watchPending) shows the banner.
      dom.getElementById("chat-list").children[0].children[0].click();
      await flush();
      // First assert the production trigger: the open path really
      // shows the banner for a parked record.
      expect(banner.hidden).toBeFalsy();
      // The fake DOM does not run flex layout, so apply by hand what
      // the browser computes once the banner is visible: the
      // container's clientHeight shrinks by the banner's box height
      // while scrollTop is untouched. Start from a browser-
      // consistent pinned view (renderMessages left the view at the
      // bottom; the fake DOM's scrollBottom does not clamp, so
      // normalize to the real-browser pinned position first).
      area._childHeight = 60;
      area.clientHeight = AREA_HEIGHT;
      area.scrollHeight = 300;
      area.scrollTop = 300 - AREA_HEIGHT;
      // The guard's initial-observation baseline (pre-banner height)
      // lands before the delta, like the browser's observe() callback.
      fireBaseline(area);
      area.clientHeight = AREA_HEIGHT - BANNER_HEIGHT;
      // Fire the resize seam like withBannerLayout does: a browser
      // notifies the scroll guard of the container resize the moment
      // the banner becomes visible.
      if (area._resizeObserver) area._resizeObserver.fire();
      await flush();
      const distanceFromBottom = area.scrollHeight - area.scrollTop
        - area.clientHeight;
      if (distanceFromBottom !== 0) {
        throw new Error(
          "opening a parked chat unpinned the bottom-pinned view: "
          + "distance from bottom is " + distanceFromBottom + "px after "
          + "the banner appeared (threshold "
          + ctx.SCROLL_BOTTOM_THRESHOLD + "px)");
      }
    });

    it("follows the next streamed message after the banner appeared", async () => {
      const area = await setupPinnedChat();
      const banner = dom.getElementById("chat-watch-pending");
      // Banner appears on watch_parked, with its layout delta applied
      // at the toggle moment (see the wrapper comment above).
      withBannerLayout(banner, area, () => {
        streamStub.emit("watch_parked", {
          chatId: "c1", name: "goal_watch", target: "g9", until: "done",
        });
      });
      // The chat can still emit while parked (tool progress lands as
      // message events). A view that was pinned before the banner
      // appeared must still be followed.
      streamStub.emit("message", { chatId: "c1", seq: 3, role: "assistant",
        content: "progress while parked" });
      await flush();
      // appendMessage re-pins only when isAtBottom was true at append
      // time. With the re-pin on the banner toggle the view is still
      // at the bottom, so the append is followed; this assertion pins
      // the contract end-to-end (before the fix the banner's 44px
      // displacement exceeded the 40px threshold and the append never
      // re-pinned).
      if (area.scrollTop !== area.scrollHeight) {
        throw new Error(
          "streamed message not followed after the watch-pending banner "
          + "appeared: scrollTop is " + area.scrollTop + ", bottom is "
          + area.scrollHeight + " (the banner's layout shift unpinned "
          + "the view and no re-pin restored it)");
      }
    });

    it("keeps the view pinned when the banner hides again", async () => {
      // Open the chat already parked (server record carries
      // watchPending=true), so the Cancel-watch button is wired up
      // from the start — that is the production hide path this test
      // exercises.
      await setup([
        { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
        { method: "GET", url: "/api/chats/c1", body: {
          ...CHAT_C1, watchPending: true,
        } },
        { method: "POST", url: /\/api\/chats\/c1\/cancel-watch$/,
          body: { ...CHAT_C1, watchPending: false } },
      ]);
      await chat.refresh();
      const banner = dom.getElementById("chat-watch-pending");
      const area = dom.getElementById("chat-messages");
      // The open click runs the real path: renderMessages lands the
      // view at the bottom, setWatchPending(true) shows the banner.
      dom.getElementById("chat-list").children[0].children[0].click();
      await flush();
      expect(banner.hidden).toBeFalsy();
      // Normalize to a browser-consistent pinned position with the
      // banner's height ALREADY accounted for (the open path showed
      // the banner; the fake DOM's scrollBottom does not clamp), then
      // record the guard's baseline, like the chat-open test above.
      area._childHeight = 60;
      area.clientHeight = AREA_HEIGHT - BANNER_HEIGHT;
      area.scrollHeight = 300;
      area.scrollTop = 300 - (AREA_HEIGHT - BANNER_HEIGHT);
      fireBaseline(area);
      // Hiding the banner GROWS the container's clientHeight back.
      // The guard's invariant: a view pinned before the layout change
      // stays pinned after it — in BOTH directions. Without the
      // re-pin the view would be left BANNER_HEIGHT px BELOW the
      // (moved) bottom: a downward jump.
      // The real production hide path: the user clicks Cancel watch,
      // the server answers with watchPending=false, and
      // setWatchPending(false) hides the banner. The hide is an async
      // round-trip, so the layout consequence cannot be wrapped around
      // the click synchronously (the attribute has not flipped yet at
      // the wrapper's post-click check). Instead: run the click, let
      // the handler complete, then apply by hand what the browser
      // computes once the attribute flips — the same pattern as the
      // chat-open test above.
      dom.getElementById("btn-cancel-watch").click();
      await flush();
      if (!banner.hidden) {
        throw new Error("Cancel watch did not hide the watch-pending banner");
      }
      // The browser's layout consequence of the hide, applied by hand
      // (the fake DOM does not run flex layout): clientHeight grows
      // back by the banner's height, then the guard's resize seam
      // fires — exactly like the chat-open test does for the show.
      area.clientHeight = AREA_HEIGHT;
      if (area._resizeObserver) area._resizeObserver.fire();
      await flush();
      const distanceFromBottom = area.scrollHeight - area.scrollTop
        - area.clientHeight;
      if (distanceFromBottom !== 0) {
        throw new Error(
          "hiding the watch-pending banner unpinned the view: distance "
          + "from bottom is " + distanceFromBottom + "px after the banner "
          + "disappeared (threshold " + ctx.SCROLL_BOTTOM_THRESHOLD
          + "px)");
      }
    });

    it("does not yank a scrolled-up view when the banner appears", async () => {
      const area = await setupPinnedChat();
      // Scroll up to read history: the view sits well inside the
      // at-bottom threshold band before the layout change.
      area.scrollTop = 60;
      fireBaseline(area);
      const banner = dom.getElementById("chat-watch-pending");
      withBannerLayout(banner, area, () => {
        streamStub.emit("watch_parked", {
          chatId: "c1", name: "goal_watch", target: "g9", until: "done",
        });
      });
      expect(banner.hidden).toBeFalsy();
      // Stick-to-bottom semantics: pinning is only applied if the
      // view was at the bottom BEFORE the change. A scrolled-up view
      // keeps its absolute position — the guard must not move it.
      if (area.scrollTop !== 60) {
        throw new Error(
          "banner layout shift yanked a scrolled-up view: scrollTop "
          + "moved from 60 to " + area.scrollTop
          + " (pinning must only apply to a view that was at the "
          + "bottom before the change)");
      }
    });

    it("keeps a pinned view pinned when the queue strip toggles", async () => {
      const area = await setupPinnedChat();
      const strip = dom.getElementById("chat-queue-strip");
      // Audit finding: #chat-queue-strip is a SIBLING BELOW
      // .chat-scroll (outside the scroll container), so toggling it
      // does NOT change #chat-messages's clientHeight — the guard
      // cannot be triggered by it. Proven here: the toggle runs with
      // no resize fire on the area, and the pinned view stays put.
      streamStub.emit("queued", { chatId: "c1", id: 7,
        text: "queued while busy", created: 3 });
      await flush();
      expect(strip.hidden).toBeFalsy();
      if (area._resizeObserver) area._resizeObserver.fire();
      await flush();
      const distanceFromBottom = area.scrollHeight - area.scrollTop
        - area.clientHeight;
      if (distanceFromBottom !== 0) {
        throw new Error(
          "queue-strip toggle unpinned the view: distance from bottom "
          + "is " + distanceFromBottom + "px (the strip lives outside "
          + "the scroll container and must not affect the pin)");
      }
    });

    it("keeps a pinned view pinned when the attachment tray toggles", async () => {
      const area = await setupPinnedChat();
      const tray = dom.getElementById("chat-attachment-tray");
      // The vm context has no FileReader; the attachments module
      // resolves it lazily inside addFile, so install a synchronous
      // stub (same pattern as chat-attachments.test.js).
      if (!ctx.FileReader) {
        ctx.FileReader = class {
          readAsDataURL(file) {
            this.result = "data:" + file.type + ";base64," + file.data;
            if (this.onload) this.onload();
          }
        };
      }
      // Audit finding: #chat-attachment-tray is also a sibling BELOW
      // .chat-scroll (outside the scroll container), so toggling it
      // does NOT change #chat-messages's clientHeight either. Drive
      // the real production path: drop an image file on the chat
      // thread (chat-attachments.js onDrop).
      const dt = { types: ["Files"],
        files: [{ name: "dropped.png", type: "image/png", data: "abc123" }] };
      dom.getElementById("chat-thread").dispatchEvent({ type: "drop",
        dataTransfer: dt, preventDefault() {} });
      await flush();
      expect(tray.hidden).toBeFalsy();
      if (area._resizeObserver) area._resizeObserver.fire();
      await flush();
      const distanceFromBottom = area.scrollHeight - area.scrollTop
        - area.clientHeight;
      if (distanceFromBottom !== 0) {
        throw new Error(
          "attachment-tray toggle unpinned the view: distance from "
          + "bottom is " + distanceFromBottom + "px (the tray lives "
          + "outside the scroll container and must not affect the pin)");
      }
    });
  });

});

run();
