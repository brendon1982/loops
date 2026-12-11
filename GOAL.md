# Goal H1: dom.js consistency sweep — clear/setHidden/renderEmptyItem across consumers

First goal of the helper-adoption series (H1–H5), from the
reconnaissance in `investigations/helper-adoption-recon/` (see its
INDEX.md). This goal is mechanical: every change is a substitution to
an existing dom.js helper, plus one tiny new list-empty variant. Do it
first so later goals don't re-touch the same lines.

## Background

The refactor extracted generic DOM helpers into `dom.js`
(`clear`, `setHidden`, `renderEmpty`, …) and the board modules adopted
them, but several consumers still hand-roll the same patterns. The
recon flagged the leftovers per module; this goal sweeps them all.

## What to build

1. **`innerHTML = ""` → `clear(container)`** at:
   - `chat.js` `renderMessages` (~L701-702), `syncPanels` (~L423);
   - `board-goal-dialog.js` `renderFilteredEvents` (~L104), `sync`
     (~L544-545);
   - `board-pipeline.js` `renderFeaturePipeline` (~L184);
   - `runs.js` `renderEvents` (~L444);
   - `feeder.js` `clearLog` (`textContent = ""` → `clear`).
   Behaviour note: `innerHTML = ""` also drops text nodes and
   listeners on removed children; `clear()` only removes element
   children — equivalent for these containers, which only hold element
   children. Check the chat/board test doubles for assertions on
   innerHTML writes before switching.

2. **Hand-rolled hidden toggles → `setHidden(node, bool)`** at:
   - `chat.js` `setTurnRunning` (~L198), `renderContextMeter`
     (~L373/389), `setPanelVisible` (~L394-395);
   - `runs.js` `openRun`/`openIteration`/`closeRun` (~L111/117/193/516)
     and `buildIterationItem` update (~L172-175);
   - `goals.js` `openEditor`/`closeEditor` (~L103/109);
   - `board.js` `buildFeatureCard` update (~L322-337: attention, desc,
     roundLine, stop);
   - `board-goal-dialog.js` `renderIterationRail` (~L133/136);
   - `settings.js` `markModified` (~L209-210).
   `toggleAttribute("hidden", false)` and `hidden = false` are
   equivalent; no behavioural change. board.js already uses setHidden
   elsewhere, so this is a missed-adoption consistency sweep.

3. **New `renderEmptyItem(container, className, text)` in dom.js** —
   `clear(container)` + append a `<li>` with the given class list and
   text. (The existing `renderEmpty` emits a `<pre>`, which doesn't fit
   `<ul>` lists; CSS targets `.empty` inside lists, so the tag must
   stay `<li>`.) Adopt at:
   - `chat.js` `renderList` empty branch (~L595-601);
   - `runs.js` `renderRunList` empty branch (~L47-53),
     `renderRunListError` (~L91-97, class `"empty error"` — the helper
     takes a class list), `renderEvents` empty branches (~L444-451,
     ~L465-469);
   - `goals.js` `render` empty branch (~L47-53).

4. **Tests**: add a `renderEmptyItem` case to `dom.test.js` (li tag,
   class list, text, container cleared first). Update any view tests
   that assert on the old hand-built markup only if the assertion
   breaks — the rendered DOM should be identical.

## Constraints

- Mechanical substitutions only; no behaviour changes, no restructuring.
- Do not touch `settings.js` `buildPipelineRow` or `runs.js`
  `buildCollapsible` (h()/makeToggle questions belong to later goals).
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- All listed sites use `clear`/`setHidden`/`renderEmptyItem`; no
  `innerHTML = ""` wipes or hand-rolled hidden toggles remain in the
  listed modules; `renderEmptyItem` exists, is tested, and is adopted
  in chat/runs/goals; the suite is green.