# Goal 18: Spec-driven nudge descriptions

## Problem

`tools/nudge.py` has a hardcoded `TOOL_DESCRIPTIONS` dict (name -> one-line
capability text) that is the source for the tool-precedence nudge block.
This is a second description source that can drift from the tool specs:

- A tool rename or addition that updates the spec but not the table silently
  degrades the nudge to the generic fallback line ("run the X tool") in ALL
  four prompt assembly points (v1 loop, v2 loop, agent runner, chat).
- The full descriptions already live on each tool's `TOOL_SPEC`; the nudge
  table duplicates a condensed version of them with no enforcement that the
  two stay in sync.

## Design decision (agreed with user)

Make the internal `TOOL_SPEC` dict the single source of truth:

- Each spec gains a top-level `short_description` key (sibling of `type` and
  `function`) holding the one-line capability text currently in
  `TOOL_DESCRIPTIONS`.
- Each spec MAY gain a top-level `nudge_section` key (`"code"` or `"file"`)
  to drive section membership/ordering in the nudge.
- The API-bound spec is DERIVED from the internal spec by stripping internal
  keys, so internal details never bleed into the API tool schema.
- The nudge generator reads names and descriptions from the specs; the
  hardcoded table is deleted.

## Changes

### 1. Tool specs (`tools/*.py`)

Add to every tool spec (all 12: the 5 core, the 6 code tools, and
progress_update):

- `short_description`: one line, capability framing only (no references to
  other tools by name). Move the existing text from `TOOL_DESCRIPTIONS` in
  `tools/nudge.py` into the corresponding spec.
- `nudge_section`: `"code"` for the six code tools, `"file"` for read_file /
  write_file / edit_file / search_file. Omit for tools that should not appear
  in the nudge (e.g. progress_update, run_command — run_command is described
  by the nudge's fixed closing section, not the table).

### 2. Derivation helper (`tools/core/`)

Add `api_spec(spec)` (e.g. in `tools/core/metadata.py` or a new
`tools/core/api_spec.py`):

```python
def api_spec(spec):
    """Derive the API-bound tool schema from an internal spec.

    Strips internal-only keys (short_description, nudge_section, ...) so
    only 'type' and 'function' reach the model.
    """
    return {"type": spec["type"], "function": spec["function"]}
```

### 3. Apply derivation at every API boundary

All four paths currently serialize specs raw:

- `shared/api_client.py` (~line 144): apply `api_spec()` to each tool before
  building the payload.
- `ralph/api.py` (~line 86): v1 island — cannot import `shared`. Import
  `api_spec` from `tools.core` (the `tools` import is grandfathered for v1
  files; if `ralph/api.py` is not on the grandfathered list, add a local
  2-line copy with a comment pointing at the shared one).
- `ralphman/agent/runner.py` (~line 151): apply before passing `tools=`.
- `ralphman/chat_engine/turn.py` (~line 202): apply before passing `tools=`.

### 4. Nudge generator (`tools/nudge.py`)

- Change `tool_precedence_nudge(tool_names, languages_text)` to
  `tool_precedence_nudge(specs, languages_text)`.
- Read name from `spec["function"]["name"]`, one-liner from
  `spec["short_description"]` (generic fallback if missing), section from
  `spec.get("nudge_section")` falling back to the existing `_CODE_TOOLS` /
  `_FILE_TOOLS` name tuples for specs that don't declare it.
- Delete `TOOL_DESCRIPTIONS`.

### 5. Call sites (all four)

Simplify from `[spec["function"]["name"] for spec in TOOLS]` to passing the
specs directly:

- `ralph/iteration.py` (~line 43)
- `ralphman/loop/context.py` (~line 86)
- `ralphman/agent/runner.py` (~line 366)
- `ralphman/chat_engine/context.py` (~line 207) — chat currently passes
  `_CHAT_TOOL_NAMES` derived from `_CHAT_TOOL_SPECS`; pass the specs instead.

## Constraints

- Island guard (`tests/test_v1_island.py`) must still pass.
- No behavior change to dispatch (`tools/core/dispatch.py` only reads
  `spec["function"]["name"]` — unaffected by extra top-level keys).
- The nudge output must be IDENTICAL before and after this goal (same names,
  same one-liners, same order) — this is a source-of-truth migration, not a
  wording change.
- No goal/file numbers in comments.
- New Python files must stay under 500 lines.

## Verification

1. Full test suite passes.
2. Guard test: every spec in every registry (core, code, readonly-code,
   chat) has a `short_description`; no internal keys (`short_description`,
   `nudge_section`) appear in any API payload.
3. Live check: build the API payload for one call and assert each tool entry
   contains only `type` and `function` keys.
4. Snapshot check: render the nudge for each registry before and after the
   change; outputs must match exactly.
5. Island guard tests pass.
