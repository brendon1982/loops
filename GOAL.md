# Goal: Surface code-tools settings through the settings system

Add settings for the Tree-sitter code tools, following the existing
three-channel pattern (settings defaults → loop settings dataclass →
CLI flags/env vars). This goal modifies existing settings wiring —
that is its explicit purpose — but must not change the behavior of any
existing tool or setting.

## Prerequisites

Goal 33 (foundation) must be complete: the `tools/code/` package
exists with the parser cache, language registry, and adapter. The
code-tools modules (goals 34-39) may or may not be complete yet —
this goal adds the settings infrastructure they will consume. If the
foundation is not complete, write the blocker to PROGRESS.md and
output `<promise>BLOCKED</promise>`.

## Settings to add

All settings go under a new **"Code tools"** section in the settings
UI (separate from the existing "Tool limits" section to avoid noise).
Each setting must have:
- A key in `DEFAULTS` in `ralphman/settings/defaults.py`
- A matching field in `ralphman/loop/settings.py` (the `Settings`
  dataclass)
- A matching CLI flag + env var in `ralph/cli.py`
- Validation in `ralphman/settings/validation.py` (or wherever the
  existing validation lives)
- The parity test (`ralphman/tests/test_settings_parity.py`) must
  pass — every key must exist in all three channels.

### Settings list

| Key | Type | Default | Maps to / inspired by | What it controls |
|---|---|---|---|---|
| `codeToolsEnabled` | bool | `true` | New (boolean toggle, like `verbose`) | Master on/off for all `code_*` tools. When false, the tools are not registered / return a clear "disabled" error. |
| `codeToolsMaxFileSize` | int | `1000000` | Draws from `maxWriteSize` (same default) | Skip parsing files above this byte size. Tools report "file too large" instead of parsing. |
| `codeOutlineMaxEntries` | int | `50` | New (result cap, like `searchMaxMatches`) | Cap on definitions returned by `code_outline`. |
| `codeFindDefMaxResults` | int | `20` | Maps to `searchMaxMatches` (same default) | Cap on matches returned by `code_find_def`. |
| `codeFindDefMaxBytes` | int | `102400` | Maps to `maxOutput` (same default) | Output byte budget for `code_find_def`. |
| `codeFindNodeMaxResults` | int | `20` | Maps to `searchMaxMatches` (same default) | Cap on matches returned by `code_find_node`. |
| `codeToolsDryRunDefault` | bool | `false` | New (safety toggle) | When true, `code_edit_node` and `code_wrap_node` default to dry-run mode (report what would change without writing). The model can override per-call. |
| `codeEditNodeMaxReplacements` | int | `50` | Maps to `maxEditHunks` (same default) | Cap on lines in `new_text` for `code_edit_node`. Prevents accidental massive pastes. |

### Naming convention

Use camelCase keys in `DEFAULTS` (matching existing keys like
`searchMaxMatches`, `maxWriteSize`). Use snake_case fields in the
`Settings` dataclass (matching `search_max_matches`, `max_write_size`).
Use kebab-case CLI flags (matching `--search-max-matches`,
`--max-write-size`). Use `RALPH_*` env vars (matching
`RALPH_SEARCH_MAX_MATCHES`, `RALPH_MAX_WRITE_SIZE`).

### CLI flag names

- `--code-tools-enabled` / `RALPH_CODE_TOOLS_ENABLED`
- `--code-tools-max-file-size` / `RALPH_CODE_TOOLS_MAX_FILE_SIZE`
- `--code-outline-max-entries` / `RALPH_CODE_OUTLINE_MAX_ENTRIES`
- `--code-find-def-max-results` / `RALPH_CODE_FIND_DEF_MAX_RESULTS`
- `--code-find-def-max-bytes` / `RALPH_CODE_FIND_DEF_MAX_BYTES`
- `--code-find-node-max-results` / `RALPH_CODE_FIND_NODE_MAX_RESULTS`
- `--code-tools-dry-run-default` / `RALPH_CODE_TOOLS_DRY_RUN_DEFAULT`
- `--code-edit-node-max-replacements` / `RALPH_CODE_EDIT_NODE_MAX_REPLACEMENTS`

### Validation rules

- `codeToolsMaxFileSize`: must be >= 1
- `codeOutlineMaxEntries`: must be >= 1
- `codeFindDefMaxResults`: must be >= 1
- `codeFindDefMaxBytes`: must be >= 500
- `codeFindNodeMaxResults`: must be >= 1
- `codeEditNodeMaxReplacements`: must be >= 1
- `codeToolsEnabled`: boolean, no numeric validation
- `codeToolsDryRunDefault`: boolean, no numeric validation

## Steps

1. Add the eight keys to `DEFAULTS` in `ralphman/settings/defaults.py`
   with the defaults listed above. Add a comment block above them
   explaining the "Code tools" section.
2. Add matching fields to the `Settings` dataclass in
   `ralphman/loop/settings.py` with doc comments referencing the
   settings key.
3. Add CLI flags and env var defaults in `ralph/cli.py`. Add
   validation checks (same pattern as existing `--search-max-matches`
   validation).
4. Update `ralphman/settings/args.py` (the `build_ralph_args`
   function) to pass the new settings as CLI flags when building the
   command line.
5. Update `ralphman/server.py::_build_loop_settings` if it maps
   settings keys onto the dataclass (check the existing pattern).
6. Run the parity test: `python -m pytest
   ralphman/tests/test_settings_parity.py` (or the equivalent via
   `run_tests.py`). It must pass — every key must exist in all three
   channels.
7. Write a test (`tests/test_code_tools_settings.py` or extend an
   existing settings test) that verifies:
   - All eight keys appear in `DEFAULTS` with correct types and
     defaults.
   - The `Settings` dataclass has matching fields.
   - CLI flags parse correctly.
8. Run the full suite (`run_tests.py`). All must pass.
9. Update `PROGRESS.md`, commit, and output
   `<promise>COMPLETE</promise>`.

## Constraints

- This goal MAY modify `ralphman/settings/defaults.py`,
  `ralphman/loop/settings.py`, `ralph/cli.py`,
  `ralphman/settings/args.py`, `ralphman/server.py`, and settings
  tests — that is the point. It must NOT change the behavior of any
  existing setting or tool.
- Do not add entries to the file-size allowlist. Every new file under
  500 lines.
- The parity test must pass. Do not weaken or skip it.
- All existing tests must pass unchanged.
- The settings UI section should be labeled "Code tools" (separate
  from "Tool limits") — check how the settings screen renders sections
  and follow the existing pattern.