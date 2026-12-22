"use strict";

// The client-side validation rules for the settings form, mirroring the
// server's validation. Extracted from settings.js so the view shell keeps
// the element map, rendering and wiring. Pure rules, no DOM: validate()
// takes the collected form data and returns the first problem message,
// or "" when the data is valid. The rule text is pinned against the
// server rules by tests/test_settings_parity.py — keep it byte-identical.
//
// Plain browser script (no modules): loaded before settings.js in
// foot.html / tests/load.js, so its top-level declaration is visible to
// settings.js in the shared scope.

// The ``compactMode`` choices the client accepts. Membership check only
// (the value decides no per-type rule). Adding a compaction mode means
// one entry here plus an ``<option>`` in view-settings.html; the
// canonical list of steps lives at ``COMPACT_MODE_CHOICES`` in
// ralphman/settings/validation.py.
const COMPACT_MODES = ["strip", "placeholder", "truncate"];

// Client-side validation mirroring the server rules.
function validateSettings(data) {
  if (["openai-compatible", "anthropic", "openai-responses"].indexOf(data.provider) === -1) {
    return "API provider must be one of: openai-compatible, anthropic, openai-responses.";
  }
  if (!data.baseUrl) return "Base URL must not be empty.";
  if (!/^https?:\/\/.+/.test(data.baseUrl)) {
    return "Base URL must be an http(s) URL.";
  }
  if (!Number.isInteger(data.maxIterations) || data.maxIterations < 1) {
    return "Max iterations must be at least 1.";
  }
  if (!Number.isInteger(data.maxSteps) || data.maxSteps < 1) {
    return "Max steps must be at least 1.";
  }
  if (!Number.isInteger(data.progressSteps) || data.progressSteps < 1) {
    return "Progress steps must be at least 1.";
  }
  if (!Number.isInteger(data.progressPromptLimit) || data.progressPromptLimit < 1000) {
    return "Progress prompt limit must be at least 1000.";
  }
  if (!Array.isArray(data.promptFiles)) {
    return "Prompt files must be a list of workspace-relative paths.";
  }
  for (const entry of data.promptFiles) {
    if (typeof entry !== "string" || !entry.trim()) {
      return "Prompt files must be non-empty strings.";
    }
    if (entry.startsWith("/") || entry.startsWith("\\") || /^[A-Za-z]:/.test(entry)
        || entry.split(/[\\/]/).includes("..")) {
      return "Prompt files must be workspace-relative paths without '..' components.";
    }
  }
  if (!Number.isInteger(data.promptFileLimit) || data.promptFileLimit < 1000) {
    return "Prompt file limit must be at least 1000.";
  }
  if (!Number.isFinite(data.commandTimeout) || data.commandTimeout <= 0) {
    return "Command timeout must be positive.";
  }
  if (!Number.isInteger(data.maxOutput) || data.maxOutput < 500) {
    return "Max output must be at least 500.";
  }
  if (!Number.isInteger(data.maxTokens) || data.maxTokens < 1) {
    return "Max tokens must be at least 1.";
  }
  if (!Number.isInteger(data.contextWindow) || data.contextWindow < 1) {
    return "Context window must be at least 1.";
  }
  if (!Number.isInteger(data.compactAtPercent) || data.compactAtPercent < 1 || data.compactAtPercent > 100) {
    return "Compact at percent must be between 1 and 100.";
  }
  if (!Number.isInteger(data.compactSummaryMaxChars) || data.compactSummaryMaxChars < 1000) {
    return "Compact summary max chars must be at least 1000.";
  }
  if (COMPACT_MODES.indexOf(data.compactMode) === -1) {
    return "Compact mode must be one of: " + COMPACT_MODES.join(", ") + ".";
  }
  if (!Number.isFinite(data.pollInterval) || data.pollInterval <= 0) {
    return "Poll interval must be positive.";
  }
  if (!Number.isFinite(data.killGraceTimeout) || data.killGraceTimeout <= 0) {
    return "Kill grace timeout must be positive.";
  }
  if (!Number.isFinite(data.taskkillTimeout) || data.taskkillTimeout <= 0) {
    return "Taskkill timeout must be positive.";
  }
  if (!Number.isInteger(data.maxWriteSize) || data.maxWriteSize < 1) {
    return "Max write size must be at least 1.";
  }
  if (!Number.isInteger(data.maxEditHunks) || data.maxEditHunks < 1) {
    return "Max edit hunks must be at least 1.";
  }
  if (!Number.isInteger(data.readImageMaxSizeMB)
      || data.readImageMaxSizeMB < 1) {
    return "Max read image size must be at least 1 MB.";
  }
  if (!Number.isInteger(data.boardQueryLimit) || data.boardQueryLimit < 1) {
    return "Board query limit must be at least 1.";
  }
  if (!Number.isInteger(data.boardSearchLimit) || data.boardSearchLimit < 1) {
    return "Board search limit must be at least 1.";
  }
  if (!Array.isArray(data.searchSkipDirs)) {
    return "Search skip dirs must be a list of directory names.";
  }
  for (const dir of data.searchSkipDirs) {
    if (typeof dir !== "string" || !dir.trim()) {
      return "Search skip dirs must be non-empty strings.";
    }
  }
  if (!Number.isInteger(data.searchContextLines) || data.searchContextLines < 0) {
    return "Search context lines must be at least 0.";
  }
  if (!Number.isInteger(data.searchMaxMatches) || data.searchMaxMatches < 1) {
    return "Search max matches must be at least 1.";
  }
  if (!Number.isInteger(data.searchLineMaxChars) || data.searchLineMaxChars < 50) {
    return "Search line max chars must be at least 50.";
  }
  if (!Number.isInteger(data.codeToolsMaxFileSize) || data.codeToolsMaxFileSize < 1) {
    return "Code tools max file size must be at least 1.";
  }
  if (!Number.isInteger(data.codeOutlineMaxEntries) || data.codeOutlineMaxEntries < 1) {
    return "Code outline max entries must be at least 1.";
  }
  if (!Number.isInteger(data.codeSearchDefMaxResults) || data.codeSearchDefMaxResults < 1) {
    return "Code find-def max results must be at least 1.";
  }
  if (!Number.isInteger(data.codeSearchDefMaxBytes) || data.codeSearchDefMaxBytes < 500) {
    return "Code find-def max bytes must be at least 500.";
  }
  if (!Number.isInteger(data.codeSearchNodeMaxResults) || data.codeSearchNodeMaxResults < 1) {
    return "Code find-node max results must be at least 1.";
  }
  if (!Number.isInteger(data.codeEditNodeMaxReplacements) || data.codeEditNodeMaxReplacements < 1) {
    return "Code edit-node max replacements must be at least 1.";
  }
  if (!Number.isFinite(data.interval) || data.interval < 0) {
    return "Interval must be at least 0.";
  }
  if (!Number.isInteger(data.chatDuplicateStopAt) || data.chatDuplicateStopAt < 1) {
    return "Chat duplicate stop threshold must be at least 1.";
  }
  if (!Number.isInteger(data.chatImageMaxSizeMB) || data.chatImageMaxSizeMB < 1) {
    return "Chat image max size must be at least 1 MB.";
  }
  if (!data.loopPrompt) {
    return "Loop prompt must not be empty.";
  }
  if (data.loopPrompt.length > 65536) {
    return "Loop prompt must be at most 65536 characters.";
  }
  return "";
}
