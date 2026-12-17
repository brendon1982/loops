"use strict";

// icons.js — shared icon helper for the live UI.
//
// Icons come from the vendored Heroicons 2.2.0 (MIT) sprite files in
// static/svg/vendor/: heroicons-24-outline.svg and
// heroicons-24-solid.svg. Each file is an SVG sprite whose <symbol>
// ids are prefixed with the variant name ("outline-" or "solid-"),
// e.g. "outline-paper-airplane" and "solid-paper-airplane". An icon
// is rendered by referencing a symbol through <use href="SPRITE#ID">;
// the symbols carry currentColor, so icons inherit the surrounding
// text color automatically.
//
// Usage: icon("paper-airplane") returns an HTML string like
//   <svg class="icon icon-outline" aria-hidden="true"><use href="/svg/vendor/heroicons-24-outline.svg#outline-paper-airplane"></use></svg>
// Options: { variant: "outline" | "solid" } picks the sprite;
// { size: "sm" | "lg" } adds an "icon-sm"/"icon-lg" size class on top
// of the default .icon sizing in css/base.css (~1.2em square).
// The variant class ("icon-outline" / "icon-solid") carries the
// fill/stroke paint in css/base.css: the sprite symbols have no
// presentation attributes, so the svg must supply them.
// Icon-only buttons must also carry aria-label + title for
// accessibility; the svg itself is aria-hidden.
//
// Pure string builder: no DOM access, no state. Loaded before every
// consumer (see the foot partial).

// SPRITE_BASE — root path of the vendored sprite directory.
var ICON_SPRITE_BASE = "/svg/vendor/heroicons-24-";

// icon(name, opts) — return the <svg> markup string for a Heroicon.
// name is the bare symbol name without variant prefix (e.g.
// "paper-airplane"); opts may set variant ("outline" default,
// "solid") and size ("sm" / "lg"; unset keeps the .icon default).
function icon(name, opts) {
  var options = opts || {};
  var variant = options.variant === "solid" ? "solid" : "outline";
  var classes = "icon icon-" + variant;
  if (options.size === "sm" || options.size === "lg") {
    classes += " icon-" + options.size;
  }
  var href = ICON_SPRITE_BASE + variant + ".svg#" + variant + "-" + name;
  return '<svg class="' + classes + '" aria-hidden="true">'
    + '<use href="' + href + '"></use></svg>';
}
