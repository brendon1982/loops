# Goal 2: Auto-classify chat titles — one-shot agent call after the first turn

Chats are used as a backlog catalogue of work ideas, but every chat
keeps its auto-generated title ("New Chat" / "Chat N"). After a chat's
first turn completes, run a one-shot model call that classifies the
conversation and renames the chat — transparently, in the background,
exactly once per chat.

## Context — the problem

- `ChatStore.create_chat()` titles new chats `"Chat %d"`; the UI
  creates them as "New Chat". Nothing ever renames them.
- The reusable primitive for a one-shot model call already exists:
  `shared/api_client.py::chat(base_url, api_key, model, messages,
  tools, ...)`. The review pipeline's `run_agent` loop is deliberately
  NOT reused (agreed: no refactor of the pipeline; the shared
  `api_client.chat` is the shared layer).
- Supporting pieces the classifier needs already exist and are
  importable: `chat_engine.api_key_from_env()`,
  `chat_engine.build_chat_messages()`, and the settings dict from
  `chat_api.get_settings()` (baseUrl / model / maxTokens).
- Depends on goal 1: the rename must go through goal 1's shared
  rename helper (store rename + `chat_updated` SSE event) so the UI
  updates smoothly.

## What to build

1. **Trigger point (option B — turn completion)**: in
   `chat_api.send_chat_message`'s worker (`run()`), after
   `run_chat_turn` returns successfully, check whether this chat still
   needs classification and, if so, dispatch it. Keep the check cheap
   and the logic out of the inline hot path: put it in a small
   dedicated function (e.g. `maybe_classify_chat(store, chat_id,
   settings)`) that the worker calls. The guard is "has this chat ever
   been classified" — see below.

2. **Once-per-chat guard**: add a `classified` flag to the chat
   catalogue via a chat migration (`ralphman/migrations/chat_migrations.py`
   pattern; `user_version` bump). The classifier sets it after a
   successful rename. A DB column (not an in-memory set) so the
   guarantee survives restarts and concurrent workers cannot
   double-classify.

3. **The classifier itself** (new module, e.g.
   `ralphman/chat_classifier.py`):
   - Build the message list from the chat's stored history (reuse
     `chat_engine.build_chat_messages()` or a trimmed variant — the
     first user message plus the first assistant reply is usually
     enough; cap the input sensibly).
   - One `shared.api_client.chat()` call with `tools=[]` and a prompt
     like "Give this conversation a short title (max ~6 words, no
     quotes). Reply with the title only."
   - Use the same settings plumbing the chat turn uses
     (`chat_api.get_settings()`, `api_key_from_env()`).
   - On success: rename via goal 1's shared helper.
   - On any failure: log to stderr and leave the chat unnamed.
     Classification must NEVER break or delay a turn.

4. **Background execution**: the classifier runs on a one-shot daemon
   thread (spawned by the dispatch function), so the turn worker
   returns immediately and the rename lands whenever the model
   replies. No thread pool, no polling worker.

## Constraints

- Do not refactor `agent/runner.py` or the coordinator pipeline.
- Do not classify chats with zero messages or still-running first
  turns; the trigger fires only after the first turn completes.
- A chat the user has already renamed manually (title differs from
  the auto-generated default) must not be reclassified — treat
  "title is still the default" as part of the guard alongside the
  `classified` column.
- Stdlib + existing shared modules only.

## Tests

- A test that after the first turn completes, the classifier runs
  exactly once (fake chat function returning a title) and the chat is
  renamed with the `chat_updated` event published.
- A test that a second turn does not re-trigger classification.
- A test that a model failure leaves the title unchanged, the turn
  unaffected, and `classified` unset (so a later turn can retry).
- A test that a manually renamed chat is not classified.
- The existing test suite must still pass (`run_tests.py`).

## Acceptance criteria

- [ ] After the first turn of a chat completes, the chat is renamed
      to a model-generated title within seconds, without blocking the
      turn.
- [ ] Classification happens at most once per chat, survives restarts,
      and never breaks a turn.
- [ ] The rename reaches the UI via goal 1's event path.
- [ ] All existing tests pass.