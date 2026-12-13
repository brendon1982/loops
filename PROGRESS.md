# Progress — Goal 18: Spec-driven nudge descriptions

## Status: COMPLETE — full suite green, ready to commit

## What was done (all iterations)

1. **Snapshot taken first**: rendered the nudge for all five registries
   before any edit; the pre-change strings are now embedded as
   `EXPECTED_NUDGES` in `tests/test_nudge_spec_source.py`. The one-off
   generator script and the snapshot file were deleted before commit.
2. **Specs updated**: added `short_description` to all 12 TOOL_SPEC
   dicts (exact text moved from the old `TOOL_DESCRIPTIONS`); added
   `nudge_section` (`"code"`/`"file"`) to the 10 table tools; omitted
   `nudge_section` for `run_command` and `progress_update`.
3. **`tools/core/api_spec.py` created**: tolerant `api_spec(spec)`
   (passes through dicts without a `"function"` key unchanged) plus
   `api_specs(specs)` and `INTERNAL_SPEC_KEYS`; re-exported from
   `tools/core/__init__.py`.
4. **Derivation applied at the boundaries**:
   - `shared/api_client.py` — lazy sys.path bootstrap +
     `from tools.core.api_spec import api_spec`; payload uses
     `[api_spec(tool) for tool in tools]`. This covers
     `ralphman/agent/runner.py` and `ralphman/chat_engine/turn.py`,
     which both route through `shared.api_client.chat`.
   - `ralph/api.py` — `from tools.core import api_spec`; payload uses
     `[api_spec(spec) for spec in TOOLS]` (api.py is grandfathered for
     `tools` imports; no `shared` import added).
5. **`tools/nudge.py` rewritten**: `tool_precedence_nudge(specs,
   languages_text)`; reads name from `spec["function"]["name"]`,
   one-liner from `spec["short_description"]` (generic fallback),
   section from `spec.get("nudge_section")` with `_CODE_TOOLS` /
   `_FILE_TOOLS` fallback tuples kept. `TOOL_DESCRIPTIONS` deleted.
6. **Call sites updated**: `ralph/iteration.py`, `ralphman/loop/
   context.py`, `ralphman/agent/runner.py` pass specs directly;
   `build_chat_messages` kwarg renamed `tool_names` → `tool_specs`;
   `turn.py` drops `_CHAT_TOOL_NAMES` and passes `_CHAT_TOOL_SPECS`.
7. **Tests updated**: `tests/test_nudge.py`, `ralphman/loop/tests/
   test_context_nudge.py`, `tests/test_v1_context_nudge.py`,
   `tests/test_nudge_assembly_points.py`,
   `ralphman/tests/test_chat_engine_nudge.py` (specs + kwarg rename),
   `ralphman/loop/tests/test_api.py` and
   `ralphman/tests/test_chat_engine_tools.py` (the fake `chat_fn` in
   the latter receives RAW specs — derivation happens inside
   `shared.api_client.chat` — so it compares against `TOOLS`),
   `shared/tests/test_api_client.py`.
8. **New verification module `tests/test_nudge_spec_source.py`**
   (goal verification items 2–4):
   - Guard: every spec in the v1/v2/review registries and the core /
     readonly-code spec sets has a non-empty `short_description`.
     (Chat-registry extras — board/feature/compact/chat_rename — and
     consolidation's `propose_goal` never render in the nudge and are
     exempt, documented in the module.)
   - Live payload check: one payload built through each API boundary
     (`shared.api_client.chat` with the chat registry, `ralph.api.chat`
     with the v1 registry) with faked urlopen; every tool entry has
     exactly `{"type", "function"}` keys.
   - Snapshot check: rendered nudge per registry equals the embedded
     pre-migration strings, byte-for-byte.

## Verification results

- Full suite: `python run_tests.py` → **PASS, 174 modules, 2134 tests,
  0 failures** (js: 19 files, 0 failed). One earlier run showed a
  flaky failure in `ralphman/tests/test_consumer_shutdown_pipeline`
  (thread-drain timing, unrelated to this goal); it passes in
  isolation and on re-run.
- Island guard: `tests.test_v1_island` passes.
- Nudge snapshot: identical before/after for all five registries
  (verified live during implementation and now enforced permanently
  by `tests/test_nudge_spec_source.py`).
