# Progress — Goal H1: dom.js consistency sweep

## Done this iteration

All code changes for H1 are applied (uncommitted):

1. **`renderEmptyItem(container, className, text)` added to `dom.js`** —
   `clear()` + append `<li>` with class list and text (sibling of
   `renderEmpty`, which emits a `<pre>`).
2. **`innerHTML = ""` → `clear()`**: chat.js `renderMessages` +
   `syncPanels`; board-goal-dialog.js `renderFilteredEvents` + `sync`;
   board-pipeline.js `renderFeaturePipeline`; runs.js `renderEvents`.
3. **Hand-rolled hidden toggles → `setHidden()`**: chat.js
   `setTurnRunning`, `renderContextMeter` (both branches),
   `setPanelVisible`; runs.js `openRun`/`openIteration`/`closeRun` and
   `buildIterationItem` update; goals.js `openEditor`/`closeEditor`;
   board.js `buildFeatureCard` update (attention, desc, roundLine, stop);
   board-goal-dialog.js `renderIterationRail` + `sync` rail hide;
   settings.js `markModified` dot.
4. **`renderEmptyItem` adopted**: chat.js `renderList` empty branch;
   runs.js `renderRunList`, `renderRunListError` ("empty error"),
   `renderEvents` (both empty branches); goals.js `render` empty branch.
5. **Tests added to `dom.test.js`**: li tag, class list, text, container
   cleared first (two new cases).

## Deliberate deviation from the goal text

- **feeder.js `clearLog` NOT converted to `clear()`**: `logOutput` is a
  `<pre>` whose content is a plain text node (`appendLog` does
  `textContent += text`); `clear()` only removes element children, so it
  would be a no-op and the log would never visually clear. Kept
  `textContent = ""` with an explanatory comment. The goal's premise
  ("containers only hold element children") does not hold for this one.

## Verification (this iteration)

- `python run_tests.py` — **PASS**: 16/16 test files, all JS suites
  (dom/chat/runs/goals/board/settings/feeder) green. No test updates
  were needed beyond the two new `renderEmptyItem` cases.
- Grep sanity check: no `innerHTML = ""` wipes and no hand-rolled
  `toggleAttribute("hidden", …)` / `.hidden = …` remain in the listed
  modules (feeder.js keeps `textContent = ""` per the deviation above).
- Committed as the H1 consistency sweep.