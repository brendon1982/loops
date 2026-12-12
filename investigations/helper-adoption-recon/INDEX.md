# Helper-adoption recon — INDEX

Findings from auditing all 20 production files under `ralphman/static/js/`
for reuse of the extracted helpers (`format.js`, `dom.js`,
`board-helpers.js`). One file per module; line numbers are approximate.

| Module | Opportunities | Top opportunity |
|---|---|---|
| format.md | 0 (1 cross-module note) | `formatBytes` idea parked for goals/runs |
| dom.md | 4 (consumer-side gaps) | innerHTML→`clear` + hidden→`setHidden` sweep across consumers |
| board-helpers.md | 4 | relocate `createSeqTracker` + `loadGuarded` out of board scope to dom.js |
| board.md | 3 | multi-container `renderList` variant for `renderBoard` (needs-design) |
| board-goal-dialog.md | 2 | `innerHTML=""`→`clear`, hand-rolled `" · "`→`metaLine` |
| board-feature-dialog.md | 0 (1 deferred) | edit-form near-dup with goal dialog — explicitly deferred |
| board-pipeline.md | 2 | `innerHTML=""`→`clear`; run-line string dup → shared `runLineText` + `metaLine` |
| chat.md | 6 | shared `parseUsage` with runs.js; plus clear/setHidden/h() sweep |
| runs.md | 6 | event-label/note-text table near-dup vs board-helpers (needs-design) |
| settings.md | 3 (all trivial) | local `cleanStep` DRY; h() blocked by injected-document contract |
| goals.md | 4 | `renderEmptyItem` list variant (shared with chat/runs) |
| tool-bubble.md | 0 | already the shared home for toolCall* formatters |
| api.md | 0 | — |
| events.md | 1 | duplicate listener loop in `connect`/`connectChannel` (local helper) |
| feeder.md | 1 | `textContent=""`→`clear` in `clearLog` |
| nav.md | 0 | toggleAttribute loop recorded as deliberate non-candidate |
| main.md | 1 (optional) | `getElementById`→`byId` at boot |
| registry.md | 0 | — |
| confirm.md | 0 | shadow-DOM hidden toggling deliberately not adopted |

## Suggested future refactor goals (dependency order)

1. **dom.js consistency sweep** (trivial, no dependencies).
   `innerHTML=""`→`clear` (chat, board-goal-dialog, board-pipeline,
   runs), hidden→`setHidden` (chat, runs, goals, board, settings,
   board-goal-dialog rail, feeder, optional nav/main), plus the new
   `renderEmptyItem(container, className, text)` list variant adopted
   in chat/runs/goals. Touches many files but every change is
   mechanical; do it first so later goals don't re-touch the same lines.

2. **Relocate generic helpers out of board scope** (small; prerequisite
   for the loadGuarded adoption below).
   Move `createSeqTracker` and `loadGuarded` from board-helpers.js to
   dom.js (dom.js loads first — load-order safe), update the board
   consumers' comments, then adopt `loadGuarded` in runs.js
   (`openRun`/`openIteration`, needs error-path adaptation) and chat.js
   (`open`). Fixes the backwards chat/runs → board-helpers dependency.

3. **Shared `parseUsage`** (small; independent of 1–2, natural home
   tool-bubble.js which both views already load).
   One `parseUsage(usage)` → `{prompt, completion, cached}` or null,
   adopted by chat.js `buildUsageReadout` and runs.js `buildUsageMeta`;
   rendered strings stay per-view.

4. **Multi-container renderList variant** (needs-design; independent).
   Generalize dom.js `renderList` (or add a `containerOf` option) so
   board.js `renderBoard`'s ~40-line hand-rolled keyed reconcile across
   five columns goes away. Subtlest algorithm in the codebase — design
   and test carefully; schedule after the first slice so the `_domKey` contract
   isn't edited mid-sweep.

5. **Cosmetic h() sweep** (small-to-medium churn; do last).
   Convert createElement chains to `h()` in board-helpers
   (`buildGoalRow`, `buildHistoryRow`, `buildEventWrapper`,
   `buildCollapsible`), board (`buildFeatureCard`), chat
   (`buildChatItem`, `buildRoleLine`), runs (`buildRunItem`,
   `buildIterationItem`, `buildEventBubble`), goals (`buildGoalItem`),
   board-goal-dialog (tags/links/comments rows). Explicitly excluded:
   settings.js `buildPipelineRow` (injected-document contract) and
   runs.js `buildCollapsible` (name collision, different chrome).

### Deliberately not scheduled
- **Event-label/note-text unification** (runs.md): the two label tables
  serve genuinely different schemas; only schedule if git history shows
  they have drifted.
- **Shared edit-form helper** (board-feature-dialog.md): thin
  abstraction over two divergent forms.
- **Shared drag-and-drop helper** (chat/board): large new abstraction
  for two consumers with different position math.
- **`formatBytes`** (format.md/goals.md): single consumer today.