# Goal 36: Group the settings form into labelled sections

The settings page (`ralphman/static/partials/view-settings.html`) is a
single flat `<label>/<input>` list of 22 fields in arbitrary order.
Model settings, tool safety caps, Windows process-kill timeouts, chat
settings, and the loop prompt all sit in the same undifferentiated
column, so the page reads as a wall of settings.

## Scope

1. Restructure `#settings-form` into labelled sections (`<fieldset>` or
   `<section>` with a heading), in this order:
   - **Model & API** — Model, Base URL, Max tokens
   - **Loop budget** — Max iterations, Max steps, Interval, Verbose
   - **Progress record** — Progress steps, Progress prompt limit
   - **Tool safety limits** — Command timeout, Max output, Max write
     size, Max edit hunks
   - **Process control** — Poll interval, Kill grace timeout, Taskkill
     timeout
   - **Chat** — Chat system prompt, Chat duplicate stop threshold
   - **Board tools** — Board query limit, Board search limit
   - **Prompts & review** — Loop prompt, Review pipeline, Max pipeline
     rounds
2. Keep every existing field id unchanged (`setting-model`,
   `setting-base-url`, ...) so `settings.js` (`el.settingModel` etc.),
   `collect()`, `render()`, and the tests keep working without changes
   beyond any DOM traversal that assumed a flat form.
3. Style the sections in `ralphman/static/css/forms.css`: section
   heading, consistent spacing, and the existing two-column
   label/input grid preserved inside each section.
4. All sections are always visible — do NOT add a common/advanced
   split or any show/hide toggle (explicitly rejected by the user).

## Explicitly out of scope

- Field descriptions/hints (Goal 37).
- Default-value markers (Goal 38).
- Pipeline editor column headers (Goal 39).
- Any change to the settings schema, validation, or API.

## Tests

- Update `ralphman/tests/settings.test.js`: the form renders all
  sections, every field is still populated by GET, Save still issues
  the same PUT payload, Reset still restores defaults.
- Manual smoke test: open the settings view, confirm all 22 fields are
  present, editable, and save round-trips.
- Run the full suite (`python run_tests.py`) — all suites must pass.