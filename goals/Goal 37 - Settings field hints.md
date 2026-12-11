# Goal 37: One-line description under every settings field

The settings page labels are terse ("Progress steps", "Kill grace
timeout (s)", "Chat duplicate stop threshold") and give no hint of what
the setting does or when a user would touch it. Only two fields have
placeholders.

## Scope

1. Add a short one-line description under each field's label, e.g. a
   `<small class="hint">` element (or equivalent) inside the section
   markup from Goal 36.
2. Derive the wording from the existing documentation: the comments in
   `ralphman/settings.py` (DEFAULTS block, `_INT_FIELDS`/`_FLOAT_FIELDS`
   context), `ralph/iteration.py`, and `tools/run_command.py` already
   explain every field. Wording agreed with the user for the tricky
   ones:
   - Progress steps — "Progress budget: the last N steps of each
     iteration are reserved for updating the progress record (work
     steps = max steps − this)." (It is a reservation/budget, not
     merely "steps spent writing progress".)
   - Poll interval — "How often a running command is checked for
     timeout/cancellation."
   - Kill grace timeout — "How long to wait after terminating a
     command before force-killing its process tree."
   - Taskkill timeout — "How long the Windows taskkill call itself may
     take."
   - Max iterations — "Outer fresh-context iterations of the loop."
   - Max steps — "Model/tool turns per iteration."
   - Chat duplicate stop threshold — "Repeated identical tool calls
     that stop a chat turn."
   The remaining fields get equivalent one-liners from the same
   sources.
3. Keep each hint to one line; the goal is orientation, not docs.
4. Style `.hint` in `ralphman/static/css/forms.css` (muted colour,
   smaller text, spanning the full row width so the two-column grid is
   not broken).

## Explicitly out of scope

- The section grouping itself (Goal 36) — this goal assumes the
  sections exist; if it lands first, attach hints to the flat form.
- Default-value markers (Goal 38).
- Tooltips or expandable help panels — plain visible hints only.

## Tests

- Update `ralphman/tests/settings.test.js`: every field has a hint
  element with non-empty text; the progress steps hint mentions the
  reservation/budget semantics.
- Manual smoke test: every field on the page explains itself without
  reading the source.
- Run the full suite (`python run_tests.py`) — all suites must pass.