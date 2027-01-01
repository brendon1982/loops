# Client-side file split plan

Execution plan for splitting every over-limit client-side asset
(JS source, CSS, JS tests) under the 500-line rule of
`tests/guardrails/test_file_size_guardrail.py`. This document is the only
deliverable of its goal: **no file is split here**. Every later goal in
this feature executes from these sections without re-exploring.

Line counts below are the verified current counts (2026-12-20).

## 1. How each asset class is loaded

### 1.1 JS source: ordered plain `<script>` tags, shared scope

There is **no module system**. Every file in `static/js/` is a classic
browser script: top-level `function`/`const` declarations land in the
shared script scope and are visible to every later-loaded file (this
contract is stated in `static/js/chat-helpers.js:3-7`). Each view file
ends with a `registerView(...)` call that hands its factory to
`static/js/registry.js` — e.g. `chat.js:633`, `board.js:894`,
`settings.js:579`, `runs.js:493`, `workspaces.js:670`. Nothing in
`main.js` changes when a file splits, as long as registration stays in
the last-loaded file of the view (its header comment says exactly this,
`main.js:7`).

Two script orders exist, in the foot partials:

- **Workspace server** — `static/partials/foot.html:5-35`: vendor
  libraries first (`marked.umd.js`, `purify.min.js`), then
  `markdown, api, dom, icons, format, registry, window-list, events,
  confirm, tool-bubble, log-renderer, nav`, then the chat group
  (`chat-helpers, chat-list, chat-stream, chat-window, chat-messages,
  chat-attachments, chat-queue, chat`), then the board group
  (`board-helpers, board-action-menu, board-goal-dialog,
  board-feature-dialog, board`), then `runs, events-view, health-view,
  settings, instance-indicator, main`.
- **Control plane** — `static/partials/control_foot.html:5-13`:
  `api, dom, icons, format, registry, confirm, nav, workspaces,
  control_main`. The workspace server's page does not load
  `workspaces.js` and vice versa.

Both HTML pages are assembled from `<!-- partial: NAME -->` markers by
`src/ralphman/server_support/index_render.py:14,17` (`_render_index`), so **adding a JS
file means editing the relevant foot partial** — the skeleton
`index.html` / `control_plane.html` themselves never mention scripts.

**Order rule for splits:** a new file goes immediately before its
consumer in the list; helpers go before the view file that calls them;
the file that ends with `registerView` stays last in its group.

### 1.2 CSS: ordered `<link>` tags, cascade order matters

- **Workspace server** — `static/partials/head.html:9-16`:
  `base, layout, lists, chat, board, forms, status, runs`.
- **Control plane** — `static/partials/control_head.html:11-16`:
  `base, layout, lists, forms, status, workspace`.

`board.css` and `chat.css` are linked **only** by the server page;
`workspace.css` only by the control plane. Later links win ties at
equal specificity, so a split must **preserve relative order of the
original rule blocks** when they land in multiple files: either keep
the split parts adjacent in the link list, or ensure the parts share
no conflicting selectors (verify with `tests/css.test.js`, which reads
the assembled page's stylesheet list).

### 1.3 JS tests: per-file child processes, vm-loaded client code

- Discovery: `src/ralphman/tests/run-all.js:12-13` globs **top-level**
  `*.test.js` in `src/ralphman/tests/` (non-recursive, sorted) and runs
  each as a child process via `node`.
- Runner wiring: `run_tests.py:63-64` defines the `js` suite as
  `node src/ralphman/tests/run-all.js`; `run_tests_parallel.py:430-446`
  runs it after the Python modules and parses the `JS_TOTALS` line
  from run-all.js. Node missing → suite skipped.
- Client code under test: `src/ralphman/tests/load.js`
  (`loadClientModules`, `:146`) runs the plain scripts **in a vm
  context in the same order as foot.html**, via an explicit
  `MODULES` array; callers pass their own list to mirror
  `control_foot.html`. New client files must be added to `MODULES`
  (and, if a test needs the symbol exported, to the `CANDIDATES` list
  at `load.js:~160`).
- Per-area test precedent: `test_chat_engine.py` split into per-area
  modules sharing `chat_engine_helpers.py`; the same shape applies to
  `chat.test.js` with `chat-helpers.test.js` / fixtures.

## 2. Per-file split targets

Pattern names: **"extract module"** = the existing chat/board precedent
(`chat-helpers.js`, `board-goal-dialog.js`, `board-feature-dialog.js`):
a new plain script loaded before its consumer in `foot.html` **and** in
`load.js`'s `MODULES` array, exporting a top-level factory or pure
functions into the shared scope. **"extract partial"** = for CSS, a
new stylesheet linked in place of the original block (order preserved).

### 2.1 `static/js/board-goal-dialog.js` (970 lines)

Already one cohesive area extracted from `board.js`. Split by the
dialog's own tabs/blocks (section banners in the file):

| New file | Area (current functions) |
|---|---|
| `board-goal-events.js` | Events tab: `appendEvent`, `renderEvents`, `renderFilteredEvents`, `eventMatchesSelection`, `groupRunKey`, `renderIterationRail`, `railEntries`, `iterationEntryText`, `iterationDuration`, `selectGoalIteration`, `selectionExists` (:69-317) |
| `board-goal-detail.js` | Goal tab: `renderGoalDetail`, `renderGoalTitle/Description/Body/Progress`, `renderGoalTags`, `linkRowText`, `renderGoalLinks`, `renderGoalComments`, `renderHistory` (:317-729) |
| `board-goal-edit.js` | Inline edit form: `renderGoalEditForm`, `renderGoalEditButton`, `toggleEdit`, `closeEditPopover` (:832-958) |
| `board-goal-dialog.js` (remainder) | `createGoalDialogModule` shell: state, `sync`, `close`, `wire`, `registerView` |

Wiring: three `<script>` lines in `foot.html` before `board.js`
(after `board-helpers.js`), plus the same files inserted into
`load.js` `MODULES` in that position. Each extracted file exports one
factory `createGoalEventsModule(deps)`-style, called by
`createGoalDialogModule` with explicit deps (the file's deps contract
at :14-31 is the model).

### 2.2 `static/js/board.js` (898 lines)

Section banners already mark the areas (grep `// --`):

| New file | Area (current functions) |
|---|---|
| `board-cards.js` | Card rendering + drag/drop + moves: `renderBoard`, `buildFeatureCard`, `goalSummary`, `onDragStart/End/Over/Drop`, `endPosition`, `moveFeature` (:344-531) |
| `board-system.js` | System controls: `renderSystem`, `findGoalCard`, `refreshSystem`, `startSystem`, `stopSystem`, `stopFeature` (:532-660) and `stopGoal` (:862-880) |
| `board-stream.js` | SSE wiring: `wireStream`, `attachStreams`, `isRunningKind`, `setRunning` (:653-838) |
| `board.js` (remainder) | `createBoardModule` shell: element map, `openChatForCard`, `findFeature`, `refresh`, `paintButtonIcons`, `wire`, `registerView` |

Wiring: same pattern — three scripts in `foot.html` between
`board-feature-dialog.js` and `board.js`, mirrored in `load.js`
`MODULES`. `registerView("board", ...)` stays in `board.js`.

### 2.3 `static/js/workspaces.js` (674 lines)

Control-plane only (`control_foot.html`):

| New file | Area (current functions) |
|---|---|
| `workspaces-form.js` | The add/edit form screen: `suggestDataDir`, `suggestPort`, `fillIfEmpty`, `applyAddSuggestions`, `formIsDirty`, `updateModifiedMarks`, `onFormKeydown`, `openAddForm`, `openEditForm`, `closeForm`, `validateForm`, `collectForm` (:74-620) |
| `workspaces.js` (remainder) | List screen + orchestration: `workspaceServerUrl`, `render`, `buildRow`, `buildField`, `updateRow`, `navigateTo`, `setMessage`, `wire`, `openWorkspace`, `registerView` |

Wiring: `workspaces-form.js` script line in `control_foot.html`
**before** `workspaces.js`; the file does not go into `load.js`'s
default `MODULES` (control-plane-only, same as `workspaces.js` today —
tests pass an explicit list).

### 2.4 `static/js/chat.js` (641 lines)

| New file | Area (current functions) |
|---|---|
| `chat-actions.js` | Commands: `open`, `create`, `remove`, `send`, `stop`, `cancelWatch` (:391-540) — mirrors `chat-helpers.js` as a dep-carrying module (catalogue state passed in as a parameter, per that file's contract) |
| `chat.js` (remainder) | State, UI-state toggles (`updateStopButton`, `setTurnRunning`, `updateComposerEnabled`, `setWatchPending`, `setStopFlagged`), scroll guard, panel sync, `setMessage`, `paintButtonIcons`, `wire`, `registerView` |

Alternative if the split lands thin: fold `chat-actions.js` into
`chat-helpers.js` (pure-ish builders already there) — but a separate
file is preferred because the commands carry closure state that
`chat-helpers.js` deliberately excludes.

Wiring: script line in `foot.html` after `chat-queue.js`, before
`chat.js`; mirrored in `load.js` `MODULES`.

### 2.5 `static/js/settings.js` (583 lines)

| New file | Area (current functions) |
|---|---|
| `settings-validation.js` | `validate` (:364-532) — pure rule mirroring the server's; no DOM. Note `src/ralphman/tests/settings/test_settings_parity.py` pins client/server rule parity, so keep the rules' text byte-identical when moving |
| `settings.js` (remainder) | Element map, `renderSkills`/`mergeSkillEntries`, `render`, `collect`, `reset`, `isFieldModified`, `markModified`, `paintButtonIcons`, `wire`, `registerView` |

Wiring: script line in `foot.html` before `settings.js`; mirrored in
`load.js` `MODULES`. `settings-validation.js` is small (~170 lines);
if a later goal finds the remainder still over 500, split `render`
form sections next — not planned now.

### 2.6 `static/css/board.css` (733 lines)

| New file | Area (current banner comments) |
|---|---|
| `board-cards.css` | Columns, cards, nested goals, attention block, system status (:12-201) |
| `board-dialogs.css` | Dialog overlays, edit popovers, ask-agent menu, events tab, rail, events thread, Goal-tab blocks (:202-660) |
| `board.css` (remainder) | Composer/textarea block (:660-733) — or merge into `forms.css` if the selectors are composer-generic; default is to keep it as `board.css` |

Wiring: `<link>` lines in `head.html` **replacing** the single
`board.css` link at the same position (order preserved). No
control-plane change (`board.css` is server-only). `css.test.js`
asserts on the page's stylesheet list — update its expectations only
where it enumerates files (its scenario stays: "page loads the
expected sheets in order").

### 2.7 `static/css/chat.css` (637 lines)

| New file | Area (current banner comments) |
|---|---|
| `chat-attachments.css` | Image attachments: tray, chips, paperclip, drop overlay, lightbox, in-thread thumbs (:334-522) |
| `chat-queue.css` | Queue strip: strip, rows, attachment indicator (:578-635) |
| `chat.css` (remainder) | List panel, thread, messages, markdown, composer, watch/context (:1-333, :523-577) |

Wiring: `<link>` lines in `head.html` replacing the `chat.css` link,
in place. Same `css.test.js` caveat as above.

### 2.8 Over-limit test files

All splits follow the repo precedent (`test_chat_engine.py` → per-area
modules + shared helpers): per-area `*.test.js` modules that each
`require` shared infra. Shared per-area helpers go in
`<area>-helpers.test.js`-style files **only if they hold `it()`
blocks** — a helpers file with no `it()` blocks is fine because
run-all.js only spawns `*.test.js`, but a helpers file *named*
`*.test.js` must contain at least one real test. Prefer names like
`chat-queue-helpers.js` (no `.test` suffix) for pure fixture code, as
`board-fixtures.js` / `log-fixtures.js` already do.

| File | Lines | Split |
|---|---|---|
| `chat.test.js` | 4136 | Per-area modules matching `chat.js`'s own areas: `chat-list-actions.test.js` (CRUD/queue), `chat-composer.test.js` (send/stop/watch-pending/composer state), `chat-messages.test.js` (rendering/markdown/token readout), `chat-stream.test.js` (catalogue events, cross-tab, connection pile-up), `chat-reorder.test.js` (drag-and-drop + optimistic reorder), `chat-helpers.test.js` (the shared fake stream + fixtures at :38-592, if it holds `it()` blocks — otherwise `chat-test-helpers.js`). 247 `it()` blocks total; each lands in exactly one module |
| `workspaces.test.js` | 1376 | `workspaces-list.test.js` (list screen, row updates, navigation) + `workspaces-form.test.js` (add/edit form, dirty tracking, validation) + shared fixture module |
| `board-goal-dialog.test.js` | 1245 | `board-goal-events.test.js` (events tab, rail), `board-goal-detail.test.js` (Goal tab blocks, history), `board-goal-edit.test.js` (edit form) + shared fixture module |
| `runs.test.js` | 1191 | Split by runs-view areas (transcript loading, rendering, controls); exact area names chosen at split time from the file's describe/banner structure |
| `settings.test.js` | 928 | `settings-render.test.js` (field rendering, modified marks) + `settings-validation.test.js` (client-side rules; keeps `test_settings_parity.py` focus intact) |
| `health-view.test.js` | 711 | Single-area file; split by describe block only if a natural seam exists, otherwise move shared setup to a helpers module and re-check the count |
| `events-view.test.js` | 710 | Same treatment as `health-view.test.js` |
| `dom.test.js` | 693 | Split by `dom.js` area (list rendering / toggles / message helpers) into per-area modules sharing a fixtures module |
| `board-render.test.js` | 670 | Fold into the `board-goal-dialog` / board test split family: keep as the board-rendering module, move shared board fixtures to `board-fixtures.js` (exists) |
| `board-feature-dialog.test.js` | 533 | Smallest offender; move shared setup into `board-fixtures.js` rather than creating a new module |

Wiring for test splits: **none beyond the file itself** — run-all.js
discovers `*.test.js` automatically, and each split module requires
`harness.js` / `load.js` / fixtures itself. No runner change.

## 3. Verdict on `dom-shim.js` and `harness.js`

**Both are test infrastructure, not test files. They must be split as
source, but they do not count toward "test count unchanged".**

Rationale:

- `harness.js` (1097 lines) implements the describe/it/expect DSL,
  `buildDom`, `installFetch`, `FakeResizeObserver` — the test *runner
  and fake DOM*, required by every test file. It contains zero `it()`
  blocks; it *is* the thing `it()` comes from.
- `dom-shim.js` (1183 lines) is a minimal DOM subset implementing only
  what DOMPurify's sanitize path touches, used by `load.js` to give
  the vendored UMD build a `window`. Zero `it()` blocks, zero test
  scenarios.
- Treating them as test files would mean their splits must preserve
  "test count" — meaningless (there are no tests in them) and a
  loophole (inflating them with trivial `it()` stubs). The correct
  gate for them is the **pure-refactor discipline**: identical
  behavior, no test-count requirement, full suite green.
- They are not `.test.js`, so run-all.js never spawns them; they are
  `require`d libraries. Classifying them as source also keeps the
  guardrail extension honest: "test files" means files with scenarios.

Split sketches (execute under pure-refactor discipline):

- `harness.js` → `harness-core.js` (registry, describe/it/expect,
  run), `harness-dom.js` (`buildDom`, FakeElement/FakeNode, custom
  elements), `harness-network.js` (`installFetch` and friends); keep
  `harness.js` as a re-export shim (`module.exports = {...}` of the
  three) so all 20+ requiring test files keep working unchanged —
  mirroring the Python re-export precedent (`chat_engine_helpers.py`).
- `dom-shim.js` → keep one file if a mechanical split by node-type
  handlers/serialization yields no cohesion gain; the file is one
  tightly-coupled shim object and AGENTS.md prefers a real split over
  squeezing. If split: `dom-shim-core.js` + serialization half, with
  `dom-shim.js` re-exporting `createShimWindow`.

## 4. Guardrail `EXCLUDED_DIRS` recommendation

Current state (`tests/guardrails/test_file_size_guardrail.py:48-57`): excludes
`__pycache__, .venv, venv, node_modules, .git, vendor, vendored,
third_party` and walks `*.py` only under `resolve_scan_root()`
(`RALPH_SCAN_ROOT` aware).

When the scan root extends to `*.js` / `*.css`:

- **`dist/` must be added.** `build_dist.py` copies `src/ralphman/static/`
  (and more) into `dist/`, so every source file exists twice; without
  the exclusion the guardrail would flag copies it does not own and
  the split allowlist would have to list dist paths.
- **`vendor/` stays excluded** — already in the set; note
  `static/js/vendor/` (marked, DOMPurify minified builds) is covered
  by it because the walk excludes by path *part*, not just top level.
- No new exclusions are needed for `static/` itself: `node_modules/`
  and `vendor/` cover the only third-party content under it. Do not
  exclude test directories — over-limit test JS must be counted.
- The extension set should stay an explicit list (`*.py`, then
  `*.js`, `*.css`) rather than "everything", so future asset types are
  added deliberately.

## 5. Test-file splitting protocol

Applies to every `.test.js` split in §2.8 (and any future test split):

1. **Exact-test-body survival check.** Before removing a test from the
   old file, search for its **full body — every assertion included —**
   in the new file (literal search of the body text, e.g.
   `grep -F` on a distinctive slice). Only delete from the old file
   after the body is verified present in the new one.
2. **Unchanged total test count as the complementary backstop.**
   `run-all.js` reports per-file pass counts; the plan-level invariant
   is: for each split family, the sum of `it(` blocks across the new
   modules equals the count in the original file (cited per file in
   §2.8: chat 247, workspaces 61, board-goal-dialog 55, runs 44,
   settings 59). Count with `grep -c "it(" <file>`; recount after the
   split lands.
3. Neither check alone is sufficient: (1) proves the scenario moved
   verbatim, (2) proves nothing was silently dropped or duplicated.
   A split goal runs both and reports both numbers in its commit
   message.
4. No test may be deleted, skipped, or weakened as part of a split
   (AGENTS.md Test discipline); the survival check exists to make
   deletion-by-accident impossible, not to license it.

## Execution order (for later goals)

Independent, any order: CSS splits (§2.6, §2.7 — smallest wiring
surface), `settings.js` (§2.5), `chat.js` (§2.4). Then the board
family together (§2.1 + §2.2 + `board-goal-dialog.test.js` +
`board-render.test.js` + `board-feature-dialog.test.js` — they share
fixtures and `load.js` positions). Then `workspaces.js` (§2.3 + its
test), `runs.test.js` (§2.8), and finally the infrastructure verdict
files (§3) under pure-refactor discipline. The guardrail extension
(§4) is a separate later goal and lands before or alongside the first
JS/CSS split so each split is gated.