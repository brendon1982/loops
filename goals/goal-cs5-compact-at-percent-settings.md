# Goal CS5: expose compactAtPercent in the settings window

The context-pressure nudge threshold (`compactAtPercent`, goal F4) is
already a fully wired backend setting — default 80, integer-validated,
range-checked 1–100 in `ralphman/settings.py`, and read per turn by
`_resolve_compact_at_percent()` in `ralphman/chat_engine.py`. The only
gap is that the settings window neither shows nor edits it. This goal
closes that gap. Pure UI wiring; no backend changes.

## What to build

1. **`ralphman/static/partials/view-settings.html`** — add a labelled
   input in the "Model & API" section, directly after the Context
   window field (the percent is of that window, so they belong
   together):

   ```html
   <label for="setting-compact-at-percent">Compact at percent</label>
   <input id="setting-compact-at-percent" type="number" min="1" max="100">
   <small class="hint">Context-pressure threshold: when chat context usage reaches this percent of the window, the agent is nudged to call the compact tool.</small>
   ```

2. **`ralphman/static/js/settings.js`** — four mechanical touch
   points, all following the existing `boardQueryLimit` pattern:
   - `el` map (~line 28): `settingCompactAtPercent: byId("setting-compact-at-percent")`
   - field table (~line 80): `["settingCompactAtPercent", "compactAtPercent", "number"]`
   - populate (~line 115): `el.settingCompactAtPercent.value = String(settings.compactAtPercent);`
   - collect (~line 377): `compactAtPercent: Number(el.settingCompactAtPercent.value),`
   - client validation (~line 440): mirror the server rule —
     `Number.isInteger(data.compactAtPercent)`, `>= 1`, `<= 100`, with
     a message matching the server's wording ("Compact at percent must
     be between 1 and 100.").

3. **`ralphman/tests/settings.test.js`** — add `compactAtPercent` to
   the fixture settings object and to the save-payload assertions
   (alongside `boardQueryLimit` / `boardSearchLimit`), plus one
   validation-failure case for an out-of-range value.

## Constraints

- **No backend changes.** `settings.py` (DEFAULTS, `_INT_FIELDS`,
  range validation) and `chat_engine.py` already handle everything;
  `validate_settings` starts from defaults, so persistence works even
  if the UI omits the key.
- **No CLI/parity work.** Like `boardQueryLimit`, this is a chat-only
  knob; the loop CLI never sees it and the existing `ChannelParityTest`
  in `ralphman/tests/test_settings.py` already accounts for that.
- **No Python test changes needed** — `test_settings.py` already
  covers the default (80), integer validation, and the 1–100 range.
- **Skip the optional polish**: do NOT touch the context meter colour
  thresholds in `chat-helpers.js` (`CONTEXT_WARN_AT` /
  `CONTEXT_DANGER_AT` stay hard-coded).
- Note for the goal record: the engine reads the setting fresh each
  turn, so a saved change takes effect on the next model call in an
  in-flight chat — no restart required.

## Acceptance

- The settings window shows a "Compact at percent" number input
  (min 1, max 100) in the Model & API section, populated from the
  saved settings.
- Saving persists the value; the server rejects out-of-range or
  non-integer values with the existing error message.
- `settings.test.js` passes with the new fixture/assertions; the
  Python suite is unchanged and green.