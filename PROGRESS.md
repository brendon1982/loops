# Progress — Goal 17 (progress record: settings limit, smart truncation, read path)

## Status: COMPLETE — full suite green

## Done (all iterations)

1. **`ralphman/loop/progress_store.py`** — head+tail truncation:
   - `read_for_prompt(limit=None)`; `None` keeps `PROMPT_LIMIT` (20000).
   - `HEAD_FRACTION = 0.4` (first ~40% / last ~60% of the limit, minus
     the marker), `SECTION_SNAP_WINDOW = 2000`, and
     `truncation_marker(omitted)` — the actionable marker naming the
     omitted count and the recovery path (`progress_update` mode
     `"read"` then `"replace"` with a condensed version).
   - Helpers `_head_cut` (snaps the head cut back to the nearest
     preceding `\n## ` heading within the snap window) and
     `_kept_length` (fixed-point iteration so the marker's omitted
     count is exact). Old tail-cut `TRUNCATION_MARKER` removed;
     empty-record placeholder unchanged.
2. **Setting `progressPromptLimit`** — `ralphman/settings.py` DEFAULTS
   (20000), `_INT_FIELDS`, validation (`>= 1000`); `progress_limit`
   field in `ralphman/loop/settings.py` `Settings`; threaded through
   `scheduler_service._build_loop_settings` and
   `coordinator._build_loop_settings`; engine
   `LoopState.progress_text()` calls
   `read_for_prompt(limit=self.settings.progress_limit)`.
3. **`tools/progress_update.py`** — `read` mode: record text plus total
   character count; size guard follows the `max_output` convention
   (`DEFAULT_MAX_READ_SIZE = 8000`): over-limit records are sectioned
   at `## ` heading boundaries with an `offset=<end>` continuation
   marker; `offset` pages through the record. JSON-schema description +
   `mode` enum + `offset` property updated. `tools/core.py` gained a
   `progress_max_read` kwarg (forwarded as `max_read_size`); engine
   wires `progress_max_read=state.settings.max_output`.
4. **Tests** (all passing):
   - `ralphman/loop/tests/test_progress_store.py` (19 tests): head+tail
     cut at default and custom limits, marker content (omitted count +
     recovery instruction), section-boundary snap, under-limit
     passthrough, empty record. The previously failing
     `test_read_for_prompt_custom_limit` was fixed: the test now strips
     the marker's own surrounding blank lines before computing the kept
     record characters (the marker text is not part of the record).
   - `tools/test_progress_update.py` (33 tests): read mode full text +
     count, empty record, under-cap completeness, over-cap sectioning
     with continuation marker, `offset` paging to the end, offset past
     end, invalid offset types, `max_read_size` validation;
     `test_tool_spec_shape` updated for the `offset` property.
   - `ralphman/loop/tests/test_engine.py` (26 tests):
     `test_configured_progress_limit_truncates_with_recovery_marker` —
     a 5000-char record with `Settings(progress_limit=2000)` reaches the
     system prompt as head+tail with the recovery marker; the raw store
     record is untouched.
   - `ralphman/tests/test_settings.py`: default value, int/>=1000
     validation, `progress_limit` in `ChannelParityTest.EXEMPT` with a
     `boardQueryLimit`-precedent comment (v2-only, no CLI flag).

## Verification

- `python run_tests.py`: **total PASS** (tests, feeder, tools, ralphman,
  loop, js — 97s).
- No stale `TRUNCATION_MARKER` references anywhere.

## Acceptance criteria

- [x] `progressPromptLimit` configurable (settings file + engine) and
      honoured by `read_for_prompt`.
- [x] Over-limit records reach the model as head+tail with an actionable
      recovery marker; the model can read the full record via
      `progress_update` mode `read`.
- [x] Python tests pass, including new coverage; the full test suite
      passes.
