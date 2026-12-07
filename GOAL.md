# Goal

Harden `ralph.py` against an agent that repeats the same `run_command` call
without making progress. The loop must detect the repetition deterministically,
stop rewarding it, force a change of approach, and eventually stop the run
instead of burning iterations.

Do not rely on the model to notice the loop by itself.

## Required behavior

### 1. Duplicate detection

- Track calls per outer iteration.
- Identify a call by tool name plus the command after trimming outer whitespace.
- Normalize the returned tool text before comparing:
  - normalize CRLF to LF
  - strip trailing whitespace
  - remove the volatile `duration: ...` line
  - keep exit code, timeout status, truncation status, and output
- Treat a call as a duplicate only when the normalized result matches the
  previous result for the same command.
- A changed result is not a duplicate and resets that command's duplicate count.
- Do not block legitimate repeated commands whose output changes, such as
  `pytest` after an edit, `git status`, or polling commands.
- Do not treat two different commands as duplicates just because their output
  matches.
- Use named constants for the thresholds:

  ```python
  DUPLICATE_WARN_AT = 2
  DUPLICATE_BLOCK_AT = 3
  DUPLICATE_STOP_AT = 4
  ```

### 2. Escalation

Use a per-command duplicate count within the iteration, starting at 1 for the
first execution.

- **Count 1:** execute normally.
- **Count 2:** execute normally. Append this line to the tool result:

  ```text
  warning: this command and result have now occurred 2 times.
  ```

- **Count 3:** do not execute. Return a tool result beginning with:

  ```text
  error: duplicate command blocked
  ```

  State that the command produced the same result twice and was not run again.
  Include the command in the result.
- **Count 4:** do not execute. Mark the inner iteration `stuck` and stop
  processing further calls from that assistant message.
- When count 3 blocks a call, continue processing the other calls in the same
  assistant message normally, then append exactly one user reflection message
  after all tool results.
- When count 4 stops the iteration, append tool results for the blocked call
  and for any unprocessed remaining calls, then return `stuck` without another
  model request.

Because count 3 must block before execution, base that decision on the command
being unchanged and the previous two normalized results being identical. This
is a deliberate proxy; it may block a command whose external result would have
changed.

### 3. Reflection message

After appending the `role: "tool"` results, append exactly one `role: "user"`
message per assistant response that had a count-3 block:

```text
You are stuck. You have run this command repeatedly and received the
same result:

  <command>

Do not run it again. Before your next tool call:
1. State in one sentence why the result is not progress.
2. Name one different action.
3. If no different action can work, write the blocker to PROGRESS.md
   and output <promise>BLOCKED</promise>.
```

Do not insert a user message between the assistant `tool_calls` message and its
tool responses. The required order is:

```text
assistant(tool_calls) -> tool(result) ... -> user(reflection)
```

### 4. Persist the stuck state

When an iteration returns `stuck`, append a new section to `PROGRESS.md`,
creating it if missing, without deleting existing content:

```markdown
## Stuck

- Iteration: <N>
- Command: `<command>`
- Consecutive identical results: <count>
- Last result: up to 1000 characters, duration line removed
- Do not retry unchanged. Change approach or declare the blocker.
```

This note is written by `ralph.py`, not by the model.

### 5. Outer-loop escape hatch

- The outer loop must continue after a `stuck` iteration so a fresh context can
  try a different approach.
- Return the stuck command key from the inner loop. The key is tool name plus
  the trimmed command, without the result.
- If the same command key is marked `stuck` in two consecutive outer
  iterations, stop the run:
  - print `BLOCKED: repeated stuck pattern`
  - exit with code 2
  - write a final note to `PROGRESS.md`
- If an iteration completes, clear the previous stuck key.
- If the next stuck iteration has a different command key, replace the previous
  key and continue.

### 6. Logging

Append JSONL events in the existing per-iteration log:

- `duplicate_warning` with the command and count
- `duplicate_blocked` with the command and count
- `stuck` with the command, count, and iteration

### 7. Preserve existing behavior

- Keep the single `run_command` tool and the fresh-context outer loop.
- Keep completion and blocked markers, command timeout, output cap, and retry
  behavior.
- Keep `--max-iterations`, `--max-steps`, and all existing CLI flags working.
- Update `README.md` with a short "Loop breaking" section documenting the
  thresholds and behavior.

## Acceptance criteria

- [x] `python -m py_compile ralph.py` succeeds.
- [x] A deterministic test with stubbed model/tool calls, requiring no live
      endpoint, proves:
  - [x] count 2 executes once and adds the warning
  - [x] count 3 does not execute and returns the duplicate error
  - [x] exactly one user reflection message follows all tool results
  - [x] count 4 returns `stuck`
  - [x] `PROGRESS.md` receives a `## Stuck` section and retains old content
- [x] Two consecutive `stuck` iterations with the same command key exit 2 with
      `BLOCKED: repeated stuck pattern`.
- [x] The existing successful flow still prints `<promise>COMPLETE</promise>`,
      exits 0, and writes its normal logs.
- [x] `README.md` documents the thresholds and behavior.
