"use strict";

// The shared in-flight status vocabulary: exactly two modes on both
// client surfaces — the chat's turn placeholder (chat-thinking.js)
// and the goal dialog's running indicator (board-stream.js). The
// engine's payload field is `mode` on both event families
// (turn_status / goal_phase); an unknown or missing value always
// falls back to the default mode. One definition keeps the two
// surfaces' labels identical by construction.
//
// Plain browser script (no modules): loaded before its consumers
// (chat-thinking.js, board-stream.js) in foot.html / tests/load.js,
// so its top-level declarations are visible to them in the shared
// scope. Loaded after dom.js (same convention as icons.js).

const STATUS_MODES = new Set(["thinking", "executing"]);
const STATUS_MODE_TEXT = {
  thinking: "Thinking...",
  executing: "Executing tool...",
};
// The mode every surface starts at (and falls back to): "thinking"
// is the default until an engine phase event says otherwise.
const STATUS_MODE_DEFAULT = "thinking";

// Normalize a payload mode to a known mode: an unknown or missing
// value is the default, never a blank label.
function statusModeLabel(mode) {
  if (!STATUS_MODES.has(mode)) mode = STATUS_MODE_DEFAULT;
  return STATUS_MODE_TEXT[mode];
}