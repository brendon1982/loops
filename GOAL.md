# Goal 17: Progress record — settings limit, smart truncation, read path

Make the loop's progress record survivable: a configurable prompt
limit, head+tail truncation with an actionable recovery marker, and a
read operation on `progress_update` so the model can fetch the full
record and condense it (self-recovery). V2 only — v1 is frozen.

Depends on: nothing (can run any time).

## Context — the problem this solves

The v2 loop's progress record lives in the goal DB
(`ralphman/loop/progress_store.py`). `read_for_prompt()` caps the text
at a hard-coded `PROMPT_LIMIT = 20000` by cutting the **tail** with a
blunt marker (`"... [truncated by the loop]"`). Consequences observed
in practice: the model loses the *most recent* sections (the next
steps), has no way to read the full record (the `progress_update` tool
can append/replace but never read), and stalls in repeated
inspection passes. The fix: configurable limit, head+tail truncation
with an actionable marker, and a read path.

## Context — the existing patterns to copy

- `ralphman/settings.py`: `DEFAULTS` dict, field-type tables,
  validation. The `boardQueryLimit` precedent: a v2-loop-only setting
  gets no v1 CLI flag; check `ChannelParityTest`
  (`ralphman/tests/test_settings.py`) and document the decision if
  parity requires it.
- `ralphman/loop/settings.py`: the `Settings` dataclass (engine path).
- `ralphman/loop/progress_store.py`: `PROMPT_LIMIT`,
  `TRUNCATION_MARKER`, `read_for_prompt()`.
- `tools/progress_update.py`: the tool (modes append/replace with
  edits); `operation_key` returns None for it (no duplicate
  detection) — a new `read` mode inherits that.
- `ralphman/loop/engine.py`: builds the system prompt via
  `build_system_prompt(..., progress_text=...)` from
  `progress_store.read_for_prompt()`.

## What to build

1. **Setting**: `progressPromptLimit` (int, default 20000, must be
   >= 1000) in `ralphman/settings.py` DEFAULTS + validation. Thread
   it: settings file → `ralphman/loop/settings.py` (new `Settings`
   field, e.g. `progress_limit`) → engine → `ProgressStore`.
   `ProgressStore.read_for_prompt(limit=None)` takes the limit as a
   parameter; keep `PROMPT_LIMIT` as the default when None.

2. **Smart truncation** in `read_for_prompt`:
   - Replace the tail-cut with a **head + tail** cut: keep roughly
     the first 40% and last 60% of the limit.
   - Prefer cutting at a section boundary: when the cut point falls
     mid-section, back up to the nearest preceding `## ` heading (or
     the cut point if none is nearby) so headings are not sliced.
   - The middle marker is **actionable**, e.g.:
     `"\n\n... [N characters omitted — the progress record exceeds the
     prompt limit. Recovery: use progress_update mode \"read\" to fetch
     the full record, assess it, then mode \"replace\" with a condensed
     version before continuing work.] ...\n\n"`.
   - Empty-record placeholder behaviour unchanged.

3. **Read path**: add a `read` mode to `progress_update`:
   - Returns the full record text plus its character count.
   - Size guard: if the record is very large (compare against the
     tool's output cap conventions — check how other tools handle
     `max_output`), return it sectioned or paged rather than blowing
     the tool-result cap; document the chosen behaviour.
   - Update the tool's JSON-schema description to mention `read`.

4. **Tests**:
   - `ProgressStore`: head+tail cut at a custom limit; section-boundary
     preference; marker contains the recovery instruction and the
     omitted character count; empty record; under-limit passthrough.
   - `progress_update` read mode: full text + count; empty record;
     size-guard behaviour.
   - Settings: defaults, validation (reject < 1000, non-int), engine
     passes the configured limit into `read_for_prompt`.
   - Channel parity: follow the `boardQueryLimit` precedent.

## Acceptance criteria

- [ ] `progressPromptLimit` is configurable (settings file + engine)
      and honoured by `read_for_prompt`.
- [ ] Over-limit records reach the model as head+tail with an
      actionable recovery marker; the model can read the full record
      via `progress_update` mode `read`.
- [ ] Python tests pass, including new coverage; the full test suite
      passes.
