"use strict";

// The toolPolicy settings-block surface for the settings view: flat
// <stylized-field> elements in the "Tool policy" section mapped to the
// nested ``toolPolicy`` settings path (the minimal
// flat-fields-mapping pattern — deliberately no generic nested-form
// renderer). The read-side contract mirrors the server's chain
// (tools/core/tool_policy.py::build_result_ceiling): the block wins
// per key, the flat keys (``boardToolMaxChars`` / ``maxOutput`` /
// ``compactSummaryMaxChars``) are the fallbacks while the block is
// absent, so every field here may hold ``null`` = "no override, the
// flat key applies". The validation rules mirror
// ralphman/settings/validation.py (`_clean_tool_policy` and the
// ``_clean_ceiling*`` helpers) verbatim.
//
// Plain browser script (no modules): loaded after
// settings-validation.js and before settings.js in foot.html /
// tests/load.js, so its top-level declarations are visible to
// settings.js in the shared scope.

// The settings view's el keys for the toolPolicy fields, in block
// order, each mapped to the camelCase field name this module's
// helpers speak. settings.js reads/writes the fields through this
// table; the baseline sweep and collect side stay in lockstep with
// it.
const TOOL_POLICY_FIELDS = [
  ["settingToolPolicyCeilingChars", "resultCeilingChars"],
  ["settingToolPolicyCeilingRunCommand", "runCommandChars"],
  ["settingToolPolicyCeilingCompact", "compactChars"],
  ["settingToolPolicyProgressReadChars", "progressReadChars"],
];

// An empty field means "no override" (``null``): the number control
// normalizes an empty value to 0 for its marker arithmetic, so the
// raw control value ("" when blank) decides the mapping, never the
// normalized one.
function toolPolicyFieldNumber(rawValue) {
  const text = String(rawValue === null || rawValue === undefined
    ? "" : rawValue).trim();
  if (text === "") return null;
  return Number(text);
}

// The toolPolicy fields' current values from the el map, in the
// camelCase shape the helpers in this module speak.
function readToolPolicyFields(el) {
  const fields = {};
  for (const [elKey, fieldKey] of TOOL_POLICY_FIELDS) {
    fields[fieldKey] = el[elKey]
      ? toolPolicyFieldNumber(el[elKey].value) : null;
  }
  return fields;
}

// Writes a readToolPolicy()/readToolPolicyFields() shape back into
// the flat fields (render side): null renders as an empty field.
function writeToolPolicyFields(el, fields) {
  for (const [elKey, fieldKey] of TOOL_POLICY_FIELDS) {
    if (!el[elKey]) continue;
    const value = fields[fieldKey];
    el[elKey].value = value === null ? "" : String(value);
  }
}

// Reads the toolPolicy block out of a settings mapping into the flat
// field values. A missing or malformed block yields all-null fields
// (every knob falls back to its flat key), matching the server's
// read-side tolerance.
function readToolPolicy(settings) {
  const block = (settings && typeof settings.toolPolicy === "object"
    && settings.toolPolicy !== null)
    ? settings.toolPolicy : {};
  const ceiling = (typeof block.resultCeiling === "object"
    && block.resultCeiling !== null)
    ? block.resultCeiling : {};
  const tools = (typeof ceiling.tools === "object" && ceiling.tools !== null)
    ? ceiling.tools : {};
  const progressRead = (typeof block.progressRead === "object"
    && block.progressRead !== null)
    ? block.progressRead : {};
  return {
    resultCeilingChars: typeof ceiling.chars === "number"
      ? ceiling.chars : null,
    runCommandChars: typeof tools.run_command === "number"
      ? tools.run_command : null,
    compactChars: typeof tools.compact === "number"
      ? tools.compact : null,
    progressReadChars: typeof progressRead.chars === "number"
      ? progressRead.chars : null,
  };
}

// Builds the ``toolPolicy`` settings object from the flat field
// values (collect side). Every field is always sent (the block is
// the settings' own shape): an empty field is an explicit ``null``
// override, which the server's chain reads as "no override, the flat
// key applies".
function collectToolPolicy(fields) {
  return {
    resultCeiling: {
      chars: fields.resultCeilingChars,
      tools: {
        run_command: fields.runCommandChars,
        compact: fields.compactChars,
      },
    },
    progressRead: { chars: fields.progressReadChars },
  };
}

// The first failing policy rule as { key, message }, or null when the
// toolPolicy fields are valid. ``key`` is the camelCase settings key
// ("" = no single field); the checks mirror the server rules verbatim
// (the per-tool map's entry wording is the same for every entry, so
// one message names the block's map, as the server's does).
const TOOL_POLICY_RULES = [
  ["toolPolicy", (f) =>
    (f.resultCeilingChars !== null
      && (!Number.isInteger(f.resultCeilingChars) || f.resultCeilingChars < 1000))
      ? "toolPolicy.resultCeiling.chars must be at least 1000." : ""],
  ["toolPolicy", (f) => {
    const entries = [["run_command", f.runCommandChars],
                     ["compact", f.compactChars]];
    for (const [, value] of entries) {
      if (value === null) continue;
      if (!Number.isInteger(value) || value < 1000) {
        return "toolPolicy.resultCeiling.tools entries must be at least 1000.";
      }
    }
    return "";
  }],
  ["toolPolicy", (f) =>
    (f.progressReadChars !== null
      && (!Number.isInteger(f.progressReadChars) || f.progressReadChars < 1000))
      ? "toolPolicy.progressRead.chars must be at least 1000." : ""],
];

function findToolPolicyProblem(fields) {
  for (const [key, check] of TOOL_POLICY_RULES) {
    const message = check(fields);
    if (message) return { key: key, message: message };
  }
  return null;
}
