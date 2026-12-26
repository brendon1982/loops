"use strict";

// Shared anchored-popover positioning (popover-position.js).
//
// ONE positioning discipline for anchored flyouts: given the menu
// node, an anchor description and its positioned host panel, seat the
// menu at the anchor's current placement and then flip/shift it so it
// stays fully inside the viewport. The seat and the guards were
// extracted from the chat row flyout (chat-status.js, first consumer);
// other flyouts (board-card-flyout, board-action-menu,
// chat-message-menu) adopt it as they migrate.
//
// Plain browser script (no modules): loaded in foot.html /
// tests/load.js BEFORE its consumers (chat-status.js first).
//
// Contract: call AFTER appending the menu to its host. The helper
// measures the appended node (a detached node reports a zero rect),
// converts the viewport coordinates through the host rect (the menu
// is position: absolute inside the host), and writes inline left/top.
//
// Shim-guard discipline: in environments without a layout engine
// (no window, a missing rect method, or a zero-width measured rect —
// the test shim) NO positioning is applied and the CSS fallback
// seating stands.
//
// positionAnchoredPopover(menu, spec) — spec keys:
//   host   — the positioned ancestor (position: relative) the menu
//            lives inside (appended, or in the caller's own DOM); its
//            rect converts viewport offsets to host-relative ones.
//            Required (the menu is absolutely positioned inside it);
//            a missing host rect skips the seat.
//   anchor — a NODE (measured via getBoundingClientRect) or a POINT
//            {x, y} in viewport coordinates.
//   side   — the caller-declared preferred placement. Node anchors:
//            "below" (default — the menu's top edge `gap` under the
//            anchor's bottom edge, flipped above when the viewport
//            bottom would clip; the horizontal placement stays the
//            stylesheet's), "below-left" (the same vertical seat with
//            the menu's left edge aligned to the anchor's left edge)
//            or "above" (the mirror). Point anchors: "bottom-right"
//            (default — the menu's top-left corner at the point, the
//            bottom edge at the point near the viewport bottom, the
//            right edge at the point near the right edge, clamped at
//            the viewport's left edge) or "top-left" (plain corner
//            seat, no flips).
//   gap    — the placement gap in px between the menu and the anchor
//            (default 4; point anchors seat a corner exactly at the
//            point and ignore it).
//   shift  — true (node anchors only, meaningful with "below-left"):
//            near the viewport's right edge, shift the menu left so
//            its right edge fits, clamped at the host's left edge
//            (the menu never crosses its positioned host).
//   hostScroll — true when the host is SCROLLABLE: the computed
//            offsets get the host's scrollLeft/scrollTop added back,
//            so they land in content coordinates and a scrolled
//            host does not seat the menu above the visible area.
//
// The menu's own stylesheet must size it by its content (e.g.
// `width: max-content`): an absolutely-positioned shrink-to-fit box
// measures against the offsets set here, so a stylesheet without an
// explicit width makes the placed width depend on where the anchor
// sits. The helper does not append, close or otherwise manage the
// menu's lifecycle: seating only.

function positionAnchoredPopover(menu, spec) {
  if (!menu || !spec || !spec.anchor) return;
  // Shim guard: no layout engine (no window, no rect methods, or a
  // zero-width measured rect) means no measurable geometry — leave
  // whatever the CSS fallback seated alone.
  if (typeof window === "undefined") return;
  if (!menu.getBoundingClientRect || !menu.style) return;
  const anchor = spec.anchor;
  const isPoint = typeof anchor.x === "number"
    && typeof anchor.y === "number";
  const host = spec.host || null;
  if (!host || !host.getBoundingClientRect) return;
  const hostRect = host.getBoundingClientRect();
  if (!hostRect) return;
  let anchorRect = null;
  if (!isPoint) {
    // A node anchor needs the anchor's placement rect too.
    if (!anchor.getBoundingClientRect) return;
    anchorRect = anchor.getBoundingClientRect();
    if (!anchorRect) return;
  }
  const menuRect = menu.getBoundingClientRect();
  // A zero-width rect means the shim reports no real layout: skip.
  if (!menuRect || !menuRect.width) return;
  const height = menuRect.height
    || (menuRect.bottom - (menuRect.top || 0));
  const gap = spec.gap === undefined ? 4 : spec.gap;
  // A scrollable host (the chat transcript) places the menu in
  // CONTENT coordinates: the scroll offsets are added back so a
  // scrolled container does not seat the menu above the visible area.
  const scrollLeft = spec.hostScroll ? (host.scrollLeft || 0) : 0;
  const scrollTop = spec.hostScroll ? (host.scrollTop || 0) : 0;
  let left = null;
  let top = null;
  if (isPoint) {
    const width = menuRect.width
      || (menuRect.right - (menuRect.left || 0));
    // The point anchor seats the requested corner exactly at the
    // point; "bottom-right" flips the opposite edge to the point near
    // each viewport edge so the menu stays fully visible.
    left = anchor.x;
    top = anchor.y;
    if ((spec.side || "bottom-right") === "bottom-right") {
      if (anchor.y + height > (window.innerHeight || 0)) {
        top = anchor.y - height;
      }
      if (anchor.x + width > (window.innerWidth || 0)) {
        // Seat the right edge at the point, clamped so the menu's
        // left edge never goes past the viewport's left edge.
        left = Math.max(0, anchor.x - width);
      }
    }
  } else {
    // The node anchor seats the menu against one edge of the anchor,
    // flipping to the opposite edge when the preferred side would
    // clip the viewport.
    const side = spec.side || "below";
    if (side === "above") {
      // The mirror of "below": the menu's bottom edge `gap` above the
      // anchor's top edge, flipped below when the top would clip.
      top = (anchorRect.top || 0) - height - gap;
      if (top < 0) top = (anchorRect.bottom || 0) + gap;
    } else if (side === "below-left") {
      // The menu's top edge `gap` under the anchor's bottom edge, its
      // left edge aligned with the anchor's left edge (the three-dots
      // flyout idiom). Flipped above when the bottom would clip; the
      // optional "shift" then keeps the right edge inside the
      // viewport by shifting left, clamped at the host's left edge
      // (the menu never crosses its host's left edge).
      top = (anchorRect.bottom || 0) + gap;
      if (top + height > (window.innerHeight || 0)) {
        top = (anchorRect.top || 0) - height - gap;
      }
      left = anchorRect.left || 0;
      if (spec.shift) {
        const width = menuRect.width
          || (menuRect.right - (menuRect.left || 0));
        if (left + width > (window.innerWidth || 0)) {
          left = Math.max(hostRect.left || 0,
            (window.innerWidth || 0) - width);
        }
      }
    } else {
      // "below": vertical seat only; the horizontal placement stays
      // the stylesheet's (the CSS fallback seat's column).
      top = (anchorRect.bottom || 0) + gap;
      if (top + height > (window.innerHeight || 0)) {
        top = (anchorRect.top || 0) - height - gap;
      }
    }
  }
  // The inline offsets are host-relative: the host is the positioned
  // ancestor.
  left = left === null ? null : left + scrollLeft - (hostRect.left || 0);
  top = top + scrollTop - (hostRect.top || 0);
  if (top !== null) menu.style.top = top + "px";
  if (left !== null) menu.style.left = left + "px";
}
