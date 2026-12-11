# Progress — Goal 30: chat engine resume entry point and placeholder injection

## Iteration 2 — COMPLETE

### What was done

1. **Fixed the history-refresh bug** (`ralphman/chat_engine.py`):
   after `inject_watch_placeholder` + `_add("user", user_text)`, the
   history is re-listed (`history = store.list_messages(chat_id)`) so
   the freshly appended user message is included in the messages passed
   to the model. This restores `test_history_is_sent_to_the_model`
   (second turn now sends `[system, user, assistant, user]`) while the
   placeholder still lands directly before the user message.
2. **Verified**: `tests.test_chat_engine` + `tests.test_chat_resume`
   (36 tests) pass; full `python run_tests.py` — **12/12 test files
   passed**.
3. Committed everything (engine, api docstring, both test modules,
   GOAL.md/PROGRESS.md).

## Iteration 1

### What was done

1. **Placeholder injection implemented** (`ralphman/chat_engine.py`):
   - `inject_watch_placeholder(store, chat_id, history)` — when the
     *last* assistant message in history carries a dangling tool call
     (no matching `tool` result) and the chat has a pending
     `watch_subscriptions` row, a synthetic `tool` result is persisted
     **immediately after that assistant message, before the user
     message** (strict ordering). Persisted as a real `tool` message
     (the goal's recommendation).
   - `watch_placeholder_text(sub, title)` — the settled wording:
     `watch pending: subscription #<N> (<kind> "<title>", waiting for
     <condition>) has not been satisfied yet — there is no result. ...
     Do not register this watch again.`
   - `_watch_subscription_for_chat` / `_watch_target_title` — pending
     subscription lookup via `paths.get_board_store()` (best-effort;
     a missing board store skips injection, never breaks the turn).
   - `run_chat_turn` reordered: history is listed first, then
     `inject_watch_placeholder` runs before `_add("user", ...)` when
     `user_text is not None`. Resume turns (`user_text=None`) are
     unaffected.
2. **Resume entry point**: `chat_api.resume_chat_turn` already existed
   (Goal 29); its stale docstring ("Goal 30 extends this ... today it
   is the minimal engine run") was updated to describe the settled
   behaviour. The engine's `user_text=None` path was already in place.
3. **New test module** `ralphman/tests/test_chat_resume.py` — 7 tests,
   all passing:
   - engine resume from a persisted tool pair (no user text; model
     sees the tool result; turn completes);
   - `chat_api.resume_chat_turn` runs the engine over persisted
     history with `user_text=None`;
   - placeholder ordering `[assistant(tool_calls), tool(placeholder),
     user, assistant]` (stored and sent);
   - placeholder wording (subscription id, target kind + title,
     condition, do-not-re-register sentence);
   - no-dangling: every `tool_calls` entry in the hydrated history has
     its result immediately after;
   - no placeholder without a pending subscription;
   - matched pair is not replaced.

### Current state / known failure

- `python -m unittest tests.test_chat_resume`: **7/7 pass**.
- `python run_tests.py`: **1 failing module — `test_chat_engine`**,
  specifically `test_history_is_sent_to_the_model`.

### Diagnosis of the remaining failure (next iteration's first step)

The pre-existing test expects the second turn's hydrated history to be
`[system, user, assistant, user]`, but the engine now sends
`[system, user, assistant]` — the second turn's user message is
missing from the messages passed to the model.

**Root cause found**: the reorder in `run_chat_turn` moved
`history = store.list_messages(chat_id)` to *before* `_add("user",
user_text)`, so the freshly appended user message is no longer in the
`history` list that `build_chat_messages` consumes. Verified with a
standalone repro script (turn 1 -> `[system]`, turn 2 ->
`[system, user, assistant]`; the same script on stashed HEAD gives
`[system, user]` / `[system, user, assistant, user]`).

**Fix for next iteration**: keep the placeholder injection reading the
pre-user-message history, but re-list (or append the user message to)
the history before `build_chat_messages`. Simplest correct shape:

```python
history = store.list_messages(chat_id)
if user_text is not None:
    inject_watch_placeholder(store, chat_id, history)
    _add("user", user_text)
    history = store.list_messages(chat_id)   # include the user message
```

(or append the `_add` return value to `history`). Then re-run
`tests.test_chat_engine` and the full `python run_tests.py`; once
green, commit everything (engine, api docstring, both test modules,
GOAL.md/PROGRESS.md).

Note: `git stash`/`stash pop` was used during diagnosis — the working
tree is intact (all changes listed in `git status` are present).