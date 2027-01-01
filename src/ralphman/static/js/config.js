"use strict";

// config.js — the client's single app-config seam.
//
// The server injects the client-facing config at page assembly
// (index_render._client_config): an inline <script> right after this
// file's script tag calls setAppConfig() with a plain dict, before any
// module that reads the config runs. View code
// reads config ONLY through the typed accessors below — no module
// touches the injected global or the raw dict. After a successful
// settings save, settings.js refetches GET /api/settings and runs the
// SAME seam (appConfigFromSettings -> setAppConfig) so the change
// applies live in the saving tab.
//
// Best-effort by contract: the setter tolerates being called before
// injection (or with a malformed payload) — every accessor falls back
// to the built-in default, so a missing config never breaks rendering.

// The client-facing config, held as a plain dict. Empty until the
// injected script (or a post-save apply) calls setAppConfig.
let appConfig = {};

// Install the server-injected app config. The dict replaces the
// previous one wholesale; anything that is not a plain object is
// ignored (the injected payload is server-built JSON, so a bad call
// means a bug — leave the current config untouched rather than
// half-apply it).
function setAppConfig(config) {
  if (!config || typeof config !== "object") return;
  appConfig = config;
}

// Extract the client-facing config keys from a full settings payload
// (GET /api/settings -> {settings, ...}). The mirror of the server's
// _client_config(): adding the next client-facing key means one line
// here and one line there. Non-string values fall back to "" (the
// browser-locale / unset default).
function appConfigFromSettings(settings) {
  const source = (settings && typeof settings === "object") ? settings : {};
  return {
    dateFormat: typeof source.dateFormat === "string"
      ? source.dateFormat : "",
  };
}

// The configured date/time display format. "" (the default, also what
// an unset config yields) means browser-locale rendering; see
// formatDate in format.js for the consumers.
function getDateFormat() {
  return typeof appConfig.dateFormat === "string"
    ? appConfig.dateFormat : "";
}