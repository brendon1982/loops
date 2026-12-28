"use strict";

// Shared scroll pinning for the board dialogs. scrollBottom (dom.js)
// pins a thread to the bottom; this file pins scroll areas to the
// TOP, the position every board-dialog scroll area must land at when
// its panel becomes visible: every open() discards its panel
// content, so any surviving scroll position is stale by definition.
//
// The timing trap is the same one the goal dialog's events
// bottom-pin documents: writing scrollTop on a display:none subtree
// is a silent no-op, so a pin written before the panel is visible
// never reaches the container. Every caller pins at visibility seams
// (a tab's onSelect, which wireTabs runs after the unhide; or after
// the container is made visible).

// scrollTopTop(node) — pin the scroll container to the top (the
// mirror of dom.js's scrollBottom). The caller is responsible for the
// node being visible at call time; pinning a hidden container is a
// silent no-op the browser discards.
function scrollTopTop(node) {
  if (!node) return;
  node.scrollTop = 0;
}
