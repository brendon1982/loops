"use strict";

// The workspaces add/edit form's client-side validation rules
// (workspaces-form.js owns the form; this module owns the rules so
// the form module stays a form). Mirrors the server's rules: a name
// and both directories are required, the directories must be
// absolute paths, the port must be an integer, and the launch
// command must not contain double quotes.
//
// Every rule carries the FORM_FIELDS key of the field it polices, so
// a failure maps to the field to mark, scroll to and focus. Quick add
// validates only name + workspace folder: the full-control fields
// are hidden and the server derives them, so their rules must never
// block the create. Message texts are user-facing and must not drift.

// One directory is absolute when it starts with "/" or a drive letter
// ("C:\...").
function isAbsoluteWorkspacePath(value) {
  return /^\//.test(value) || /^[A-Za-z]:/.test(value);
}

// The rules in check order. Each entry is [field key, check(values)]:
// check returns the problem message or "" when the value is fine.
// `values` carries the trimmed field values plus the quick-add flag.
const WORKSPACE_FORM_RULES = [
  ["name", (v) => v.name ? "" : "Name must not be empty."],
  ["workspaceDirectory", (v) => v.workspaceDirectory
    ? "" : "Workspace directory must not be empty."],
  ["workspaceDirectory", (v) => isAbsoluteWorkspacePath(v.workspaceDirectory)
    ? "" : "Workspace directory must be an absolute path."],
  ["dataDir", (v) => v.quick ? ""
    : (v.dataDir ? "" : "Data directory must not be empty.")],
  ["dataDir", (v) => (v.quick || isAbsoluteWorkspacePath(v.dataDir))
    ? "" : "Data directory must be an absolute path."],
  // The hidden-field rules (dist dir, launch command, port) only run
  // outside quick add: in quick mode the fields are hidden, their
  // values are the server's to derive, and they must never block.
  ["distDir", (v) => (!v.quick
    && v.distDir && !isAbsoluteWorkspacePath(v.distDir))
    ? "Dist directory must be an absolute path." : ""],
  ["launchCommand", (v) => (!v.quick && v.launchCommand.includes('"'))
    ? "Launch command must not contain double-quote characters." : ""],
  ["port", (v) => (!v.quick && !Number.isInteger(Number(v.port)))
    ? "Port must be an integer." : ""],
];

// The first failing rule as { key, message } — key is the FORM_FIELDS
// key of the offending field — or null when the values are valid.
// Quick add only exercises the name + workspaceDirectory rules: the
// hidden full-control fields' values never block the create.
function findWorkspaceFormProblem(values) {
  for (const [key, check] of WORKSPACE_FORM_RULES) {
    const message = check(values);
    if (message) return { key: key, message: message };
  }
  return null;
}
