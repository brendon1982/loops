"use strict";

// The client-side validation rules for the settings form, mirroring the
// server's validation. Extracted from settings.js so the view shell keeps
// the element map, rendering and wiring. Pure rules, no DOM: the rule
// table pairs each rule's settings key with its check, and
// findSettingsProblem() returns the FIRST { key, message } (key is the
// settings key of the offending field, or "" when the check does not map
// to one field); validateSettings() keeps the plain first-message shape.
// The rule text is pinned against the server rules by
// tests/test_settings_parity.py — keep it byte-identical.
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

// The ``dateFormat`` choices the client accepts (mirror of
// ``DATE_FORMAT_CHOICES`` in ralphman/settings/validation.py):
// "" = browser locale (default), "iso" = fixed UTC "YYYY-MM-DD
// HH:MM:SS". Membership check only.
const DATE_FORMATS = ["", "iso"];

// The thinking-level choices the client accepts (mirror of
// ``THINKING_LEVELS`` in ralphman/settings/validation.py): "auto" is
// the default, "none" explicitly disables reasoning, low/medium/high
// request that level. A missing value is treated as the "auto"
// default before the check. Membership check only.
const THINKING_LEVELS = ["auto", "none", "low", "medium", "high"];

// The rule table: [settings key, check] in rule order. The key names the
// field a failure marks ("" = no single field: the status line and toast
// are the only channels); the check returns the problem message or "".
// The checks mirror the server rules verbatim — see the file header.
const SETTINGS_RULES = [
  ["provider", (data) =>
    ["openai-compatible", "anthropic", "openai-responses"].indexOf(data.provider) === -1
      ? "API provider must be one of: openai-compatible, anthropic, openai-responses."
      : ""],
  ["baseUrl", (data) => !data.baseUrl ? "Base URL must not be empty." : ""],
  ["baseUrl", (data) =>
    !/^https?:\/\/.+/.test(data.baseUrl) ? "Base URL must be an http(s) URL." : ""],
  ["loopThinkingLevel", (data) =>
    THINKING_LEVELS.indexOf(data.loopThinkingLevel || "auto") === -1
      ? "Thinking level must be one of: auto, none, low, medium, high." : ""],
  ["chatThinkingLevel", (data) =>
    THINKING_LEVELS.indexOf(data.chatThinkingLevel || "auto") === -1
      ? "Thinking level must be one of: auto, none, low, medium, high." : ""],
  ["subagentThinkingLevel", (data) =>
    THINKING_LEVELS.indexOf(data.subagentThinkingLevel || "auto") === -1
      ? "Thinking level must be one of: auto, none, low, medium, high." : ""],
  ["maxIterations", (data) =>
    !Number.isInteger(data.maxIterations) || data.maxIterations < 1
      ? "Max iterations must be at least 1." : ""],
  ["maxSteps", (data) =>
    !Number.isInteger(data.maxSteps) || data.maxSteps < 1
      ? "Max steps must be at least 1." : ""],
  ["progressSteps", (data) =>
    !Number.isInteger(data.progressSteps) || data.progressSteps < 1
      ? "Progress steps must be at least 1." : ""],
  ["progressPromptLimit", (data) =>
    !Number.isInteger(data.progressPromptLimit) || data.progressPromptLimit < 1000
      ? "Progress prompt limit must be at least 1000." : ""],
  ["promptFiles", (data) => !Array.isArray(data.promptFiles)
    ? "Prompt files must be a list of workspace-relative paths." : ""],
  ["promptFiles", (data) => {
    for (const entry of data.promptFiles) {
      if (typeof entry !== "string" || !entry.trim()) {
        return "Prompt files must be non-empty strings.";
      }
      if (entry.startsWith("/") || entry.startsWith("\\") || /^[A-Za-z]:/.test(entry)
          || entry.split(/[\\/]/).includes("..")) {
        return "Prompt files must be workspace-relative paths without '..' components.";
      }
    }
    return "";
  }],
  ["promptFileLimit", (data) =>
    !Number.isInteger(data.promptFileLimit) || data.promptFileLimit < 1000
      ? "Prompt file limit must be at least 1000." : ""],
  ["commandTimeout", (data) =>
    !Number.isFinite(data.commandTimeout) || data.commandTimeout <= 0
      ? "Command timeout must be positive." : ""],
  ["maxOutput", (data) =>
    !Number.isInteger(data.maxOutput) || data.maxOutput < 500
      ? "Max output must be at least 500." : ""],
  ["maxTokens", (data) =>
    !Number.isInteger(data.maxTokens) || data.maxTokens < 1
      ? "Max tokens must be at least 1." : ""],
  ["contextWindow", (data) =>
    !Number.isInteger(data.contextWindow) || data.contextWindow < 1
      ? "Context window must be at least 1." : ""],
  ["compactSummaryMaxChars", (data) =>
    !Number.isInteger(data.compactSummaryMaxChars) || data.compactSummaryMaxChars < 1000
      ? "Compact summary max chars must be at least 1000." : ""],
  ["compactMode", (data) =>
    COMPACT_MODES.indexOf(data.compactMode) === -1
      ? "Compact mode must be one of: " + COMPACT_MODES.join(", ") + "." : ""],
  ["dateFormat", (data) =>
    DATE_FORMATS.indexOf(data.dateFormat) === -1
      ? "Date format must be one of: browser locale, iso." : ""],
  ["pollInterval", (data) =>
    !Number.isFinite(data.pollInterval) || data.pollInterval <= 0
      ? "Poll interval must be positive." : ""],
  ["killGraceTimeout", (data) =>
    !Number.isFinite(data.killGraceTimeout) || data.killGraceTimeout <= 0
      ? "Kill grace timeout must be positive." : ""],
  ["taskkillTimeout", (data) =>
    !Number.isFinite(data.taskkillTimeout) || data.taskkillTimeout <= 0
      ? "Taskkill timeout must be positive." : ""],
  ["maxWriteSize", (data) =>
    !Number.isInteger(data.maxWriteSize) || data.maxWriteSize < 1
      ? "Max write size must be at least 1." : ""],
  ["maxEditHunks", (data) =>
    !Number.isInteger(data.maxEditHunks) || data.maxEditHunks < 1
      ? "Max edit hunks must be at least 1." : ""],
  ["readImageMaxSizeMB", (data) =>
    !Number.isInteger(data.readImageMaxSizeMB) || data.readImageMaxSizeMB < 1
      ? "Max read image size must be at least 1 MB." : ""],
  ["boardQueryLimit", (data) =>
    !Number.isInteger(data.boardQueryLimit) || data.boardQueryLimit < 1
      ? "Board query limit must be at least 1." : ""],
  ["boardSearchLimit", (data) =>
    !Number.isInteger(data.boardSearchLimit) || data.boardSearchLimit < 1
      ? "Board search limit must be at least 1." : ""],
  ["boardToolMaxChars", (data) =>
    !Number.isInteger(data.boardToolMaxChars) || data.boardToolMaxChars < 1000
      ? "Board tool max chars must be at least 1000." : ""],
  ["searchSkipDirs", (data) => !Array.isArray(data.searchSkipDirs)
    ? "Search skip dirs must be a list of directory names." : ""],
  ["searchSkipDirs", (data) => {
    for (const dir of data.searchSkipDirs) {
      if (typeof dir !== "string" || !dir.trim()) {
        return "Search skip dirs must be non-empty strings.";
      }
    }
    return "";
  }],
  ["searchContextLines", (data) =>
    !Number.isInteger(data.searchContextLines) || data.searchContextLines < 0
      ? "Search context lines must be at least 0." : ""],
  ["searchMaxMatches", (data) =>
    !Number.isInteger(data.searchMaxMatches) || data.searchMaxMatches < 1
      ? "Search max matches must be at least 1." : ""],
  ["searchLineMaxChars", (data) =>
    !Number.isInteger(data.searchLineMaxChars) || data.searchLineMaxChars < 50
      ? "Search line max chars must be at least 50." : ""],
  ["codeToolsMaxFileSize", (data) =>
    !Number.isInteger(data.codeToolsMaxFileSize) || data.codeToolsMaxFileSize < 1
      ? "Code tools max file size must be at least 1." : ""],
  ["codeOutlineMaxEntries", (data) =>
    !Number.isInteger(data.codeOutlineMaxEntries) || data.codeOutlineMaxEntries < 1
      ? "Code outline max entries must be at least 1." : ""],
  ["codeSearchDefMaxResults", (data) =>
    !Number.isInteger(data.codeSearchDefMaxResults) || data.codeSearchDefMaxResults < 1
      ? "Code find-def max results must be at least 1." : ""],
  ["codeSearchDefMaxBytes", (data) =>
    !Number.isInteger(data.codeSearchDefMaxBytes) || data.codeSearchDefMaxBytes < 500
      ? "Code find-def max bytes must be at least 500." : ""],
  ["codeSearchNodeMaxResults", (data) =>
    !Number.isInteger(data.codeSearchNodeMaxResults) || data.codeSearchNodeMaxResults < 1
      ? "Code find-node max results must be at least 1." : ""],
  ["codeEditNodeMaxReplacements", (data) =>
    !Number.isInteger(data.codeEditNodeMaxReplacements)
      || data.codeEditNodeMaxReplacements < 1
      ? "Code edit-node max replacements must be at least 1." : ""],
  ["anthropicThinkingBudgetLow", (data) =>
    !Number.isInteger(data.anthropicThinkingBudgetLow)
      || data.anthropicThinkingBudgetLow < 1
      ? "Anthropic thinking budget low must be at least 1." : ""],
  ["anthropicThinkingBudgetMedium", (data) =>
    !Number.isInteger(data.anthropicThinkingBudgetMedium)
      || data.anthropicThinkingBudgetMedium < 1
      ? "Anthropic thinking budget medium must be at least 1." : ""],
  ["anthropicThinkingBudgetHigh", (data) =>
    !Number.isInteger(data.anthropicThinkingBudgetHigh)
      || data.anthropicThinkingBudgetHigh < 1
      ? "Anthropic thinking budget high must be at least 1." : ""],
  ["interval", (data) =>
    !Number.isFinite(data.interval) || data.interval < 0
      ? "Interval must be at least 0." : ""],
  ["chatImageMaxSizeMB", (data) =>
    !Number.isInteger(data.chatImageMaxSizeMB) || data.chatImageMaxSizeMB < 1
      ? "Chat image max size must be at least 1 MB." : ""],
  ["loopPrompt", (data) => !data.loopPrompt
    ? "Loop prompt must not be empty." : ""],
  ["loopPrompt", (data) =>
    data.loopPrompt.length > 65536
      ? "Loop prompt must be at most 65536 characters." : ""],
];

// The first failing rule as { key, message }, or null when the data is
// valid. key is the settings key of the offending field, or "" when the
// failure does not map to one field.
function findSettingsProblem(data) {
  for (const [key, check] of SETTINGS_RULES) {
    const message = check(data);
    if (message) return { key: key, message: message };
  }
  return null;
}

// Client-side validation mirroring the server rules: the first problem
// message, or "" when the data is valid.
function validateSettings(data) {
  const problem = findSettingsProblem(data);
  return problem ? problem.message : "";
}