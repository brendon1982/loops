# Goal 5: Inject the current chat's title and id into the chat system prompt

Chat agents cannot see the name of the chat they are running in. The
title lives only in the catalogue database, which is unreachable from
the agent's working directory (chat turns run with
`workspace=paths.ROOT_DIR` — the user's workspace, not the RalphMan
source tree). Inject the current chat's title and id into the system
prompt so every chat agent simply knows its name, with zero tool
calls, regardless of working directory.

## Context — the problem

- `chat_engine.run_chat_turn` knows `chat_id` and receives the
  `store`; the title is one `store.get_chat(chat_id)` away.
- The system prompt is built by `build_chat_messages()` from the
  `chatSystemPrompt` setting (default: "You are a helpful assistant in
  the RalphMan chat. You have tools for running commands, reading and
  editing files, managing the shared task board, and inspecting loop
  runs. Use them when they help answer the user.").
- Without injection, an agent that wants to know (or reference) the
  chat's name has to resort to raw SQL against the server's catalogue
  database — fragile, implementation-leaking, and impossible from the
  agent's working directory in the general case.
- The `chat_rename` tool (goal 3) is the sanctioned mutation path: it
  is wired with the store and chat_id at turn start and publishes
  `chat_updated`. Agents must never rename via SQL.

## What to build

1. **Resolve and inject**: in `chat_engine.run_chat_turn` (or
   `build_chat_messages`, whichever fits the existing structure),
   resolve the current chat's title via the store and append a line
   to the system message, e.g.:
   `Current chat: "<title>" (id: <chat_id>)`.
   - Resolve per turn (the turn already loads history from the
     store), so a rename from a previous turn is reflected.
   - If the title lookup fails (chat vanished mid-turn), degrade
     gracefully — omit the line rather than breaking the turn.

2. **Prompt guidance**: extend the default `chatSystemPrompt` (and
   the `CHAT_SYSTEM_PROMPT` fallback in `chat_engine.py`) with a
   sentence pointing at the rename path, e.g. "The current chat's
   title is provided in the system context; use the chat_rename tool
   to rename it when the user asks." Keep the existing rule: tool
   *classes* only, no specific tool names or counts beyond what the
   rename sentence needs (the sentence may name `chat_rename` — it is
   the one tool the prompt must point at; adjust
   `test_default_system_prompt_names_no_specific_tools` accordingly
   or scope its assertion to the other tool names).

3. **Do not add a `chat_list` tool** — out of scope; catalogue
   browsing is not needed for this goal.

## Constraints

- No new HTTP routes; no filesystem access from the prompt path
  beyond the existing store.
- The injected line must not break the classifier:
  `chat_classifier.build_classify_messages` reuses
  `chat_engine.build_chat_messages` — make sure the classifier's
  trimmed history is unaffected (the injected line is part of the
  system message, which the classifier already includes; verify the
  classifier still produces sensible titles with it present).
- Follow the existing settings/prompt discipline (the prompt text
  lives in `settings.py` defaults and the `chat_engine.py`
  fallback; keep the two in sync).

## Tests

- A test that a chat turn's system message contains the current
  chat's title and id.
- A test that a vanished/renamed chat degrades gracefully (no
  crash; line omitted or updated).
- Update/extend the system-prompt test for the rename sentence.
- The existing test suite must still pass (`run_tests.py`).

## Acceptance criteria

- [ ] Every chat agent can see its chat's title and id in the system
      context without any tool call, from any working directory.
- [ ] The prompt points the agent at `chat_rename` for renaming.
- [ ] The classifier is unaffected.
- [ ] All existing tests pass.