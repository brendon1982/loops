"use strict";

// format.js — shared pure formatting helpers.
//
// These helpers were duplicated verbatim across views (board.js,
// board-helpers.js, chat.js, runs.js, tool-bubble.js); this file is
// their single home. Loaded before every consumer (see the foot
// partial and tests/load.js).
//
// Pure functions only: no DOM access, no state, no globals beyond the
// function declarations themselves.

// Format a token count compactly: 1234 -> "1.2k", 128000 -> "128k".
function formatTokens(count) {
  if (count >= 1000) {
    const thousands = count / 1000;
    const text = thousands >= 100 ? String(Math.round(thousands))
      : String(Math.round(thousands * 10) / 10);
    return text + "k";
  }
  return String(count);
}

// "12s" / "1m 5s" / "2h 5m" from a duration in seconds. Shared by
// the goal dialog's iteration rail.
function formatDurationSeconds(seconds) {
  const total = Math.round(seconds);
  if (total < 60) return total + "s";
  const minutes = Math.floor(total / 60);
  const rest = total % 60;
  if (minutes < 60) return minutes + "m " + rest + "s";
  const hours = Math.floor(minutes / 60);
  return hours + "h " + (minutes % 60) + "m";
}

// The date/time display format the server injected at page assembly
// (``window.__dateFormat``; see index_render._render_index and the
// ``dateFormat`` setting). Unset/empty/unrecognized falls back to the
// browser-locale rendering. Read at call time so the format is live;
// the functions below stay pure w.r.t. their arguments.
function dateFormatSetting() {
  const value = typeof window !== "undefined" ? window.__dateFormat : "";
  return typeof value === "string" ? value : "";
}

function formatDate(epochSeconds) {
  if (!epochSeconds) return "";
  const date = new Date(epochSeconds * 1000);
  if (dateFormatSetting() === "iso") {
    // Fixed UTC "YYYY-MM-DD HH:MM:SS" (ISO-style, space-separated).
    const pad = (n) => String(n).padStart(2, "0");
    return date.getUTCFullYear() + "-" + pad(date.getUTCMonth() + 1)
      + "-" + pad(date.getUTCDate()) + " "
      + pad(date.getUTCHours()) + ":" + pad(date.getUTCMinutes())
      + ":" + pad(date.getUTCSeconds());
  }
  return date.toLocaleDateString() + " " + date.toLocaleTimeString();
}

// Collapse whitespace and truncate to `max` characters, marking the
// cut with an ellipsis. Null-safe: null/undefined become "".
function truncate(text, max) {
  text = String(text || "").replace(/\s+/g, " ").trim();
  return text.length > max ? text.slice(0, max - 1) + "\u2026" : text;
}

// Join the non-empty parts with " · " (U+00B7) for a meta line.
function metaLine(...parts) {
  return parts.filter((part) => part !== "" && part != null)
    .join(" \u00b7 ");
}