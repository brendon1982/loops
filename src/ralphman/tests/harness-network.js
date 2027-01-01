"use strict";

// The fake-fetch half of the test harness, extracted from the harness
// monolith. harness.js re-exports everything; consumers keep requiring it.

// ------------------------------------------------------------ fake fetch

function installFetch(routes) {
  // routes: array of { method, url (string or RegExp), status?, body }
  const calls = [];
  const original = globalThis.fetch;
  globalThis.fetch = async function (url, options) {
    const method = (options && options.method) || "GET";
    calls.push({ method, url, options });
    for (const route of routes) {
      if (route.method && route.method !== method) continue;
      const urlMatches = route.url instanceof RegExp
        ? route.url.test(url)
        : url === route.url;
      if (!urlMatches) continue;
      const status = route.status || 200;
      const body = typeof route.body === "function" ? route.body(url) : route.body;
      return {
        ok: status >= 200 && status < 300,
        status,
        json: async () => body,
      };
    }
    return { ok: false, status: 404, json: async () => ({ error: "Not found: " + url }) };
  };
  return {
    calls,
    restore() { globalThis.fetch = original; },
  };
}

module.exports = { installFetch };
