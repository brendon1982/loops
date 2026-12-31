"use strict";

// Suite registry, the expect DSL, and the test runner, extracted from the
// harness monolith so the fake-DOM and fake-fetch halves can live in their
// own modules. harness.js re-exports everything; consumers keep requiring it.

const assert = require("assert");
const util = require("util");

// A browser never dies on an uncaught error: it reports it (console /
// window.onerror) and keeps running. Node's default is the opposite —
// an unhandled promise rejection kills the process — which would take
// the whole test run down with it when an app bug throws inside an
// async handler the test never awaits (e.g. a click listener that
// fires loadStepTranscript without awaiting it). Mirroring the browser
// here keeps the run alive: the affected test fails on its own
// assertion instead of the process dying mid-suite.
process.on("unhandledRejection", (reason) => {
  console.error("unhandled rejection", reason);
});

// ---------------------------------------------------------------- registry

const suites = [];
let currentSuite = null;

function describe(name, fn) {
  const suite = { name, tests: [], before: [], beforeEach: [], afterEach: [], after: [] };
  suites.push(suite);
  const previous = currentSuite;
  currentSuite = suite;
  fn();
  currentSuite = previous;
}

function it(name, fn) {
  if (!currentSuite) throw new Error("it() must be called inside describe()");
  currentSuite.tests.push({ name, fn });
}

function before(fn) { currentSuite.before.push(fn); }
function beforeEach(fn) { currentSuite.beforeEach.push(fn); }
function afterEach(fn) { currentSuite.afterEach.push(fn); }
function after(fn) { currentSuite.after.push(fn); }

// ----------------------------------------------------------------- expect

// Formats a value for assertion failure messages. FakeElement nodes must
// NEVER be passed to util.inspect/String() directly: every node
// back-references its _ownerDocument (which holds body, byId, and every
// element), so a full inspection recursively formats the entire document
// tree with circular refs expanded — measured at 100-150MB per string in
// the runs.test.js stall investigation (investigations/jsdiag/). Depth is
// capped and the output truncated so any failure stays a readable message.
function formatForMessage(value) {
  if (value && typeof value === "object") {
    const tag = value.tagName ? "<" + value.tagName.toLowerCase() + ">" : null;
    const text = tag ? (value._text || "") : null;
    return util.inspect(value, {
      depth: 1,
      maxStringLength: 200,
      maxArrayLength: 10,
      getters: false,
      customInspect: false,
    } + (tag ? ` [tag=${tag} text=${JSON.stringify(text.slice(0, 80))}]` : ""));
  }
  return String(value);
}

function expect(actual) {
  const api = {
    toBe(expected) {
      // Custom message instead of assert.strictEqual's default: the
      // default inspects both values, which on DOM nodes means the
      // catastrophic full-tree formatting described in formatForMessage.
      if (actual !== expected) {
        assert.fail("expected " + formatForMessage(actual) +
          " to be " + formatForMessage(expected));
      }
    },
    toEqual(expected) {
      assert.deepStrictEqual(actual, expected);
    },
    toBeTruthy() {
      assert.ok(actual, "expected value to be truthy, got " + formatForMessage(actual));
    },
    toBeFalsy() {
      assert.ok(!actual, "expected value to be falsy, got " + formatForMessage(actual));
    },
    toBeUndefined() {
      assert.strictEqual(actual, undefined,
        "expected value to be undefined, got " + formatForMessage(actual));
    },
    toBeNull() {
      assert.strictEqual(actual, null,
        "expected value to be null, got " + formatForMessage(actual));
    },
    toContain(item) {
      if (typeof actual === "string") {
        assert.ok(actual.includes(item),
          "expected " + JSON.stringify(actual) + " to contain " + JSON.stringify(item));
      } else {
        assert.ok(actual.includes(item),
          "expected array to contain " + JSON.stringify(item));
      }
    },
    toHaveLength(n) {
      assert.strictEqual(actual.length, n,
        "expected length " + n + ", got " + actual.length);
    },
    toMatch(regex) {
      assert.ok(regex.test(String(actual)),
        "expected " + JSON.stringify(String(actual)) + " to match " + regex);
    },
    toThrow(matcher) {
      assert.strictEqual(typeof actual, "function", "toThrow expects a function");
      let threw = false;
      let error = null;
      try { actual(); } catch (err) { threw = true; error = err; }
      assert.ok(threw, "expected function to throw");
      if (matcher instanceof RegExp) {
        assert.ok(matcher.test(error.message),
          "expected error message " + JSON.stringify(error.message) +
          " to match " + matcher);
      }
      if (typeof matcher === "string") {
        assert.ok(error.message.includes(matcher),
          "expected error message to contain " + JSON.stringify(matcher));
      }
    },
    async toRejectWith(matcher) {
      let threw = false;
      let error = null;
      try { await actual; } catch (err) { threw = true; error = err; }
      assert.ok(threw, "expected promise to reject");
      if (matcher instanceof RegExp) {
        assert.ok(matcher.test(error.message),
          "expected rejection " + JSON.stringify(error.message) + " to match " + matcher);
      }
      if (typeof matcher === "string") {
        assert.ok(error.message.includes(matcher),
          "expected rejection to contain " + JSON.stringify(matcher));
      }
    },
  };
  // `not` inverts the positive matchers (toThrow/toRejectWith stay as-is).
  api.not = {};
  for (const key of ["toBe", "toEqual", "toBeTruthy", "toBeFalsy",
                     "toBeUndefined", "toBeNull", "toContain", "toHaveLength",
                     "toMatch"]) {
    api.not[key] = function (expected) {
      try {
        api[key](expected);
      } catch (_) {
        return; // the positive assertion failed, so the negation holds
      }
      assert.fail("expected NOT to pass: " + key + "(" +
        (typeof expected === "string" ? JSON.stringify(expected) : formatForMessage(expected)) + ")");
    };
  }
  return api;
}

// ---------------------------------------------------------------- runner

// Per-test timeout. A test that never settles (e.g. awaiting a promise
// that never resolves) would otherwise wedge the whole run silently:
// no further output, no exit, and the process looks "hung" to anyone
// wrapping it in `timeout`. With this, the wedged test is reported as
// a failure and the run continues.
const TEST_TIMEOUT_MS = Number(process.env.HARNESS_TEST_TIMEOUT_MS) || 30000;

// Runs `fn` with a timeout. Resolves true if fn settled in time,
// false if it timed out. The losing promise is left dangling on
// purpose: a test that eventually settles after its timeout has been
// reported must not corrupt the run's output.
function withTimeout(fn, ms, label) {
  let timer;
  const timeout = new Promise((resolve) => {
    timer = setTimeout(() => resolve(false), ms);
    // NOTE: deliberately NOT unref'd. An unref'd timer does not keep
    // the event loop alive, so if the test's own promise never settles
    // and nothing else holds the loop, Node exits silently (beforeExit)
    // before the timeout ever fires — the run ends with no summary and
    // exit code 0, which is worse than a hang. A ref'd timer fires,
    // the race resolves, and run() force-exits with a proper failure.
  });
  return Promise.race([Promise.resolve().then(fn).then(() => true), timeout])
    .then((settled) => {
      clearTimeout(timer);
      if (!settled) {
        console.log("      (timed out after " + ms + "ms: " + label + ")");
      }
      return settled;
    });
}

async function run() {
  let passed = 0;
  let failed = 0;
  for (const suite of suites) {
    console.log("\n" + suite.name);
    for (const hook of suite.before) await hook();
    for (const test of suite.tests) {
      try {
        for (const hook of suite.beforeEach) await hook();
        const settled = await withTimeout(test.fn, TEST_TIMEOUT_MS, test.name);
        if (!settled) throw new Error("test timed out after " + TEST_TIMEOUT_MS + "ms");
        for (const hook of suite.afterEach) await hook();
        passed++;
        console.log("  \u2713 " + test.name);
      } catch (err) {
        failed++;
        console.log("  \u2717 " + test.name);
        console.log("      " + (err && err.message ? err.message : err));
        try { for (const hook of suite.afterEach) await hook(); } catch (_) { /* ignore */ }
      }
    }
    for (const hook of suite.after) await hook();
  }
  console.log("\n" + passed + " passed, " + failed + " failed");
  // Force-exit so a failing test is never mistaken for a hanging one:
  // a test that left a ref'd timer/handle pending would otherwise keep
  // the event loop alive after the results were printed. process.exit()
  // flushes already-written console output synchronously on POSIX and
  // Windows, and the exit code is passed explicitly.
  process.exit(failed > 0 ? 1 : 0);
}

// Let pending microtasks (e.g. async click handlers) settle.
function flush() {
  return new Promise((resolve) => setImmediate(resolve));
}

module.exports = {
  describe, it, before, beforeEach, afterEach, after,
  expect, run, flush,
};
