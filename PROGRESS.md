# Progress

## Loop breaker: correct duplicate identity and target-naming feedback

### Implementation

- `tools/intent.py`
  - Added `canonical_json(arguments)`: `json.dumps` with `sort_keys=True`,
    `separators=(",", ":")`, `ensure_ascii=False`.
  - Added `operation_key(name, arguments)`:
    - `run_command` -> `intent_signature(name, arguments)` (semantic key, so
      same-target commands with different text collapse to one intent).
    - `read_file` / `write_file` / `edit_file` ->
      `name + ":" + sha256(canonical_json(arguments))[:16]` (exact key, so
      different ranges, content, or hunks are distinct).
  - `intent_signature` kept unchanged for diagnostics and `run_command`.
- `tools/registry.py`
  - `tool_metadata` now always returns a human-readable `label`:
    - `run_command`: the command
    - `read_file`: `read_file <path>` plus `lines <start>-<end>` when a range
      is supplied
    - `write_file`: `write_file <path> (mode=<mode>)`
    - `edit_file`: `edit_file <path> (<n> hunk(s))`
- `ralph.py`
  - `command_key` now calls `operation_key` (was `intent_signature`); the key
    is built from arguments only, never the tool result.
  - `IterationResult.stuck_key` is the operation key.
  - Console output, JSONL `command` field, the blocked-result `command:` line,
    the reflection user message, and `stuck_command` (used for `## Stuck` in
    `PROGRESS.md`) all use the metadata `label`, so feedback names the actual
    target. JSONL events still record the operation key as `intent`.
  - Escalation ladder unchanged: 2nd same key + same normalized result warns,
    3rd is blocked before execution, 4th ends the iteration as `stuck`; a
    different key starts a new count; a changed result resets the count.
- Tool behavior itself (`run_command`, `read_file`, `write_file`,
  `edit_file`) was not changed.

### Tests

- `test_ralph.py`: replaced the constant-fake `execute_tool` stub with real
  tool execution against a temporary workspace (only `chat` is stubbed).
  Per-tool cases:
  - `read_file`: same path+range twice blocks; different ranges with
    different content do not (real per-range content asserted).
  - `write_file`: same path/content/mode twice blocks; equal-length different
    content does not.
  - `edit_file`: same hunks twice block; different hunks with the same path
    and hunk count do not.
  - `run_command`: identical commands block; CSS appends with different text
    but the same target file share one intent signature.
  - Reflection messages, blocked results, and `## Stuck` are asserted to
    contain the actual file path or target command.
- `tools/test_intent.py`: added `OperationKeyTests` covering canonical
  argument order, canonical JSON format, nested edit hunks, content changes,
  equal-length content changes, distinct read ranges, and CSS-append
  collapse. Existing semantic `run_command` signature tests kept.

### Documentation

- README "Loop breaking" section rewritten: structured tools use exact
  canonical-argument keys, `run_command` uses intent signatures, and labels
  include the target path.

### Verification

- `python -m py_compile ralph.py tools/*.py test_ralph.py tools/test_intent.py`
  -> OK.
- `python -m unittest test_ralph.py tools.test_intent tools.test_tools`
  -> 68 tests, all pass (real tool execution, Windows shell).