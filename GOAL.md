# Goal 13 — Reword the duplicate-loop reflection nudge to "stuck in a loop"

## Problem

When the duplicate ladder blocks a repeated tool call, the engine injects
a reflection nudge as a user message to unstack the agent. There are two
wordings today:

- **Loop** — `shared/prompts.py::reflection_message` opens with
  "You are stuck. You have run this command repeatedly and received the
  same result:".
- **Chat** — `shared/prompts.py::chat_reflection_message` opens with
  "You are repeating yourself. This tool call has produced the same
  result multiple times and was blocked:".

Empirically, the "You are repeating yourself" phrasing unstucks the agent
far less often than the "You are stuck" phrasing. The framing matters:
"repeating yourself" reads as a complaint about the *form* of the output,
while "stuck in a loop" names the *state* the agent is in and invites it
to change approach.

## Scope

1. **Reword both reflection messages** in `shared/prompts.py` so they
   open with the "stuck in a loop" framing:
   - `reflection_message`: keep the existing "You are stuck." opening
     (it already uses the better framing) — no change needed unless the
     wording can be made consistent with the chat variant.
   - `chat_reflection_message`: replace "You are repeating yourself."
     with "You seem to be stuck in a loop." and keep the rest of the
     message (the blocked-command block and the numbered guidance)
     intact.
2. **Keep the frozen v1 loop copies in sync or explicitly exempt them.**
   `ralph/prompts.py` holds byte-identical copies of both functions
   (`reflection_message` at line ~89, `chat_reflection_message` at
   line ~69). The v1 loop is documented as frozen; decide explicitly
   whether the wording change applies there too. If it does not, note
   the divergence in the module docstring so the next reader does not
   treat it as drift.
3. **Update the tests that assert on the wording**:
   - `ralphman/tests/test_chat_engine_duplicates.py` asserts
     `"You are repeating yourself"` in the injected user message —
     update the expected string.
   - `tests/test_duplicate_flow.py` asserts the loop reflection starts
     with `"You are stuck."` — update if that wording changes.
   - Grep for any other assertion on these phrases before finishing.

## Out of scope

- Changing the duplicate ladder thresholds or the warn/block/stop texts
  in `shared/duplicates.py` (the "warning: this command and result have
  now occurred N times" and "error: duplicate command blocked" lines).
- Changing `STOPPED_DUPLICATE_REPLY` in `ralphman/chat_engine/context.py`
  (that message is shown to the user, not injected to unstack the model).
- Changing when the reflection is injected (once per iteration/turn,
  after a blocked call).

## Verification

- Run the narrowest tests first:
  `python -m unittest ralphman.tests.test_chat_engine_duplicates` and
  `python -m unittest tests.test_duplicate_flow`.
- Run the full suite with `run_tests_parallel.py` before completing.
- Confirm no test was weakened: the assertions should still check that
  the reflection is injected as a user message with the command echoed
  in it — only the opening phrase changes.
