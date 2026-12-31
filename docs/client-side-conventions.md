# Client-side conventions

How client-side code — the browser JavaScript in `src/ralphman/static/js/`,
the stylesheets in `src/ralphman/static/css/`, and the JS test suite in
`src/ralphman/tests/` — is organized, sized, split, and enforced. This is the
durable view; the rule statements live in AGENTS.md ("File size limit")
and this doc cross-references rather than restates them.

## 1. Asset layout and loading

There is **no module system and no build step**. The app is assembled
from plain classic scripts and stylesheets, loaded in a fixed order.

### JS source: ordered `<script>` tags, shared scope

Every file in `static/js/` is a classic browser script: top-level
`function`/`const` declarations land in one shared script scope and are
visible to every later-loaded file (the contract is stated in
`static/js/chat-helpers.js`). Each view file ends with a
`registerView(...)` call handing its factory to `static/js/registry.js`;
`main.js` then iterates the registrations — adding a view does not touch
`main.js`.

Two script orders exist, in the foot partials:

- **Workspace server** — `static/partials/foot.html`: vendor libraries
  first (`js/vendor/marked.umd.js`, `purify.min.js`), then the shared
  helpers (`markdown, api, dom, icons, config, format, registry, window-list,
  events, confirm, tool-bubble, log-renderer, nav`, `stylized-field`
  before its consumers), then the chat group
  (`chat-helpers` … `chat-actions`, `chat-subagents` + its split
  modules, `chat` last), the board group
  (`board-helpers` … `board-action-wiring`, `board-cards, board-system,
  board-stream, board-archive-list, board-archive`, `board`
  last), and finally the remaining views (`runs, events-view,
  health-view, settings-validation, settings-skills, settings,
  instance-indicator, main`).
- **Control plane** — `static/partials/control_foot.html`: the shared
  rendering helpers only, then `stylized-field, workspaces-form,
  workspaces, control_main`. Board/chat/health modules are never
  loaded here — the control plane does not serve their endpoints.

Both pages are assembled by `src/ralphman/server_support/index_render.py` from `<!--
partial: NAME -->` markers in the skeletons `static/index.html` /
`static/control_plane.html`; the skeletons never mention scripts, so
**adding or reordering a JS file means editing the relevant foot
partial**.

**Order rules** (they are load-bearing, not cosmetic):

- A file goes immediately before its consumer; helpers before the view
  that calls them.
- The file that ends with `registerView` stays last in its group.
- A plain script that reorders would see `undefined` at load time or at
  call time, because there is no import/hoisting across files.

### CSS: ordered `<link>` tags, cascade order matters

- **Workspace server** — `static/partials/head.html`: `base,
  components, stylized-field, layout, lists, chat, chat-message-body,
  chat-attachments, chat-queue, chat-subagents, board-cards, board,
  board-dialogs, board-events, forms, status, runs`.
- **Control plane** — `static/partials/control_head.html`: `base,
  components, stylized-field, layout, lists, forms, status,
  workspace`.

`components.css` is the shared pattern layer: the `.input-field`,
`.inset-card`, `.rail`/`.rail-pill`, `.popover`, `.tab-row`/`.tab`,
`.card-row`, `.focus-outline`, `.status-line`, and `.severity-left-*`
classes plus whatever tokens the views consume. It loads right after
`base.css` (it may consume the `:root` palette tokens; it must land
before the view sheets that build on it). `docs/css-components.md` is
the reference for what each token and class owns, the
when-to-use-which guide, and the deliberate scoped exceptions — a new
surface composes those classes instead of restating their patterns.

`stylized-field.css` (the `<stylized-field>` custom element's sheet,
loaded right after `components.css`) owns the element's shadow DOM
internals via `::part()` selectors, the modified marker (host
`modified` class + warn outline + hint suffix), and the error state
(host `invalid` class + danger outline, rules ordered after the marker
rules so invalid wins); see `docs/css-components.md`. Form fields that
want the marker are `<stylized-field>` elements — no form sheet carries
its own `.modified` rule.

Later links win ties at equal specificity. `tests/css.test.js` reads
the assembled page's stylesheet list, so a change to link order is
caught there; it also guards that `static/css/*.css` files other than
`base.css` hold no hardcoded hex literals (the palette belongs to
`base.css`'s `:root` tokens).

### JS tests: per-file child processes over a vm-loaded module set

- **Discovery**: `src/ralphman/tests/run-all.js` globs top-level
  `*.test.js` in `src/ralphman/tests/` (non-recursive, sorted) and runs each
  as its own `node` child process; it prints a `JS_TOTALS` line that the
  parent runner (`run_tests_parallel.py`) parses into the suite verdict.
  Machines without node skip the suite.
- **Client code under test**: `src/ralphman/tests/load.js`
  (`loadClientModules`) executes the plain scripts **in a vm context in
  the same order as `foot.html`**, via an explicit `MODULES` array. New
  client files must be added there (and to the `CANDIDATES` export list
  if a test needs the symbol); control-plane tests pass an explicit file
  list mirroring `control_foot.html`.
- **Infrastructure**: `harness.js` (describe/it/expect DSL, fake DOM,
  fake fetch) is the stable entry point every test file requires; its
  implementation lives in `harness-core.js`, `harness-doc.js`,
  `harness-dom.js`, `harness-events.js`, `harness-network.js`.
  `dom-shim.js` gives the vendored DOMPurify build a minimal `window`;
  its implementation lives in the `dom-shim-*.js` siblings. Neither
  `harness.js` nor `dom-shim.js` holds tests — they are required
  libraries, split under the pure-refactor discipline.
- **Shared fixtures**: files without the `.test` suffix (`board-fixtures.js`,
  `log-fixtures.js`, `<area>-test-helpers.js`) are pure fixture/helper
  code. Naming them `*.test.js` would make `run-all.js` spawn them as
  test files, so a helpers file named `*.test.js` must contain at least
  one real `it()` block.

## 2. The 500-line limit and cohesive splits

The limit and the allowed moves are in AGENTS.md ("File size limit");
the short version is that no client-side file may exceed 500 lines and a
fix must be a real cohesive split, not a squeeze.

**A cohesive module** is one that owns a single area of an existing
file's responsibility, named `<area>-<concern>.js` /
`<area>-<concern>.css`, and exports through the shared scope:

- JS: one factory (`createGoalEventsModule(deps)`-style) or a set of
  pure functions with closure dependencies as explicit parameters (the
  `chat-helpers.js` contract). A split file lands before its consumer in
  the foot partial *and* in `load.js`'s `MODULES`; the original file
  keeps state, wiring, and `registerView`.
- CSS: the split preserves the relative order of the original rule
  blocks — either the parts stay adjacent in the link list or they
  share no conflicting selectors.

**The per-area pattern** — the dominant shape across both source and
tests — cuts one view into modules matching its own internal areas
(tab, panel, section banners): `chat.js` → `chat-list / chat-stream /
chat-window / chat-messages / chat-attachments / chat-queue /
chat-actions`; `board-goal-dialog.js` → `board-goal-events /
board-goal-detail / board-goal-edit`; `workspaces.js` →
`workspaces-form`. A view's own banner comments and describe blocks are
the seam guide.

**The shared-helpers precedent**: every split family shares its
fixtures through a helper module rather than duplicating setup —
Python (`test_chat_engine.py` + `chat_engine_helpers.py`), JS source
(`chat-helpers.js`, `board-helpers.js`), JS tests
(`<area>-test-helpers.js`, `board-fixtures.js`). When a split needs the
same fake DOM/fetch/stream in three modules, it goes in the helper.

**The mechanical-move rule**: splitting moves code without changing
behavior or the public API. Renaming a symbol, reordering a cascade, or
"improving" a function during a split is out of scope; a test that
fails after a split means the split changed behavior — fix the split,
not the test.

## 3. Test-split protocol

Every `.test.js` split follows the same two-gate protocol, because the
failure mode it guards against is silent: a moved test that loses an
assertion still passes, and the lost coverage is hidden inside a
green suite.

1. **Exact-body survival.** Before a test is removed from the original
   file, its full body — every assertion included — is verified present
   in the new module (literal search of the body text, e.g.
   `grep -F` on a distinctive slice). Only then may it be deleted from
   the old file. This makes deletion-by-accident impossible.
2. **Unchanged total test count as backstop.** `run-all.js` reports
   per-file pass counts; for each split family, the sum of `it(` blocks
   across the new modules must equal the original file's count
   (`grep -c "it(" <file>` before and after). This catches a dropped or
   duplicated test that the literal search would miss.

Neither gate alone is sufficient: (1) proves the scenario moved verbatim,
(2) proves nothing was silently lost or added. A split goal reports both
numbers. The protocol does not license deletion — AGENTS.md "Test
discipline" (no test removed/skipped/weakened without a named surviving
test) still applies.

## 4. Enforcement

The rule is enforced by `tests/guardrails/test_file_size_guardrail.py`, run as a
gate inside the test runner before any test module.

- **Scope**: every Python file repo-wide, plus every `*.js` and `*.css`
  file under the client-side roots (`src/ralphman/static/js`,
  `src/ralphman/static/css`, `src/ralphman/tests`). Excluded directories
  (`node_modules`, `vendor`, `dist`, ...) are skipped by path part, so
  `static/js/vendor/` is covered; `dist/` is excluded because build
  output copies sources the guardrail does not own.
- **Allowlist-only-shrinks**: both allowlists (Python and JS/CSS) are
  frozen empty. New entries are rejected by the test itself; a file you
  are touching that is over the limit gets split, not listed.
- **Explicit extension list**: the guardrail scans `*.py`, `*.js`,
  `*.css` — deliberately not "everything", so future asset types are
  added as a decision, not by accident.
- **Rule-fixture principle** (repo-wide): every mechanically-enforced
  convention lives as a check that is itself tested with fixtures (a
  bad case that must fail, a good case that must pass — see
  `.semgrep/tests/`). A guardrail that cannot fail is not enforcement;
  a rule whose fixture stops matching fails the suite loudly rather
  than silently passing everything.

## 5. Pointers

- AGENTS.md, "File size limit" — the rule statement, allowed moves,
  and the split-vs-squeeze judgment calls.
- `docs/client-side-file-split-plan.md` — the history of this feature's
  splits: which files were split, into what, and why. It is a
  point-in-time planning artifact; its per-file line counts and
  targets are ephemeral. This doc describes the current state; the
  plan describes how it came to be.
- `docs/icons.md` — client-side rendering convention (icon markup).