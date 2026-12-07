# Goal

Finish the loop breaker from `2.7` / commit `9a5ae6b` so it is correct for all
tool types and its feedback names the actual target.

The current implementation keys every tool by `intent_signature`. For
`run_command` that is useful. For `read_file`, `write_file`, and `edit_file`
it is too coarse: it ignores line ranges, content, mode, and edit hunks, so
distinct operations can be treated as duplicates. The tool-type tests also
stub `execute_tool` with a constant result, so they do not prove real tool
behavior.

Do not change the behavior of the four tools themselves. Fix duplicate
identity, labels, tests, and documentation.

## Required changes

### 1. Separate operation key from target summary

- Keep `intent_signature` for `run_command` semantic keys and diagnostics.
- Add `operation_key(name, arguments)` in `tools/intent.py` or an equivalent
  module:
  - `run_command`: return `intent_signature(name, arguments)`.
  - `read_file`, `write_file`, `edit_file`: return
    `name + ":" + sha256(canonical_json(arguments))[:16]`.
  - Canonical JSON means `sort_keys=True`, `separators=(",", ":")`, and
    `ensure_ascii=False`.
- `ralph.command_key` must call `operation_key`, not `intent_signature`.
- The operation key must not include the tool result.
- `IterationResult.stuck_key` is the operation key.

This makes these calls distinct:

- `read_file` with different line ranges or byte caps.
- `write_file` with different content, even when the byte length is equal.
- `edit_file` with different hunks, even when the path and hunk count match.

It keeps the existing `run_command` behavior where semantically identical
commands that touch the same target collapse to one intent.

### 2. Human-readable labels

- `tool_metadata` must return a `label` for every tool:
  - `run_command`: the command
  - `read_file`: `read_file <path>`, including the range when supplied
  - `write_file`: `write_file <path> (mode=<mode>)`
  - `edit_file`: `edit_file <path> (<n> hunk(s))`
- `ralph.py` must use this label for:
  - console and JSONL `command`
  - the blocked tool result’s `command:` line
  - the reflection user message
  - `stuck_command`, so `PROGRESS.md` and `## Stuck` name the actual target
- Continue recording `intent` in JSONL events for diagnostics.

### 3. Keep escalation semantics

- Same operation key plus same normalized result:
  - 2nd occurrence warns.
  - 3rd is blocked before execution.
  - 4th ends the iteration as `stuck`.
- A different operation key starts a new count.
- A changed result resets the count for that key, as before.
- `run_command` still uses intent signatures, so the CSS-append runaway and
  similar same-target command loops remain detectable.

### 4. Real-behavior tests

- Replace or augment the fake-constant tool-type tests so they call the real
  `execute_tool` against a temporary workspace. Stub only `chat`.
- Add cases for each tool:
  - `read_file`: same path and range twice blocks; different ranges with
    different content do not.
  - `write_file`: same path, content, and mode twice blocks; different content
    with the same byte length does not.
  - `edit_file`: same edits twice block; different edits with the same path
    and hunk count do not.
  - `run_command`: identical commands block; CSS appends with different text
    but the same target file share one intent.
- Assert the reflection message contains the actual file path, not just
  `read_file`, `write_file`, or `edit_file`.
- Add unit tests for `operation_key`:
  - canonical argument order
  - nested edit hunks
  - content changes
  - equal-length content changes
- Keep the existing `tools/test_intent.py` tests for semantic `run_command`
  signatures.

### 5. Documentation

- Update the README “Loop breaking” section to explain:
  - structured tools use exact canonical-argument keys
  - `run_command` uses intent signatures
  - labels include the target path
- Update `PROGRESS.md` with the implementation and verification results.

## Acceptance criteria

- [ ] `python -m py_compile ralph.py tools/*.py test_ralph.py tools/test_intent.py` succeeds.
- [ ] `python -m unittest test_ralph.py tools.test_intent tools.test_tools` passes.
- [ ] `operation_key` distinguishes different read ranges, equal-length write
      content, and different edit hunks on the same path.
- [ ] `operation_key` still collapses `run_command` CSS appends to one target.
- [ ] `stuck_key` for file tools is not just the tool name.
- [ ] Reflection, blocked results, and `## Stuck` include the actual path or
      target command.
- [ ] The real-behavior tests use actual tool execution, not a constant fake
      result.
- [ ] README and PROGRESS document the final behavior.
